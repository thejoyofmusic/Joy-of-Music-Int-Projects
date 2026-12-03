from app import auth
from app.models import BingoSheet, BingoQuestionList
from tests.auth_helpers import session_cookie_value
from tests.test_question_bank import bank


def make_sheet(sessions):
    with sessions() as db:
        db.add(BingoSheet(
            sheet_id="CB-EVALUATE", student_name="Student", parent_name="",
            parent_email="", parent_whatsapp="", assigned_email="student@example.com",
            question_list=[row.id for row in db.query(BingoQuestionList).limit(24)],
            multiple_choice_question_id=1, marked_cells=["A1", "A2"],
            mcq_solved=True, mcq_attempts=3, mcq_incorrect_attempts=2, mcq_wrong_choices=6,
        ))
        db.commit()


def test_admin_corrects_saved_progress_without_erasing_attempts(bank):
    client, sessions = bank
    make_sheet(sessions)
    path = "/admin/sheet/CB-EVALUATE/progress"
    page = client.get(path)
    assert page.status_code == 200
    assert 'name="A1"' in page.text
    assert "N/A - Not applicable" in page.text
    response = client.post(path, data={"A1": "uncompleted", "A2": "na", "A3": "completed", "E5": "completed", "C3": "uncompleted", "note": "Please review A1."})
    assert response.status_code == 200
    assert "Student progress saved." in response.text
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one()
        assert set(sheet.marked) == {"A3", "E5"}
        assert not sheet.mcq_solved
        assert (sheet.mcq_attempts, sheet.mcq_incorrect_attempts, sheet.mcq_wrong_choices) == (3, 2, 6)
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("student@example.com"))
    student_page = client.get("/dashboard/sheet/CB-EVALUATE")
    assert student_page.status_code == 200
    assert "Please review A1." in student_page.text
    assert "N/A" in student_page.text
    assert client.post("/dashboard/sheet/CB-EVALUATE/verify", json={"selectedAnswer": 0}).status_code == 403
    assert client.post("/dashboard/sheet/CB-EVALUATE/state", json={"cells": ["A1", "A2"]}).status_code == 200
    with sessions() as db:
        assert set(db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one().marked) == {"A3", "E5"}
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("admin@example.com"))
    assert client.post(path, data={"A3": "uncompleted", "E5": "uncompleted", "C3": "completed"}).status_code == 200
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one()
        assert sheet.marked == ["C3"]


def test_progress_edit_permissions_and_validation(bank):
    client, sessions = bank
    make_sheet(sessions)
    path = "/admin/sheet/CB-EVALUATE/progress"
    assert client.post(path, data={"C3": "invalid"}).status_code == 422
    assert client.post(path, data={"A1": "invalid"}).status_code == 422
    with sessions() as db:
        assert db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one().marked == ["A1", "A2", "C3"]
    for method in (client.get, client.post):
        assert method("/admin/sheet/missing/progress").status_code == 404
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("student@example.com"))
    assert client.get(path).status_code == 403
    assert client.post(path, data={"C3": "uncompleted"}).status_code == 403
    client.cookies.clear()
    assert client.get(path, follow_redirects=False).status_code == 303
    assert client.post(path, data={"C3": "uncompleted"}, follow_redirects=False).status_code == 303


def test_whole_sheet_lock_blocks_student_writes_and_can_reopen(bank):
    client, sessions = bank
    make_sheet(sessions)
    path = "/admin/sheet/CB-EVALUATE/progress"
    for status in ("na", "uncompleted", "locked"):
        client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("admin@example.com"))
        assert client.post(path, data={"sheet_status": status, "note": "Please speak to your teacher."}).status_code == 200
        with sessions() as db:
            sheet = db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one()
            assert sheet.progress_locked
            assert sheet.marked == ["A1", "A2", "C3"]
            assert sheet.mcq_attempts == 3
        client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("student@example.com"))
        page = client.get("/dashboard/sheet/CB-EVALUATE")
        assert page.status_code == 200
        assert "Locked by teacher" in page.text
        assert 'data-action="verify"' not in page.text.split("<script>")[0]
        assert 'role="button" tabindex="0"' not in page.text
        assert client.post("/dashboard/sheet/CB-EVALUATE/state", json={"cell": "A1"}).status_code == 403
        assert client.post("/dashboard/sheet/CB-EVALUATE/state", json={"cells": []}).status_code == 403
        assert client.post("/dashboard/sheet/CB-EVALUATE/verify", json={"selectedAnswer": 0}).status_code == 403
        assert client.post("/sheet/CB-EVALUATE/details", data={"student_name": "Changed"}).status_code == 403
        assert client.get("/dashboard/assignments").status_code == 200
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("admin@example.com"))
    assert client.post(path, data={"sheet_status": "invalid"}).status_code == 422
    assert client.post(path, data={"sheet_status": "open"}).status_code == 200
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("student@example.com"))
    assert client.post("/dashboard/sheet/CB-EVALUATE/state", json={"cell": "A1"}).status_code == 200
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one()
        assert not sheet.progress_locked
        assert sheet.marked == ["A2", "C3"]
        assert sheet.mcq_attempts == 3
