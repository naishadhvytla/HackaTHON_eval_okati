"""Migration 0001, checked as offline SQL (no Postgres needed): tables, triggers, downgrade."""

import re
from io import StringIO
from pathlib import Path

import pytest
from alembic.config import Config

from alembic import command
from app.audit.chain import GENESIS_HASH
from app.audit.store import AUDIT_LOCK_KEY
from app.db.models import APPEND_ONLY, Base

BACKEND = Path(__file__).resolve().parents[3]


def _offline(monkeypatch: pytest.MonkeyPatch, direction: str) -> str:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    buffer = StringIO()
    config = Config(str(BACKEND / "alembic.ini"), output_buffer=buffer)
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    if direction == "up":
        command.upgrade(config, "head", sql=True)
    else:
        command.downgrade(config, "0001:base", sql=True)
    return buffer.getvalue()


def test_migration_creates_exactly_the_model_tables(monkeypatch: pytest.MonkeyPatch) -> None:
    sql = _offline(monkeypatch, "up")
    created = set(re.findall(r"CREATE TABLE (\w+)", sql)) - {"alembic_version"}
    assert created == set(Base.metadata.tables)


def test_append_only_tables_reject_update_delete_and_truncate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sql = _offline(monkeypatch, "up")
    assert "CREATE FUNCTION forbid_change()" in sql
    for table in APPEND_ONLY:
        refused = "DELETE" if table == "evaluation_packages" else "UPDATE OR DELETE"
        assert f"CREATE TRIGGER {table}_append_only BEFORE {refused} ON {table}" in sql
        assert f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table}" in sql


def test_the_only_history_that_can_change_is_the_text_of_a_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SEC-10 needs this one exception. test_retention.py proves how narrow it is."""
    sql = _offline(monkeypatch, "up")
    assert (
        "CREATE TRIGGER evaluation_packages_text BEFORE INSERT OR UPDATE ON evaluation_packages "
        "FOR EACH ROW EXECUTE FUNCTION guard_package()"
    ) in sql
    grants = re.findall(r"GRANT ([A-Z, ]+) ON (\w+) TO dual_lens_app", sql)
    granted = {table: rights for rights, table in grants}
    assert {granted[table] for table in APPEND_ONLY} == {"SELECT, INSERT"}
    assert re.findall(r"GRANT UPDATE \((.+)\) ON (\w+)", sql) == [
        ("package_json", "evaluation_packages")
    ]


def test_approved_rubrics_and_their_criteria_are_guarded(monkeypatch: pytest.MonkeyPatch) -> None:
    sql = _offline(monkeypatch, "up")
    assert "CREATE TRIGGER rubrics_immutable_once_approved" in sql
    assert "CREATE TRIGGER rubric_criteria_immutable_once_approved" in sql
    assert "OLD.state = 'APPROVED' AND NEW.state = 'SUPERSEDED'" in sql


def test_the_audit_trigger_shares_the_applications_lock_and_genesis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sql = _offline(monkeypatch, "up")
    assert f"pg_advisory_xact_lock({AUDIT_LOCK_KEY})" in sql
    assert f"'{GENESIS_HASH}'" in sql


def test_downgrade_removes_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    sql = _offline(monkeypatch, "down")
    dropped = set(re.findall(r"DROP TABLE (\w+)", sql))
    assert set(Base.metadata.tables) <= dropped
    created = re.findall(r"CREATE FUNCTION (\w+)\(", _offline(monkeypatch, "up"))
    assert "guard_submission" in created
    for function in created:
        assert f"DROP FUNCTION IF EXISTS {function}()" in sql
