from io import BytesIO
from zipfile import ZipFile

from docx import Document

from app import auth
from app.models import BingoSheet
from tests.auth_helpers import session_cookie_value
from tests.test_question_bank import bank
from tests.test_admin_progress import make_sheet


def test_admin_downloads_single_and_combined_pdf(bank):
    client, sessions = bank
    make_sheet(sessions)
    with sessions() as db:
        source = db.query(BingoSheet).one()
        source.clue_overrides = {"A1": "A custom printed clue"}
        db.add(BingoSheet(sheet_id="CB-SECOND", student_name="Second Student", parent_name="",
                          parent_email="", parent_whatsapp="", question_list=source.question_list,
                          multiple_choice_question_id=1))
        db.commit()
    response = client.get("/admin/sheet/CB-EVALUATE/pdf")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF-")
    assert 'CB-EVALUATE.pdf' in response.headers["content-disposition"]
    response = client.post("/admin/sheets/download",
                           data={"sheet_ids": ["CB-EVALUATE", "CB-SECOND", "CB-EVALUATE"], "format": "pdf"})
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF-")
    assert "Sheets.pdf" in response.headers["content-disposition"]
    with sessions() as db:
        assert db.query(BingoSheet).count() == 2
        assert db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one().marked == ["A1", "A2", "C3"]


def test_bulk_word_zip_contains_selected_sheet_and_overrides(bank):
    client, sessions = bank
    make_sheet(sessions)
    with sessions() as db:
        db.query(BingoSheet).one().clue_overrides = {"A1": "Printed override"}
        db.commit()
    response = client.post("/admin/sheets/download", data={"sheet_ids": ["CB-EVALUATE"], "format": "docx_zip"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(response.content)) as archive:
        assert len(archive.namelist()) == 1
        document = Document(BytesIO(archive.read(archive.namelist()[0])))
        assert any("Printed override" in cell.text
                   for table in document.tables for row in table.rows for cell in row.cells)


def test_pdf_and_bulk_download_validate_selection_and_questions(bank):
    client, sessions = bank
    make_sheet(sessions)
    path = "/admin/sheets/download"
    assert client.post(path, data={"format": "pdf"}).status_code == 422
    assert client.post(path, data={"format": "invalid", "sheet_ids": ["CB-EVALUATE"]}).status_code == 422
    assert client.post(path, data={"format": "pdf", "sheet_ids": [f"CB-{i}" for i in range(101)]}).status_code == 422
    assert client.post(path, data={"format": "pdf", "sheet_ids": ["CB-EVALUATE", "missing"]}).status_code == 404
    assert client.get("/admin/sheet/missing/pdf").status_code == 404
    with sessions() as db:
        db.query(BingoSheet).one().question_list = []
        db.commit()
    assert client.get("/admin/sheet/CB-EVALUATE/pdf").status_code == 400
    assert client.post(path, data={"format": "pdf", "sheet_ids": ["CB-EVALUATE"]}).status_code == 400


def test_pdf_downloads_are_admin_only(bank):
    client, sessions = bank
    make_sheet(sessions)
    client.cookies.clear()
    assert client.get("/admin/sheet/CB-EVALUATE/pdf", follow_redirects=False).status_code == 303
    assert client.post("/admin/sheets/download", follow_redirects=False).status_code == 303
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("student@example.com"))
    assert client.get("/admin/sheet/CB-EVALUATE/pdf").status_code == 403
    assert client.post("/admin/sheets/download", data={"sheet_ids": ["CB-EVALUATE"], "format": "pdf"}).status_code == 403
