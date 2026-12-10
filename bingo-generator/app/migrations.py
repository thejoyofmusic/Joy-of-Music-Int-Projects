"""Ordered schema migrations for the bingo database.

Each migration is plain SQL, applied at most once and recorded in
``schema_migrations``. The runner is dependency-free and works on SQLite (the
app default) and other SQLAlchemy-compatible engines. It runs automatically on
app startup and from ``python -m app.setup_db``.

To add a schema change, append a new ``Migration`` with the next version number;
never edit an already-applied migration.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.engine import Engine


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    statements: tuple[str, ...]


SCHEMA_MIGRATIONS_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name VARCHAR NOT NULL,
    applied_at VARCHAR NOT NULL
)
"""

MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version=1,
        name="initial_schema",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS bingo_question_list (
                id INTEGER PRIMARY KEY,
                text VARCHAR NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS multiple_choice_question_list (
                id INTEGER PRIMARY KEY,
                question VARCHAR NOT NULL,
                options JSON NOT NULL,
                answer_key VARCHAR NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS bingo_sheet (
                id INTEGER PRIMARY KEY,
                student_name VARCHAR NOT NULL,
                parent_name VARCHAR NOT NULL,
                parent_email VARCHAR NOT NULL,
                parent_whatsapp VARCHAR NOT NULL,
                question_list JSON NOT NULL,
                multiple_choice_question_id INTEGER NOT NULL
                    REFERENCES multiple_choice_question_list (id)
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_bingo_sheet_mcq
                ON bingo_sheet (multiple_choice_question_id)
            """,
        ),
    ),
    Migration(
        version=2,
        name="users_and_sheet_ownership",
        statements=(
            # Google accounts. Email is the identity; role is admin or user.
            """
            CREATE TABLE IF NOT EXISTS app_user (
                id INTEGER PRIMARY KEY,
                email VARCHAR NOT NULL,
                role VARCHAR NOT NULL DEFAULT 'user',
                created_at VARCHAR NOT NULL
            )
            """,
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ix_app_user_email
                ON app_user (email)
            """,
            # Public sheet identifier, owner email and saved board progress.
            # Added as nullable and backfilled because ALTER TABLE cannot add
            # NOT NULL columns to a populated SQLite table.
            "ALTER TABLE bingo_sheet ADD COLUMN sheet_id VARCHAR",
            "ALTER TABLE bingo_sheet ADD COLUMN assigned_email VARCHAR",
            "ALTER TABLE bingo_sheet ADD COLUMN marked_cells JSON",
            """
            UPDATE bingo_sheet
               SET sheet_id = 'CB-' || substr('000000' || CAST(id AS TEXT), -6)
             WHERE sheet_id IS NULL OR sheet_id = ''
            """,
            "UPDATE bingo_sheet SET marked_cells = '[]' WHERE marked_cells IS NULL",
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ix_bingo_sheet_sheet_id
                ON bingo_sheet (sheet_id)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_bingo_sheet_assigned_email
                ON bingo_sheet (assigned_email)
            """,
        ),
    ),
    Migration(
        version=3,
        name="mcq_incorrect_attempts",
        statements=(
            "ALTER TABLE bingo_sheet ADD COLUMN mcq_incorrect_attempts INTEGER NOT NULL DEFAULT 0",
        ),
    ),
    Migration(
        version=4,
        name="mcq_total_attempts",
        statements=(
            "ALTER TABLE bingo_sheet ADD COLUMN mcq_attempts INTEGER NOT NULL DEFAULT 0",
            "UPDATE bingo_sheet SET mcq_attempts = mcq_incorrect_attempts",
        ),
    ),
    Migration(
        version=5,
        name="student_details",
        statements=(
            "ALTER TABLE app_user ADD COLUMN student_name VARCHAR NOT NULL DEFAULT ''",
            "ALTER TABLE app_user ADD COLUMN parent_name VARCHAR NOT NULL DEFAULT ''",
            "ALTER TABLE app_user ADD COLUMN parent_email VARCHAR NOT NULL DEFAULT ''",
            "ALTER TABLE app_user ADD COLUMN parent_whatsapp VARCHAR NOT NULL DEFAULT ''",
            *(
                f"""
                UPDATE app_user
                   SET {field} = COALESCE((
                       SELECT {field} FROM bingo_sheet
                        WHERE lower(assigned_email) = app_user.email
                        ORDER BY CASE WHEN parent_name <> '' OR parent_email <> ''
                                           OR parent_whatsapp <> '' THEN 0 ELSE 1 END,
                                 id DESC LIMIT 1
                   ), '')
                 WHERE role = 'user'
                """
                for field in ("student_name", "parent_name", "parent_email", "parent_whatsapp")
            ),
        ),
    ),
    Migration(
        version=6,
        name="student_sheet_activity",
        statements=("ALTER TABLE bingo_sheet ADD COLUMN last_activity_at TIMESTAMP",),
    ),
    Migration(
        version=7,
        name="registered_student_access",
        statements=(
            "ALTER TABLE app_user ADD COLUMN registered_student BOOLEAN NOT NULL DEFAULT FALSE",
            """
            UPDATE app_user SET registered_student = TRUE
            WHERE role = 'user' AND (
                student_name <> '' OR parent_name <> '' OR parent_email <> ''
                OR parent_whatsapp <> '' OR EXISTS (
                    SELECT 1 FROM bingo_sheet
                    WHERE lower(assigned_email) = app_user.email
                )
            )
            """,
        ),
    ),
    Migration(
        version=8,
        name="persist_c3_solution",
        statements=(
            "ALTER TABLE bingo_sheet ADD COLUMN mcq_solved BOOLEAN NOT NULL DEFAULT FALSE",
            r"""
            UPDATE bingo_sheet SET mcq_solved = TRUE
             WHERE lower(replace(CAST(marked_cells AS VARCHAR), ' ', '')) LIKE '%"c3"%'
                OR lower(replace(CAST(marked_cells AS VARCHAR), ' ', '')) LIKE '%\"c3\"%'
            """,
        ),
    ),
    Migration(
        version=9,
        name="distinct_mcq_wrong_choices",
        statements=(
            "ALTER TABLE bingo_sheet ADD COLUMN mcq_wrong_choices INTEGER NOT NULL DEFAULT 0",
        ),
    ),
    Migration(
        version=10,
        name="sheet_clue_edits",
        statements=("ALTER TABLE bingo_sheet ADD COLUMN clue_overrides JSON",),
    ),
    Migration(
        version=11,
        name="bingo_assignment_previews",
        statements=(
            """
            CREATE TABLE bingo_preview (
                token VARCHAR PRIMARY KEY,
                owner_email VARCHAR NOT NULL,
                items JSON NOT NULL,
                revision INTEGER NOT NULL DEFAULT 0,
                result_url VARCHAR
            )
            """,
        ),
    ),
    Migration(
        version=12,
        name="current_question_pool",
        statements=(
            "ALTER TABLE bingo_question_list ADD COLUMN active BOOLEAN NOT NULL DEFAULT TRUE",
        ),
    ),
    Migration(
        version=13,
        name="question_bank_management",
        statements=(
            "ALTER TABLE bingo_question_list ADD COLUMN difficulty VARCHAR NOT NULL DEFAULT 'unrated'",
            "ALTER TABLE bingo_question_list ADD COLUMN managed_in_app BOOLEAN NOT NULL DEFAULT FALSE",
            "ALTER TABLE multiple_choice_question_list ADD COLUMN difficulty VARCHAR NOT NULL DEFAULT 'unrated'",
            "ALTER TABLE multiple_choice_question_list ADD COLUMN active BOOLEAN NOT NULL DEFAULT TRUE",
        ),
    ),
    Migration(
        version=14,
        name="question_bank_deletion",
        statements=(
            "ALTER TABLE bingo_question_list ADD COLUMN deleted BOOLEAN NOT NULL DEFAULT FALSE",
            "ALTER TABLE multiple_choice_question_list ADD COLUMN deleted BOOLEAN NOT NULL DEFAULT FALSE",
        ),
    ),
    Migration(
        version=15,
        name="student_progress_evaluation",
        statements=(
            "ALTER TABLE bingo_sheet ADD COLUMN evaluation_statuses JSON NOT NULL DEFAULT '{}'",
            "ALTER TABLE bingo_sheet ADD COLUMN evaluation_note VARCHAR NOT NULL DEFAULT ''",
        ),
    ),
    Migration(
        version=16,
        name="whole_sheet_evaluation",
        statements=(
            "ALTER TABLE bingo_sheet ADD COLUMN evaluation_status VARCHAR NOT NULL DEFAULT 'open'",
        ),
    ),
    Migration(
        version=17,
        name="scheduled_sheet_access",
        statements=(
            "ALTER TABLE bingo_sheet ADD COLUMN opens_at TIMESTAMP",
            "ALTER TABLE bingo_sheet ADD COLUMN closes_at TIMESTAMP",
            "ALTER TABLE bingo_sheet ADD COLUMN schedule_timezone VARCHAR NOT NULL DEFAULT 'America/Los_Angeles'",
        ),
    ),
    Migration(
        version=18,
        name="progress_updated_at",
        statements=(
            "ALTER TABLE bingo_sheet ADD COLUMN progress_updated_at TIMESTAMP",
        ),
    ),
    Migration(
        version=19,
        name="sheet_assignment_tracking",
        statements=(
            "ALTER TABLE bingo_sheet ADD COLUMN assigned_at TIMESTAMP",
            "ALTER TABLE bingo_sheet ADD COLUMN teacher_name VARCHAR",
            "ALTER TABLE bingo_sheet ADD COLUMN archived_at TIMESTAMP",
        ),
    ),
)


def applied_versions(engine: Engine) -> set[int]:
    """Return the versions already recorded as applied."""
    with engine.begin() as connection:
        connection.execute(text(SCHEMA_MIGRATIONS_DDL))
        rows = connection.execute(text("SELECT version FROM schema_migrations")).scalars().all()
    return {int(version) for version in rows}


def run_migrations(engine: Engine) -> list[int]:
    """Apply every pending migration in order and return the versions applied."""
    applied = applied_versions(engine)
    newly_applied: list[int] = []
    for migration in sorted(MIGRATIONS, key=lambda item: item.version):
        if migration.version in applied:
            continue
        with engine.begin() as connection:
            for statement in migration.statements:
                connection.execute(text(statement))
            connection.execute(
                text(
                    "INSERT INTO schema_migrations (version, name, applied_at) "
                    "VALUES (:version, :name, :applied_at)"
                ),
                {
                    "version": migration.version,
                    "name": migration.name,
                    "applied_at": datetime.now(timezone.utc).isoformat(),
                },
            )
        newly_applied.append(migration.version)
    return newly_applied
