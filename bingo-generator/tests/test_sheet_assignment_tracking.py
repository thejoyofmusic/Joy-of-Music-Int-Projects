from app import auth
from app.models import BingoSheet
from tests.auth_helpers import session_cookie_value
from tests.test_admin_progress import make_sheet
from tests.test_question_bank import bank


def add_unassigned_sheet(sessions, sheet_id, assigned_email=None):
    with sessions() as db:
        source = db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one()
        db.add(BingoSheet(
            sheet_id=sheet_id, student_name="Unassigned sheet", parent_name="",
            assigned_email=assigned_email,
            parent_email="", parent_whatsapp="", question_list=source.question_list,
            multiple_choice_question_id=source.multiple_choice_question_id,
        ))
        db.commit()


def test_bulk_assignment_and_tracking_filters(bank):
    client, sessions = bank
    make_sheet(sessions)
    add_unassigned_sheet(sessions, "CB-OPEN")
    assert "CB-OPEN" in client.get("/admin?assignment=unassigned&assigned_date=").text
    assert "CB-EVALUATE" not in client.get("/admin?assignment=unassigned").text

    response = client.post("/admin/sheets/manage", data={
        "action": "assign", "sheet_ids": ["CB-EVALUATE", "CB-OPEN"],
        "assigned_email": "new@example.com", "teacher_name": "Priya Raman",
    })
    assert "Assigned 2 bingo sheets." in response.text
    with sessions() as db:
        rows = db.query(BingoSheet).order_by(BingoSheet.id).all()
        assert all(row.assigned_email == "new@example.com" for row in rows)
        assert all(row.assigned_at and row.teacher_name == "Priya Raman" for row in rows)
        assert rows[0].marked == ["A1", "A2"]
        assigned_date = rows[0].assigned_date
    matching = client.get("/admin", params={
        "assignment": "assigned", "teacher": "priya", "assigned_date": assigned_date,
    })
    assert "CB-EVALUATE" in matching.text and "CB-OPEN" in matching.text
    assert "CB-OPEN" not in client.get("/admin?assigned_date=2000-01-01").text
    assert "CB-OPEN" not in client.get("/admin?teacher=other").text

    result = client.post("/admin/sheet/CB-OPEN/assign", data={
        "assigned_email": "another@example.com", "teacher_name": "New Teacher",
    })
    assert result.status_code == 200
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-OPEN").one()
        assert sheet.assigned_email == "another@example.com"
        assert sheet.teacher_name == "New Teacher"


def test_archive_preserves_progress_and_excludes_sheets_from_auto_assignment(bank):
    client, sessions = bank
    make_sheet(sessions)
    add_unassigned_sheet(sessions, "CB-ARCHIVED")
    add_unassigned_sheet(sessions, "CB-FIRST")
    add_unassigned_sheet(sessions, "CB-SECOND")
    manage = "/admin/sheets/manage"
    auto = "/admin/sheets/auto-assign"

    archived = client.post(manage, data={
        "action": "archive", "sheet_ids": ["CB-EVALUATE", "CB-ARCHIVED"],
    })
    assert "Archived 2 bingo sheets." in archived.text
    assert "CB-EVALUATE" not in client.get("/admin").text
    assert "CB-EVALUATE" in client.get("/admin?archive=archived").text
    assert client.get("/admin/sheet/CB-EVALUATE/pdf").status_code == 200

    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("student@example.com"))
    assert client.get("/dashboard/sheet/CB-EVALUATE").status_code == 403
    assert client.post(auto, data={"emails": "a@example.com"}).status_code == 403
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("admin@example.com"))

    assert client.post(auto, data={"emails": "one@example.com, invalid"}).status_code == 422
    assert client.post(auto, data={"emails": "a@example.com b@example.com c@example.com"}).status_code == 409
    with sessions() as db:
        assert db.query(BingoSheet).filter_by(assigned_email=None).count() == 3

    result = client.post(auto, data={
        "emails": "ONE@example.com, one@example.com\ntwo@example.com",
        "teacher_name": "Priya",
    })
    assert "Assigned 2 bingo sheets." in result.text
    assert client.post(manage, data={
        "action": "restore", "sheet_ids": ["CB-EVALUATE"],
    }).status_code == 200
    with sessions() as db:
        sheets = {sheet.sheet_id: sheet for sheet in db.query(BingoSheet)}
        assert sheets["CB-FIRST"].assigned_email == "one@example.com"
        assert sheets["CB-SECOND"].assigned_email == "two@example.com"
        assert sheets["CB-ARCHIVED"].assigned_email is None
        assert sheets["CB-EVALUATE"].marked == ["A1", "A2", "C3"]
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("student@example.com"))
    assert client.get("/dashboard/sheet/CB-EVALUATE").status_code == 200


def test_auto_assign_includes_blank_legacy_emails(bank):
    client, sessions = bank
    make_sheet(sessions)
    add_unassigned_sheet(sessions, "CB-EMPTY", "")
    add_unassigned_sheet(sessions, "CB-WHITESPACE", " \t ")
    listing = client.get("/admin?assignment=unassigned")
    assert "CB-EMPTY" in listing.text and "CB-WHITESPACE" in listing.text

    result = client.post("/admin/sheets/auto-assign", data={
        "emails": "first@example.com, second@example.com",
    })
    assert "Assigned 2 bingo sheets." in result.text
    with sessions() as db:
        sheets = {sheet.sheet_id: sheet for sheet in db.query(BingoSheet)}
        assert sheets["CB-EMPTY"].assigned_email == "first@example.com"
        assert sheets["CB-WHITESPACE"].assigned_email == "second@example.com"
        assert sheets["CB-EVALUATE"].assigned_email == "student@example.com"
