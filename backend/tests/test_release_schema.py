"""Real PostgreSQL rehearsal for the explicit cloud release schema gate."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[1]
PREVIOUS_RELEASE = "a1022lf00001"
OLD = "d5e9a37b2c81"
VIEW_REVISION = "c20261209001"
NEW_OBJECTS = (
    "journal_entries", "money_views", "agent_conversations", "agent_messages",
    "uq_money_views_user_default",
)


def load_gate():
    spec = importlib.util.spec_from_file_location(
        "release_schema_under_test", BACKEND / "scripts/release_schema.py"
    )
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    return gate


@pytest.fixture(scope="module")
def migration_head():
    # Independent of the release script. Keep the operator pin under test.
    heads = ScriptDirectory(str(BACKEND / "alembic")).get_heads()
    assert len(heads) == 1, "Resolve migration branches before release"
    return heads[0]


def test_release_pin_matches_migrations(migration_head):
    assert load_gate().HEAD == migration_head


@pytest.mark.parametrize("heads", [[], ["unreviewed-head"], ["first", "second"]])
def test_unreviewed_migration_blocks_before_connect(monkeypatch, heads):
    gate = load_gate()
    monkeypatch.setenv("VERCEL_ENV", "production")
    monkeypatch.setenv("AEGIS_RELEASE_SCHEMA_TARGET", gate.HEAD)
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/aegis_release_test")
    monkeypatch.delenv("DATABASE_URL_UNPOOLED", raising=False)
    monkeypatch.setattr(gate.ScriptDirectory, "get_heads", lambda self: heads)
    monkeypatch.setattr(gate, "create_engine", lambda *a, **kw: pytest.fail("unexpected database access"))
    with pytest.raises(RuntimeError, match="migration head differ"):
        gate.main()


def prepare_revision(env, revision):
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", revision],
        cwd=BACKEND, env=env, check=True, capture_output=True, timeout=60,
    )


@pytest.fixture
def release_database():
    url = os.environ.get("AEGIS_RELEASE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Dedicated real PostgreSQL release database required")
    parsed = make_url(url)
    assert parsed.host in {"127.0.0.1", "localhost"} and parsed.database == "aegis_release_test"
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP SCHEMA public CASCADE")
        connection.exec_driver_sql("CREATE SCHEMA public")
    env = {**os.environ, "DATABASE_URL": url, "DEBUG": "true",
           "JWT_SECRET_KEY": "fictional-release-rehearsal-key-0000000000000000000"}
    env.pop("DATABASE_URL_UNPOOLED", None)
    prepare_revision(env, OLD)
    with engine.begin() as connection:
        connection.exec_driver_sql("INSERT INTO users(id,email,username,hashed_password,is_active,created_at,updated_at) VALUES ('release-owner','release@example.invalid','release-owner','fictional-only',true,now(),now())")
        connection.exec_driver_sql(
            "INSERT INTO user_preferences(id,user_id,currency,created_at,updated_at) "
            "VALUES ('release-prefs','release-owner','THB',now(),now())"
        )
        connection.exec_driver_sql("INSERT INTO transactions(id,user_id,amount,type,category,date,description,created_at,is_recurring) VALUES ('release-record','release-owner',123.45,'expense','Food','2026-10-20','Fictional preserved record',now(),false)")
    try:
        yield engine, env
    finally:
        engine.dispose()


def run_gate(env, *, target="", environment="production"):
    values = {**env, "VERCEL_ENV": environment, "AEGIS_RELEASE_SCHEMA_TARGET": target}
    process = subprocess.run(
        [sys.executable, "scripts/release_schema.py"],
        cwd=BACKEND, env=values, capture_output=True, text=True, timeout=135, check=False,
    )
    lines = [line for line in process.stdout.splitlines() if line.startswith("AEGIS_RELEASE_SCHEMA ")]
    assert lines, process.stderr[-1000:]
    return process.returncode, json.loads(lines[-1].split(" ", 1)[1])


@pytest.mark.parametrize("start", [OLD, PREVIOUS_RELEASE])
def test_release_schema_gate_preserves_rows_and_is_idempotent(release_database, migration_head, start):
    engine, env = release_database
    if start != OLD:
        prepare_revision(env, start)
    code, result = run_gate(env)
    assert code == 2 and result["status"] == "blocked"
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == start
    code, result = run_gate(env, target=migration_head)
    assert code == 0 and result["migrated"] and result["legacy_data_preserved"]
    with engine.connect() as connection:
        row = connection.exec_driver_sql("SELECT amount,description,workspace_id,migrated_journal_id FROM transactions WHERE id='release-record'").one()
        assert str(row[0]) == "123.45" and row[1] == "Fictional preserved record"
        assert row[2:] == (None, None)
        prefs = connection.exec_driver_sql(
            "SELECT currency,ai_provider,ai_base_url FROM user_preferences WHERE id='release-prefs'"
        ).one()
        assert tuple(prefs) == ("THB", None, None)
        for name in NEW_OBJECTS:
            assert connection.execute(text("SELECT to_regclass(:name)"), {"name": name}).scalar_one() == name
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == migration_head
    assert run_gate(env, target=migration_head)[1] == {"status": "ready", "revision": migration_head, "migrated": False}
    assert run_gate(env)[0] == 0


def test_release_schema_refuses_preview_and_wrong_head(release_database, migration_head):
    engine, env = release_database
    assert run_gate(env, target=migration_head, environment="preview")[0] == 2
    assert run_gate(env, target="unreviewed-head")[0] == 2
    assert run_gate(env, target=PREVIOUS_RELEASE)[0] == 2
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == OLD


def test_release_schema_refuses_another_owner_of_migration_lock(release_database, migration_head):
    engine, env = release_database
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": 285910351501})
        assert run_gate(env, target=migration_head)[0] == 2
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == OLD
    assert run_gate(env, target=migration_head)[0] == 0


@pytest.mark.parametrize("mutation", [
    "UPDATE transactions SET amount=999 WHERE id='release-record'",
    "UPDATE user_preferences SET currency='USD' WHERE id='release-prefs'",
], ids=["transaction", "preference"])
def test_release_schema_rolls_back_failed_preservation_check(
    release_database, migration_head, monkeypatch, mutation
):
    engine, env = release_database
    monkeypatch.chdir(BACKEND)
    for name in ["DATABASE_URL", "DEBUG", "JWT_SECRET_KEY"]:
        monkeypatch.setenv(name, env[name])
    monkeypatch.delenv("DATABASE_URL_UNPOOLED", raising=False)
    monkeypatch.setenv("VERCEL_ENV", "production")
    monkeypatch.setenv("AEGIS_RELEASE_SCHEMA_TARGET", migration_head)
    gate = load_gate()
    upgrade = gate.command.upgrade

    def changed_record(config, target):
        upgrade(config, target)
        config.attributes["connection"].exec_driver_sql(mutation)

    monkeypatch.setattr(gate.command, "upgrade", changed_record)
    with pytest.raises(RuntimeError, match="preservation"):
        gate.main()
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == OLD
        assert str(connection.exec_driver_sql("SELECT amount FROM transactions WHERE id='release-record'").scalar_one()) == "123.45"
        assert connection.exec_driver_sql(
            "SELECT currency FROM user_preferences WHERE id='release-prefs'"
        ).scalar_one() == "THB"
        for name in NEW_OBJECTS:
            assert connection.execute(text("SELECT to_regclass(:name)"), {"name": name}).scalar_one() is None


@pytest.mark.parametrize("duplicate", [False, True], ids=["valid-views", "duplicate-default"])
def test_release_schema_preserves_saved_views(release_database, migration_head, duplicate):
    engine, env = release_database
    prepare_revision(env, VIEW_REVISION)
    select_views = text(
        "SELECT id, user_id, slug, title, is_default, config_json, created_at, updated_at "
        "FROM money_views ORDER BY id"
    )
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO money_views(id,user_id,slug,title,is_default,config_json,created_at,updated_at) "
            "VALUES (:id,'release-owner',:id,:title,:active,'{}',now(),now())"
        ), [
            {"id": "home", "title": "Overview", "active": True},
            {"id": "travel", "title": "Travel", "active": duplicate},
        ])
        before = connection.execute(select_views).all()
    code, result = run_gate(env, target=migration_head)
    if duplicate:
        assert code == 2 and result["status"] == "blocked" and result["details_redacted"]
    else:
        assert code == 0 and result["migrated"] and result["legacy_data_preserved"]
    with engine.connect() as connection:
        assert connection.execute(select_views).all() == before
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == (
            VIEW_REVISION if duplicate else migration_head
        )
        for name in ("uq_money_views_user_default", "agent_messages", "agent_conversations"):
            exists = connection.execute(text("SELECT to_regclass(:name) IS NOT NULL"), {"name": name})
            assert exists.scalar_one() == (not duplicate)
