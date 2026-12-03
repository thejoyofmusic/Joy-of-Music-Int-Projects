from app import auth
from tests.auth_helpers import session_cookie_value
from tests.test_question_bank import bank
from tests.test_admin_progress import make_sheet


def test_sheet_workspace_contains_editors_and_opens_requested_tab(bank):
    client, sessions = bank
    make_sheet(sessions)
    for suffix, tab in (("", "board"), ("/progress", "progress"), ("/edit", "clues")):
        page = client.get("/admin/sheet/CB-EVALUATE" + suffix)
        assert page.status_code == 200
        assert 'id="toggle-edit"' in page.text
        assert 'id="sheet-status"' in page.text
        assert 'role="tab"' not in page.text
        assert 'name="clue_A1"' in page.text
        assert 'id="evaluation-form"' in page.text
        assert 'id="clue-A1"' in page.text
        assert "Edit sheet and clues" not in page.text
        assert 'aria-label="Admin navigation"' not in page.text
    response = client.post("/admin/sheet/CB-EVALUATE/progress",
                           data={"sheet_status": "locked"}, follow_redirects=False)
    assert response.headers["location"].endswith("#progress")
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("student@example.com"))
    page = client.get("/sheet/CB-EVALUATE")
    assert page.status_code == 200
    assert 'id="evaluation-form"' not in page.text
    assert 'id="clue-A1"' not in page.text


def test_inline_save_updates_clues_and_evaluation_together(bank):
    from app.main import sheet_view
    from app.models import BingoSheet
    client, sessions = bank
    make_sheet(sessions)
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one()
        clues = sheet_view(db, sheet)["clues_by_position"]
    data = {f"clue_{position}": text for position, text in clues.items()}
    data.update({"edit_clues": "1", "mcq_id": "1", "sheet_status": "na",
                 "clue_A1": "Updated directly on the tile", "B1": "completed", "note": "Teacher note"})
    response = client.post("/admin/sheet/CB-EVALUATE/progress", data=data, follow_redirects=False)
    assert response.status_code == 303
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one()
        assert sheet.clue_overrides["A1"] == "Updated directly on the tile"
        assert "A1" not in sheet.marked
        assert "B1" in sheet.marked
        assert sheet.evaluation_status == "na"
        assert sheet.evaluation_note == "Teacher note"
        assert sheet.mcq_attempts == 3
    data["clue_A1"] = ""
    data["sheet_status"] = "open"
    assert client.post("/admin/sheet/CB-EVALUATE/progress", data=data).status_code == 422
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one()
        assert sheet.evaluation_status == "na"
        assert sheet.clue_overrides["A1"] == "Updated directly on the tile"
