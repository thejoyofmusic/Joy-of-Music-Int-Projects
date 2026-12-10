"""Pytest fixtures for the web app's temporary database.

Environment for the web app is configured here, before any test module imports
``app.database`` (which builds the engine at import time).
"""

import os
import tempfile
from pathlib import Path

import pytest

BINGO_RESOURCES = Path(__file__).resolve().parent.parent / "resources"

_TEST_DB_DIR = Path(tempfile.mkdtemp(prefix="bingo-test-db-"))
os.environ.setdefault("BINGO_DATABASE_URL", f"sqlite:///{_TEST_DB_DIR / 'test.db'}")
os.environ.setdefault("SESSION_SECRET", "test-session-secret")
os.environ.setdefault("GOOGLE_CLIENT_ID", "test-client-id")
os.environ.setdefault("GOOGLE_CLIENT_SECRET", "test-client-secret")
os.environ.setdefault("GOOGLE_REDIRECT_URI", "http://testserver/auth/callback")
os.environ.setdefault("ADMIN_EMAILS", "admin@example.com")
# Session cookies must work over the TestClient's http:// base URL.
os.environ.setdefault("SESSION_COOKIE_SECURE", "false")

CONCERT_DOCX = BINGO_RESOURCES / "input_bingo_questions.docx"
MCQ_DOCX = BINGO_RESOURCES / "input_multiple_choice_Q&A.docx"


@pytest.fixture
def bingo_root():
    return BINGO_RESOURCES
