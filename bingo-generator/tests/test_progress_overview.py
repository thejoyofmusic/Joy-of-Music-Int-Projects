import re
from datetime import datetime, timezone

import pytest

from app import auth
from app.models import BingoQuestionList, BingoSheet, GRID_POSITIONS, User
from tests.auth_helpers import session_cookie_value
from tests.test_question_bank import bank


def overview_data(sessions):
    with sessions() as db:
        db.add_all([User(email="beta@example.com", student_name="Beta", role="user"),
                    User(email="gamma@example.com", student_name="Gamma", role="user"),
                    User(email="empty@example.com", student_name="No Sheets", role="user")])
        ids = [row.id for row in db.query(BingoQuestionList).limit(24)]
        for code, email, marks, solved, updated in (
            ("CB-COMPLETE", "student@example.com", list(GRID_POSITIONS), True, datetime(2026, 1, 1)),
            ("CB-STARTED", "beta@example.com", ["A1", "A2"], False, datetime(2026, 2, 1)),
            ("CB-NEW", "gamma@example.com", [], False, None),
        ):
            db.add(BingoSheet(sheet_id=code, student_name=email, parent_name="", parent_email="",
                              parent_whatsapp="", assigned_email=email, question_list=ids,
                              multiple_choice_question_id=1, marked_cells=marks, mcq_solved=solved,
                              progress_updated_at=updated))
        db.commit()


def rows(page):
    return re.findall(r'<td class="sid">(CB-[A-Z]+)</td>', page.text)


def test_progress_filters_and_search_combine(bank):
    client, sessions = bank
    overview_data(sessions)
    for value, expected in (("completed", ["CB-COMPLETE"]), ("in_progress", ["CB-STARTED"]),
                            ("not_started", ["CB-NEW"])):
        page = client.get("/admin", params={"progress": value})
        assert page.status_code == 200
        assert rows(page) == expected
    page = client.get("/admin", params={"progress": "no_sheets"})
    assert "No Sheets" in page.text
    assert rows(page) == []
    assert rows(client.get("/admin", params={"q": "beta", "progress": "in_progress"})) == ["CB-STARTED"]
    assert rows(client.get("/admin", params={"q": "beta", "progress": "completed"})) == []
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-STARTED").one()
        sheet.evaluation_status = "na"
        db.commit()
    assert rows(client.get("/admin", params={"progress": "na"})) == ["CB-STARTED"]
    assert rows(client.get("/admin", params={"progress": "locked"})) == ["CB-STARTED"]
    assert rows(client.get("/admin", params={"progress": "in_progress"})) == ["CB-STARTED"]


def test_progress_sorting_and_last_update_display(bank):
    client, sessions = bank
    overview_data(sessions)
    assert rows(client.get("/admin", params={"sort": "updated_desc"})) == ["CB-STARTED", "CB-COMPLETE", "CB-NEW"]
    assert rows(client.get("/admin", params={"sort": "updated_asc"})) == ["CB-COMPLETE", "CB-STARTED", "CB-NEW"]
    assert rows(client.get("/admin", params={"sort": "progress_desc"})) == ["CB-COMPLETE", "CB-STARTED", "CB-NEW"]
    assert rows(client.get("/admin", params={"sort": "progress_asc"})) == ["CB-NEW", "CB-STARTED", "CB-COMPLETE"]
    page = client.get("/admin")
    assert "100%" in page.text and "8%" in page.text and "No updates yet" in page.text
    assert "Updated (Pacific)" in page.text and "PST" in page.text
    assert client.get("/admin?progress=invalid").status_code == 422
    assert client.get("/admin?sort=invalid").status_code == 422


def test_teacher_and_student_updates_are_recorded_without_counting_retries(bank):
    client, sessions = bank
    overview_data(sessions)
    before = datetime.now(timezone.utc).replace(tzinfo=None)
    assert client.post("/admin/sheet/CB-COMPLETE/progress", data={"A1": "uncompleted"}).status_code == 200
    with sessions() as db:
        teacher_updated = db.query(BingoSheet).filter_by(sheet_id="CB-COMPLETE").one().progress_updated_at
        assert teacher_updated >= before
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-COMPLETE").one()
        sheet.mcq_solved = False
        db.commit()
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("student@example.com"))
    assert client.post("/dashboard/sheet/CB-COMPLETE/state", json={"cell": "A2"}).status_code == 200
    assert client.post("/dashboard/sheet/CB-COMPLETE/verify", json={"selectedAnswer": 1}).status_code == 200
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-COMPLETE").one()
        first_attempt_updated = sheet.progress_updated_at
        assert first_attempt_updated >= teacher_updated
        assert sheet.mcq_attempts == 1
    assert client.post("/dashboard/sheet/CB-COMPLETE/verify", json={"selectedAnswer": 1}).status_code == 200
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-COMPLETE").one()
        assert sheet.progress_updated_at == first_attempt_updated
        assert sheet.mcq_attempts == 1
    assert client.get("/admin?progress=all&sort=updated_desc").status_code == 403


def test_multiple_sheets_are_filtered_and_ordered_within_student(bank):
    client, sessions = bank
    overview_data(sessions)
    with sessions() as db:
        source = db.query(BingoSheet).filter_by(sheet_id="CB-COMPLETE").one()
        db.add(BingoSheet(sheet_id="CB-SECOND", student_name=source.student_name, parent_name="",
                          parent_email="", parent_whatsapp="", assigned_email=source.assigned_email,
                          question_list=source.question_list, multiple_choice_question_id=1,
                          marked_cells=["A1"], progress_updated_at=datetime(2026, 3, 1)))
        db.commit()
    assert rows(client.get("/admin?sort=updated_desc")) == ["CB-SECOND", "CB-COMPLETE", "CB-STARTED", "CB-NEW"]
    assert rows(client.get("/admin?progress=completed")) == ["CB-COMPLETE"]
    assert rows(client.get("/admin?progress=in_progress")) == ["CB-SECOND", "CB-STARTED"]


def test_not_completed_lock_does_not_hide_partial_progress(bank):
    client, sessions = bank
    overview_data(sessions)
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-STARTED").one()
        sheet.evaluation_status = "uncompleted"
        db.commit()
    assert rows(client.get("/admin?progress=in_progress")) == ["CB-STARTED"]
    assert set(rows(client.get("/admin?progress=uncompleted"))) == {"CB-STARTED", "CB-NEW"}
    assert rows(client.get("/admin?progress=locked")) == ["CB-STARTED"]
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-STARTED").one()
        assert sheet.progress_locked
        sheet.marked_cells = []
        sheet.last_activity_at = datetime(2026, 3, 1)
        db.commit()
    assert rows(client.get("/admin?progress=in_progress")) == ["CB-STARTED"]


def test_oldest_update_uses_oldest_sheet_for_students_with_multiple_sheets(bank):
    client, sessions = bank
    overview_data(sessions)
    with sessions() as db:
        source = db.query(BingoSheet).filter_by(sheet_id="CB-COMPLETE").one()
        db.add(BingoSheet(sheet_id="CB-SECOND", student_name=source.student_name, parent_name="",
                          parent_email="", parent_whatsapp="", assigned_email=source.assigned_email,
                          question_list=source.question_list, multiple_choice_question_id=1,
                          marked_cells=["A1"], progress_updated_at=datetime(2026, 3, 1)))
        db.commit()
    assert rows(client.get("/admin?sort=updated_asc")) == ["CB-COMPLETE", "CB-SECOND", "CB-STARTED", "CB-NEW"]


FILTER_CASES = {
    "all": {"CB-FRESH", "CB-PARTIAL", "CB-DONE", "CB-REVIEW", "CB-NA", "CB-MANUAL",
            "CB-FUTURE", "CB-CLOSED", "CB-WINDOW", "CB-HISTORY", "CB-ATTEMPT", "CB-UNASSIGNED"},
    "not_started": {"CB-FRESH", "CB-FUTURE"},
    "in_progress": {"CB-PARTIAL", "CB-REVIEW", "CB-NA", "CB-MANUAL", "CB-CLOSED", "CB-WINDOW",
                    "CB-HISTORY", "CB-ATTEMPT", "CB-UNASSIGNED"},
    "completed": {"CB-DONE"},
    "uncompleted": {"CB-FRESH", "CB-PARTIAL", "CB-REVIEW", "CB-MANUAL", "CB-FUTURE",
                    "CB-CLOSED", "CB-WINDOW", "CB-HISTORY", "CB-ATTEMPT", "CB-UNASSIGNED"},
    "na": {"CB-NA"},
    "locked": {"CB-REVIEW", "CB-NA", "CB-MANUAL", "CB-FUTURE", "CB-CLOSED"},
    "no_sheets": set(),
}
SORT_CASES = ("updated_desc", "updated_asc", "progress_desc", "progress_asc", "name")


def filter_matrix_data(sessions):
    with sessions() as db:
        ids = [row.id for row in db.query(BingoQuestionList).limit(24)]
        cases = [
            ("FRESH", [], False, "open", None, None, None, 0),
            ("PARTIAL", ["A1"], False, "open", None, None, None, 0),
            ("DONE", list(GRID_POSITIONS), True, "open", None, None, None, 0),
            ("REVIEW", ["A1", "A2"], False, "uncompleted", None, None, None, 0),
            ("NA", ["A1"], False, "na", None, None, None, 0),
            ("MANUAL", ["A1"], False, "locked", None, None, None, 0),
            ("FUTURE", [], False, "open", datetime(2099, 1, 1), None, None, 0),
            ("CLOSED", ["A1"], False, "open", None, datetime(2000, 1, 1), None, 0),
            ("WINDOW", ["A1"], False, "open", datetime(2000, 1, 1), datetime(2099, 1, 1), None, 0),
            ("HISTORY", [], False, "open", None, None, datetime(2026, 1, 1), 0),
            ("ATTEMPT", [], False, "open", None, None, None, 1),
            ("UNASSIGNED", ["A1"], False, "open", None, None, None, 0),
        ]
        for code, marks, solved, state, opening, closing, activity, attempts in cases:
            email = None if code == "UNASSIGNED" else f"{code.lower()}@example.com"
            if email:
                db.add(User(email=email, student_name=f"Student {code}", role="user",
                            parent_name=f"Parent {code}"))
            db.add(BingoSheet(sheet_id=f"CB-{code}", student_name=f"Student {code}",
                              parent_name=f"Parent {code}", parent_email="", parent_whatsapp="",
                              assigned_email=email, question_list=ids, multiple_choice_question_id=1,
                              marked_cells=marks, mcq_solved=solved, evaluation_status=state,
                              opens_at=opening, closes_at=closing, last_activity_at=activity,
                              mcq_attempts=attempts))
        db.commit()


@pytest.mark.parametrize("progress", FILTER_CASES)
@pytest.mark.parametrize("sort", SORT_CASES)
def test_every_filter_with_every_sort(bank, progress, sort):
    client, sessions = bank
    filter_matrix_data(sessions)
    page = client.get("/admin", params={"progress": progress, "sort": sort})
    assert page.status_code == 200
    assert set(rows(page)) == FILTER_CASES[progress]
    assert page.context["progress_filter"] == progress
    assert page.context["sort_order"] == sort
    if progress == "no_sheets":
        # Existing fixture student has no sheets; the 11 assigned matrix accounts must be absent.
        assert [account.email for account in page.context["accounts"]] == ["student@example.com"]
    elif progress != "all":
        displayed = {account.email for account in page.context["accounts"]}
        assert displayed == {code.removeprefix("CB-").lower() + "@example.com"
                             for code in FILTER_CASES[progress] if code != "CB-UNASSIGNED"}


@pytest.mark.parametrize("progress", FILTER_CASES)
def test_each_filter_combines_with_search_and_keeps_selection(bank, progress):
    client, sessions = bank
    filter_matrix_data(sessions)
    page = client.get("/admin", params={"q": "Parent REVIEW", "progress": progress, "sort": "name"})
    assert page.status_code == 200
    assert set(rows(page)) == ({"CB-REVIEW"} & FILTER_CASES[progress])
    assert page.context["progress_filter"] == progress
    assert page.context["sort_order"] == "name"
    assert page.context["query"] == "Parent REVIEW"


def test_student_name_sort_uses_profile_name_and_email_fallback(bank):
    client, sessions = bank
    overview_data(sessions)
    page = client.get("/admin?sort=name")
    assert [account.email for account in page.context["accounts"]] == [
        "beta@example.com", "gamma@example.com", "empty@example.com", "student@example.com",
    ]
    assert rows(page) == ["CB-STARTED", "CB-NEW", "CB-COMPLETE"]


@pytest.mark.parametrize("teacher_status", ["open", "locked", "uncompleted", "na"])
def test_teacher_status_never_hides_actual_work(bank, teacher_status):
    client, sessions = bank
    overview_data(sessions)
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-STARTED").one()
        sheet.evaluation_status = teacher_status
        db.commit()
    assert rows(client.get("/admin?progress=in_progress&q=beta")) == ["CB-STARTED"]
    if teacher_status == "na":
        assert rows(client.get("/admin?progress=na&q=beta")) == ["CB-STARTED"]
        assert rows(client.get("/admin?progress=uncompleted&q=beta")) == []
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-STARTED").one()
        assert sheet.evaluation_status == teacher_status
        assert sheet.marked == ["A1", "A2"]
