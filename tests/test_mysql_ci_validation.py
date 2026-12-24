"""Local guards/static CI checks and SQLite harness smoke test; no live MySQL connection."""

from pathlib import Path

import pytest
import yaml
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

from scripts import validate_mysql_ci as validation

ROOT = Path(__file__).resolve().parents[1]
CI_ENV = {
    "CI": "true",
    "GITHUB_ACTIONS": "true",
    "RUNNER_ENVIRONMENT": "github-hosted",
    "T016_MYSQL_CI": "1",
    "T016_MYSQL_CI_URL": validation.CI_URL,
}


@pytest.mark.parametrize("key", list(CI_ENV))
def test_guard_missing_opt_in_never_opens_database(monkeypatch, key):
    for name in (*CI_ENV, "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    for name, value in CI_ENV.items():
        if name != key:
            monkeypatch.setenv(name, value)
    calls = []
    monkeypatch.setattr(validation, "create_engine", lambda url: calls.append(url))
    with pytest.raises(RuntimeError):
        validation.main()
    assert calls == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"RUNNER_ENVIRONMENT": "self-hosted"},
        {"DATABASE_URL": validation.CI_URL},
        {"T016_MYSQL_CI_URL": "mysql+pymysql://localhost/existing"},
        {"CI": "false"},
    ],
)
def test_guard_rejects_runtime_or_non_disposable_targets(overrides):
    with pytest.raises(RuntimeError):
        validation.guard(CI_ENV | overrides)


def test_guard_accepts_only_explicit_ci_service():
    assert validation.guard(CI_ENV) == validation.CI_URL


def test_ci_preserves_empty_database_path_and_adds_guarded_mysql_step():
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    job = workflow["jobs"]["test"]
    assert job["services"]["mysql"]["image"] == "mysql:8.4"
    steps = job["steps"]
    old = next(step for step in steps if step.get("name") == "Migrations and daily job on MySQL")
    assert old["run"].splitlines() == ["alembic upgrade head", "alembic check", "python -m app.jobs", "alembic downgrade base"]
    new = next(step for step in steps if step.get("run") == "python scripts/validate_mysql_ci.py")
    assert steps.index(new) > steps.index(old)
    assert new["env"] == {"T016_MYSQL_CI": "1", "T016_MYSQL_CI_URL": validation.CI_URL}
    assert "DATABASE_URL" not in job.get("env", {})
    assert "DATABASE_URL" not in workflow.get("env", {})


def test_fixture_and_data_checks_on_sqlite_only(tmp_path, monkeypatch, caplog):
    # Exercises portable fixture/assertion logic, not MySQL collation or driver behavior.
    url = f"sqlite:///{tmp_path / 'harness.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    # Avoid fileConfig from alembic.ini disabling other tests' application loggers.
    config = Config()
    config.set_main_option("script_location", str(ROOT / "migrations"))
    engine = create_engine(url)
    try:
        command.upgrade(config, "0002")
        validation.seed_legacy(engine)
        assert validation.snapshot(engine)[2] == "0002"
        command.upgrade(config, "0003")
        validation.verify_migrated(engine)
        command.upgrade(config, "head")
        command.check(config)
        command.downgrade(config, "0003")
        command.downgrade(config, "0002")
        command.upgrade(config, "head")
        command.check(config)
        validation.verify_matching(engine)
        validation.verify_sales_planning(engine)
        command.downgrade(config, "base")
    finally:
        engine.dispose()
    import logging

    with caplog.at_level("WARNING", logger="app.services.ops_llm"):
        logging.getLogger("app.services.ops_llm").warning("migration smoke test preserved application logging")
    assert "migration smoke test preserved application logging" in caplog.text
