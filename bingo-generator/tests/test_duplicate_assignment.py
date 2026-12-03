from app import auth
from app.models import BingoPreview, BingoSheet, User
from tests.auth_helpers import session_cookie_value
from tests.test_question_bank import bank
from tests.test_admin_progress import make_sheet


def test_duplicate_can_target_another_student_and_confirm(bank):
    client, sessions = bank
    make_sheet(sessions)
    with sessions() as db:
        db.add(User(email="other@example.com", role="user", student_name="Other Student",
                    parent_name="Other Parent", parent_email="parent@example.com", parent_whatsapp="+15550109999"))
        db.commit()
    path = "/admin/sheet/CB-EVALUATE/duplicate"
    page = client.get(path)
    assert page.status_code == 200
    assert "Other Student" in page.text
    response = client.post(path, data={"student_email": "other@example.com"}, follow_redirects=False)
    assert response.status_code == 303
    token = response.headers["location"].split("/")[-1]
    with sessions() as db:
        preview = db.get(BingoPreview, token)
        item = preview.items[0]
        new_id = item["sheet_id"]
        assert item["assigned_email"] == "other@example.com"
        assert item["student_name"] == "Other Student"
        assert item["parent_name"] == "Other Parent"
        assert item["parent_email"] == "parent@example.com"
        source = db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one()
        assert item["question_list"] == source.question_list
        assert db.query(BingoSheet).count() == 1
    response = client.post(response.headers["location"], data={"revision": "0", "action": "confirm"})
    assert response.status_code == 200
    with sessions() as db:
        copy = db.query(BingoSheet).filter_by(sheet_id=new_id).one()
        assert copy.assigned_email == "other@example.com"
        assert copy.marked == [] and copy.mcq_attempts == 0
        assert copy.evaluation_status == "open"
        source = db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one()
        assert source.assigned_email == "student@example.com"
        assert source.marked == ["A1", "A2", "C3"]


def test_duplicate_validates_student_and_permissions(bank):
    client, sessions = bank
    make_sheet(sessions)
    path = "/admin/sheet/CB-EVALUATE/duplicate"
    for email in ("admin@example.com", "missing@example.com"):
        assert client.post(path, data={"student_email": email}).status_code == 422
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("student@example.com"))
    assert client.get(path).status_code == 403
    assert client.post(path, data={"student_email": "student@example.com"}).status_code == 403
