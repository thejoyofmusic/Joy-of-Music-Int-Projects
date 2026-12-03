from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

import pytest

from app import auth, models
from app.main import parse_schedule_time
from app.models import BingoSheet
from tests.auth_helpers import session_cookie_value
from tests.test_question_bank import bank
from tests.test_admin_progress import make_sheet


def test_access_window_boundaries_and_manual_lock():
    opening = datetime(2030, 1, 2, 17, 0)
    closing = opening + timedelta(hours=1)
    sheet = BingoSheet(evaluation_status="open", opens_at=opening, closes_at=closing)
    assert sheet.access_label_at(opening - timedelta(seconds=1)) == "Not open yet"
    assert sheet.access_label_at(opening) == "Open"
    assert sheet.access_label_at(closing - timedelta(seconds=1)) == "Open"
    assert sheet.access_label_at(closing) == "Closed"
    sheet.evaluation_status = "locked"
    assert sheet.access_label_at(opening) == "Locked"
    sheet.evaluation_status = "na"
    assert sheet.access_label_at(opening) == "N/A - Not applicable"
    sheet.evaluation_status = "open"
    sheet.opens_at = None
    assert sheet.access_label_at(opening - timedelta(days=1)) == "Open"
    sheet.closes_at = None
    assert sheet.access_label_at(closing) == "Open"


def test_schedule_timezone_and_daylight_saving_validation():
    zone = ZoneInfo("America/Los_Angeles")
    assert parse_schedule_time("2030-01-02T09:00", zone) == datetime(2030, 1, 2, 17)
    assert parse_schedule_time("2030-07-02T09:00", zone) == datetime(2030, 7, 2, 16)
    assert parse_schedule_time("", zone) is None
    for invalid in ("not-a-date", "2030-01-02T09:00+03:00", "2030-03-10T02:30", "2030-11-03T01:30"):
        with pytest.raises(ValueError):
            parse_schedule_time(invalid, zone)


def test_save_schedule_validate_and_clear(bank):
    client, sessions = bank
    make_sheet(sessions)
    path = "/admin/sheet/CB-EVALUATE/progress"
    values = {"sheet_status": "open", "opens_at": "2030-01-02T09:00",
              "closes_at": "2030-01-02T10:00", "schedule_timezone": "America/Los_Angeles"}
    assert client.post(path, data=values).status_code == 200
    with sessions() as db:
        sheet = db.query(BingoSheet).filter_by(sheet_id="CB-EVALUATE").one()
        assert sheet.opens_at == datetime(2030, 1, 2, 17)
        assert sheet.closes_at == datetime(2030, 1, 2, 18)
        assert sheet.schedule_local_value("opens_at") == "2030-01-02T09:00"
        assert "PST" in sheet.schedule_summary
    for change in ({"closes_at": "2030-01-02T08:00"}, {"closes_at": "2030-01-02T09:00"},
                   {"opens_at": "invalid"}, {"schedule_timezone": "Not/AZone"}):
        assert client.post(path, data={**values, **change}).status_code == 422
    with sessions() as db:
        assert db.query(BingoSheet).one().closes_at == datetime(2030, 1, 2, 18)
    assert client.post(path, data={**values, "opens_at": "", "closes_at": ""}).status_code == 200
    with sessions() as db:
        sheet = db.query(BingoSheet).one()
        assert sheet.opens_at is None and sheet.closes_at is None
        assert not sheet.progress_locked


def test_schedule_enforces_student_writes_without_restart(bank, monkeypatch):
    client, sessions = bank
    make_sheet(sessions)
    opening = datetime(2030, 1, 2, 17, tzinfo=timezone.utc)
    with sessions() as db:
        sheet = db.query(BingoSheet).one()
        sheet.opens_at = opening.replace(tzinfo=None)
        sheet.closes_at = (opening + timedelta(hours=1)).replace(tzinfo=None)
        sheet.mcq_solved = False
        db.commit()
    class Clock(datetime):
        value = opening - timedelta(seconds=1)
        @classmethod
        def now(cls, tz=None):
            return cls.value.astimezone(tz) if tz else cls.value.replace(tzinfo=None)
    monkeypatch.setattr(models, "datetime", Clock)
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("student@example.com"))
    for instant, expected in ((opening - timedelta(seconds=1), 403),
                              (opening, 200),
                              (opening + timedelta(hours=1), 403)):
        Clock.value = instant
        assert client.post("/dashboard/sheet/CB-EVALUATE/state", json={"cell": "A3"}).status_code == expected
        assert client.post("/dashboard/sheet/CB-EVALUATE/verify", json={"selectedAnswer": 0}).status_code == expected
        assert client.post("/sheet/CB-EVALUATE/details", data={"student_name": "Student"}).status_code in ({200} if expected == 200 else {403})
        page = client.get("/dashboard/sheet/CB-EVALUATE")
        assert page.status_code == 200
        assert "PST" in page.text
        if expected == 403:
            assert "editing and answers are disabled" in page.text
    client.cookies.set(auth.SESSION_COOKIE_NAME, session_cookie_value("admin@example.com"))
    assert client.get("/admin/sheet/CB-EVALUATE").status_code == 200
    with sessions() as db:
        assert db.query(BingoSheet).one().mcq_attempts == 4
