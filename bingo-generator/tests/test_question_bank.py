import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import auth
from app.database import Base, get_db
from app.main import app, random_board, ordered_clue_texts
from app.models import BingoQuestionList, MultipleChoiceQuestionList, BingoSheet, User
from app.seed import seed_bingo_questions
from tests.auth_helpers import session_cookie_value
from conftest import BINGO_RESOURCES


@pytest.fixture
def bank(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'bank.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    with sessions() as db:
        db.add_all([User(email="admin@example.com", role="admin"),
                    User(email="student@example.com", role="user")])
        db.add(MultipleChoiceQuestionList(
            question="Original C3", options=["First", "Second"], answer_key="A",
        ))
        db.commit()
        seed_bingo_questions(db, BINGO_RESOURCES)

    def override_db():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("admin@example.com"))
    yield client, sessions
    client.close()
    app.dependency_overrides.pop(get_db)
    engine.dispose()


def test_question_bank_add_tag_archive_and_restart(bank):
    client, sessions = bank
    assert client.get("/admin/questions").status_code == 200
    assert client.get("/admin/questions/clues/new").status_code == 200
    assert client.get("/admin/questions/mcq/new").status_code == 200
    response = client.post("/admin/questions/clues/new", data={
        "text": "A new concert clue", "difficulty": "hard",
    })
    assert response.status_code == 200
    assert "Changes saved" in response.text
    with sessions() as db:
        clue = db.query(BingoQuestionList).filter_by(text="A new concert clue").one()
        clue_id = clue.id
        seed_bingo_questions(db, BINGO_RESOURCES)
        assert db.get(BingoQuestionList, clue_id).active
        assert db.get(BingoQuestionList, clue_id).difficulty == "hard"
    assert "A new concert clue" in client.get("/admin/questions?difficulty=hard&q=concert").text
    assert "A new concert clue" not in client.get("/admin/questions?difficulty=easy").text
    assert client.post("/admin/questions/clues/new", data={
        "text": "a NEW concert clue", "difficulty": "easy",
    }).status_code == 422
    response = client.post(f"/admin/questions/clues/{clue_id}/status", data={"action": "archive"})
    assert "A new concert clue" in response.text
    with sessions() as db:
        seed_bingo_questions(db, BINGO_RESOURCES)
        assert not db.get(BingoQuestionList, clue_id).active
    assert client.post(f"/admin/questions/clues/{clue_id}/status",
                       data={"action": "restore"}).status_code == 200


def test_clue_edit_preserves_assigned_sheet_and_retired_source(bank):
    client, sessions = bank
    with sessions() as db:
        questions = db.query(BingoQuestionList).order_by(BingoQuestionList.id).limit(24).all()
        original = questions[0]
        clue_id, original_text = original.id, original.text
        sheet = BingoSheet(
            sheet_id="CB-PRESERVE", student_name="Student", parent_name="",
            parent_email="", parent_whatsapp="", assigned_email="student@example.com",
            question_list=[row.id for row in questions], multiple_choice_question_id=1,
        )
        db.add(sheet)
        db.commit()
    response = client.post(f"/admin/questions/clues/{clue_id}/edit", data={
        "text": "Revised wording for future boards", "difficulty": "medium",
    })
    assert response.status_code == 200
    with sessions() as db:
        seed_bingo_questions(db, BINGO_RESOURCES)
        old = db.get(BingoQuestionList, clue_id)
        assert old.text == original_text
        assert not old.active
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-PRESERVE").one()
        assert ordered_clue_texts(db, sheet)[0] == original_text
        assert db.query(BingoQuestionList).filter_by(
            text="Revised wording for future boards", active=True, difficulty="medium",
        ).one()


def test_mcq_form_validates_answer_and_preserves_old_question(bank):
    client, sessions = bank
    values = {
        "question": "Choose the second option", "option_A": "First",
        "option_B": "Second", "option_C": "", "option_D": "", "difficulty": "easy",
    }
    invalid = client.post("/admin/questions/mcq/new", data={**values, "answer_key": "D"})
    assert invalid.status_code == 422
    assert "Choose the second option" in invalid.text
    response = client.post("/admin/questions/mcq/new", data={**values, "answer_key": "B"})
    assert response.status_code == 200
    with sessions() as db:
        question = db.query(MultipleChoiceQuestionList).filter_by(question=values["question"]).one()
        question_id = question.id
        assert question.answer_key == "B"
        assert question.options == ["First", "Second"]
    edited = client.post(f"/admin/questions/mcq/{question_id}/edit", data={
        **values, "question": "Updated wording", "answer_key": "A",
    })
    assert edited.status_code == 200
    with sessions() as db:
        assert not db.get(MultipleChoiceQuestionList, question_id).active
        assert db.get(MultipleChoiceQuestionList, question_id).answer_key == "B"
        updated = db.query(MultipleChoiceQuestionList).filter_by(question="Updated wording").one()
        db.get(MultipleChoiceQuestionList, 1).active = False
        db.commit()
        for _ in range(5):
            _, selected_mcq, error = random_board(db)
            assert error is None
            assert selected_mcq == updated.id


def test_question_tools_require_admin(bank):
    client, _ = bank
    client.cookies.clear()
    assert client.get("/admin/questions", follow_redirects=False).status_code == 303
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("student@example.com"))
    for path in ("/admin/questions", "/admin/questions/clues/new", "/admin/questions/mcq/1/edit"):
        assert client.get(path).status_code == 403
    for path in ("/admin/questions/clues/new", "/admin/questions/clues/1/edit",
                 "/admin/questions/mcq/1/status"):
        assert client.post(path, data={"text": "Unauthorized", "action": "archive"}).status_code == 403


@pytest.mark.parametrize("kind,model", [
    ("clues", BingoQuestionList), ("mcq", MultipleChoiceQuestionList),
])
def test_delete_hides_question_and_preserves_existing_sheet(bank, kind, model):
    client, sessions = bank
    with sessions() as db:
        clues = db.query(BingoQuestionList).order_by(BingoQuestionList.id).limit(24).all()
        question = db.query(model).first()
        question_id = question.id
        wording = question.text if kind == "clues" else question.question
        sheet = BingoSheet(
            sheet_id="CB-DELETE", student_name="Student", parent_name="",
            parent_email="", parent_whatsapp="", assigned_email="student@example.com",
            question_list=[row.id for row in clues], multiple_choice_question_id=1,
        )
        db.add(sheet)
        db.commit()
    assert "Delete" in client.get(f"/admin/questions?kind={kind}").text
    response = client.post(f"/admin/questions/{kind}/{question_id}/status", data={"action": "delete"})
    assert response.status_code == 200
    for state in ("active", "archived"):
        assert wording not in client.get(
            "/admin/questions", params={"kind": kind, "state": state},
        ).text
    assert client.get(f"/admin/questions/{kind}/{question_id}/edit").status_code == 404
    assert client.post(f"/admin/questions/{kind}/{question_id}/edit", data={}).status_code == 404
    assert client.post(f"/admin/questions/{kind}/{question_id}/status",
                       data={"action": "restore"}).status_code == 404
    with sessions() as db:
        seed_bingo_questions(db, BINGO_RESOURCES)
        question = db.get(model, question_id)
        assert question.deleted and not question.active
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-DELETE").one()
        if kind == "clues":
            assert ordered_clue_texts(db, sheet)[0] == wording
        else:
            assert sheet.mc_question.question == wording
