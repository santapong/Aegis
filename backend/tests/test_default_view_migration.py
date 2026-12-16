"""Keep multiple saved views, including when a dialect lacks partial indexes."""
import importlib.util
from io import StringIO
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def revision():
    folder = Path(__file__).resolve().parents[1] / "alembic" / "versions"
    path = next(folder.glob("c20261214001_*.py"))
    spec = importlib.util.spec_from_file_location("view_revision", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql", "mysql", "mariadb"])
def test_only_partial_indexes_limit_default_views(dialect):
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name=dialect, opts={"as_sql": True, "output_buffer": output}
    )
    migration = revision()
    with Operations.context(context):
        migration.upgrade()
        migration.downgrade()
    lines = [line for line in output.getvalue().splitlines() if "uq_money_views_user_default" in line]
    if dialect in {"sqlite", "postgresql"}:
        assert len(lines) == 2
        assert "CREATE UNIQUE INDEX" in lines[0] and " WHERE is_default" in lines[0]
        assert "DROP INDEX" in lines[1]
    else:
        assert lines == []


@pytest.mark.parametrize("duplicate", [True, False])
def test_existing_views_survive_upgrade_or_rejected_duplicates(duplicate):
    migration = revision()
    with sa.create_engine("sqlite://").begin() as conn:
        conn.exec_driver_sql("CREATE TABLE users (id TEXT PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE money_views (id TEXT, user_id TEXT, is_default INTEGER)")
        rows = [("first", "owner", 1), ("extra", "owner", int(duplicate)), ("third", "owner", 0)]
        conn.exec_driver_sql("INSERT INTO money_views VALUES (?, ?, ?)", rows)
        with Operations.context(MigrationContext.configure(conn)):
            if duplicate:
                with pytest.raises(sa.exc.IntegrityError):
                    migration.upgrade()
            else:
                migration.upgrade()
                with pytest.raises(sa.exc.IntegrityError):
                    conn.exec_driver_sql("INSERT INTO money_views VALUES ('bad', 'owner', 1)")
                migration.downgrade()
        assert not sa.inspect(conn).has_table("agent_conversations")
        assert not sa.inspect(conn).has_table("agent_messages")
        assert not sa.inspect(conn).get_indexes("money_views")
        assert conn.exec_driver_sql("SELECT * FROM money_views ORDER BY rowid").all() == rows
