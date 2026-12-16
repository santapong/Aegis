"""Tests for Aegis MCP v2 tools (views, goals/debts, preferences, bulk setup, --check)."""
import asyncio
import json
from datetime import date

import pytest

pytest.importorskip("mcp")

from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import (  # noqa: F401 — register all tables on metadata
    ai_recommendation,
    ai_usage,
    budget,
    debt,
    money_view,
    notification,
    payment,
    plan,
    savings_goal,
    tag,
    transaction,
    trip,
    user,
    user_preferences,
    user_secret,
)
from app.models.budget import Budget
from app.models.debt import Debt
from app.models.money_view import MoneyView
from app.models.plan import Plan
from app.models.savings_goal import SavingsGoal
from app.models.user import User
from app.models.user_preferences import UserPreferences
from app.models.user_secret import SECRET_AI_PROVIDER_KEY, UserSecret
from app.services.secrets import encrypt


SAMPLE_VIEW_YAML = """\
schema_version: 1
global_filters:
  date_range: 30d
  transaction_type: all
widgets:
  - id: spend_kpi
    title: Total Expense
    type: kpi_card
    span: 6
    query:
      metric: total_expense
  - id: cat_bar
    title: By Category
    type: bar_chart
    span: 6
    query:
      group_by: category
"""


@pytest.fixture
def mcp_v2_env(monkeypatch):
    """In-process MCP v2 fixture backed by an isolated in-memory SQLite DB."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    import app.database as database_mod
    import app.mcp.session as mcp_session

    monkeypatch.setattr(database_mod, "SessionLocal", TestingSession)
    monkeypatch.setattr(mcp_session, "SessionLocal", TestingSession)
    monkeypatch.setattr(mcp_session, "_cached_user_id", None)

    with TestingSession() as db:
        primary = User(
            email="mcpv2@example.com",
            username="mcpv2",
            hashed_password="x",
            is_active=True,
        )
        other = User(
            email="other@example.com",
            username="other",
            hashed_password="x",
            is_active=True,
        )
        db.add_all([primary, other])
        db.commit()
        db.refresh(primary)
        db.refresh(other)
        primary_id = primary.id
        other_id = other.id

    monkeypatch.setenv("AEGIS_USER_EMAIL", "mcpv2@example.com")
    yield {
        "user_id": primary_id,
        "other_user_id": other_id,
        "Session": TestingSession,
    }
    Base.metadata.drop_all(engine)


def _run(coro):
    return asyncio.run(coro)


def test_v2_tool_count_and_handler_parity():
    from app.mcp.tools import all_handlers, all_tools

    tools = all_tools()
    handlers = all_handlers()
    tool_names = {t.name for t in tools}

    assert len(tools) >= 30
    assert len(tools) == len(tool_names)  # no duplicate tool names
    assert tool_names == set(handlers.keys())

    expected_v2 = {
        "list_views",
        "get_view_config",
        "upsert_view_config",
        "delete_view",
        "preview_view_data",
        "apply_view_preset",
        "list_savings_goals",
        "create_savings_goal",
        "contribute_savings_goal",
        "list_debts",
        "create_debt",
        "update_debt",
        "get_preferences",
        "update_preferences",
        "bulk_setup_workspace",
    }
    assert expected_v2.issubset(tool_names)


def test_views_crud_yaml_dict_preview_preset_delete(mcp_v2_env):
    from app.mcp.tools.transactions import create_transaction
    from app.mcp.tools.views import (
        apply_view_preset,
        delete_view,
        get_view_config,
        list_views,
        preview_view_data,
        upsert_view_config,
    )

    # list_views ensures default view exists and exposes presets summary
    listed = json.loads(_run(list_views({})))
    assert len(listed["views"]) >= 1
    assert len(listed["presets"]) >= 1
    preset_id = listed["presets"][0]["id"]

    # Upsert via YAML string
    created_yaml = json.loads(
        _run(
            upsert_view_config(
                {
                    "slug": "monthly-ops",
                    "title": "Monthly Ops",
                    "description": "YAML configured dashboard",
                    "config_yaml": SAMPLE_VIEW_YAML,
                }
            )
        )
    )
    assert created_yaml["slug"] == "monthly-ops"
    assert created_yaml["title"] == "Monthly Ops"
    assert "spend_kpi" in created_yaml["yaml"]

    # Upsert via dict config
    created_dict = json.loads(
        _run(
            upsert_view_config(
                {
                    "slug": "dict-view",
                    "title": "Dict View",
                    "config": {
                        "schema_version": 1,
                        "global_filters": {"date_range": "90d"},
                        "widgets": [
                            {
                                "id": "inc_kpi",
                                "title": "Income",
                                "type": "kpi_card",
                                "span": 6,
                                "query": {"metric": "total_income"},
                            }
                        ],
                    },
                }
            )
        )
    )
    assert created_dict["slug"] == "dict-view"
    assert "inc_kpi" in created_dict["yaml"]

    # get_view_config in YAML and JSON
    fetched_yaml = json.loads(
        _run(get_view_config({"slug": "monthly-ops", "format": "yaml"}))
    )
    assert fetched_yaml["format"] == "yaml"
    assert "spend_kpi" in fetched_yaml["yaml"]

    fetched_json = json.loads(
        _run(get_view_config({"slug": "monthly-ops", "format": "json"}))
    )
    assert fetched_json["format"] == "json"
    parsed_json_cfg = json.loads(fetched_json["config_text"])
    assert parsed_json_cfg["widgets"][0]["id"] == "spend_kpi"

    # Seed a transaction and preview via saved slug, inline YAML, and default view
    _run(
        create_transaction(
            {
                "amount": 250.0,
                "type": "expense",
                "category": "groceries",
                "date": date.today().isoformat(),
            }
        )
    )
    preview_saved = json.loads(_run(preview_view_data({"slug": "monthly-ops"})))
    assert "widgets" in preview_saved
    assert len(preview_saved["widgets"]) == 2
    spend_widget = next(w for w in preview_saved["widgets"] if w["id"] == "spend_kpi")
    assert spend_widget["data"]["value"] == 250.0

    preview_inline = json.loads(
        _run(preview_view_data({"config_yaml": SAMPLE_VIEW_YAML}))
    )
    assert "widgets" in preview_inline

    preview_dict = json.loads(
        _run(
            preview_view_data(
                {
                    "config": {
                        "schema_version": 1,
                        "global_filters": {"date_range": "30d"},
                        "widgets": [
                            {
                                "id": "inline_exp",
                                "title": "Inline Expense",
                                "type": "kpi_card",
                                "span": 6,
                                "query": {"metric": "total_expense"},
                            }
                        ],
                    }
                }
            )
        )
    )
    assert preview_dict["widgets"][0]["data"]["value"] == 250.0

    preview_default = json.loads(_run(preview_view_data({})))
    assert "widgets" in preview_default

    # apply_view_preset
    applied = json.loads(
        _run(
            apply_view_preset(
                {
                    "preset_id": preset_id,
                    "slug": "custom-preset-copy",
                    "set_default": True,
                }
            )
        )
    )
    assert applied["slug"] == "custom-preset-copy"
    assert applied["is_default"] is True
    assert "yaml" in applied

    # delete_view
    deleted = json.loads(_run(delete_view({"slug": "dict-view"})))
    assert deleted == {"deleted": True, "slug": "dict-view"}
    with pytest.raises(ValueError, match="not found"):
        _run(get_view_config({"slug": "dict-view"}))


def test_savings_goals_and_debts_tools_and_isolation(mcp_v2_env):
    from app.mcp.tools.goals_debts import (
        contribute_savings_goal,
        create_debt,
        create_savings_goal,
        list_debts,
        list_savings_goals,
        update_debt,
    )

    # Seed another user's goal & debt to test strict user_id isolation
    with mcp_v2_env["Session"]() as db:
        other_goal = SavingsGoal(
            user_id=mcp_v2_env["other_user_id"],
            name="Other User Goal",
            target_amount=1000,
            current_amount=100,
        )
        other_debt = Debt(
            user_id=mcp_v2_env["other_user_id"],
            name="Other User Debt",
            balance=500,
            original_balance=500,
        )
        db.add_all([other_goal, other_debt])
        db.commit()
        db.refresh(other_goal)
        db.refresh(other_debt)
        other_goal_id = other_goal.id
        other_debt_id = other_debt.id

    # Savings goals lifecycle
    goal = json.loads(
        _run(
            create_savings_goal(
                {
                    "name": "Emergency Fund",
                    "target_amount": 5000,
                    "current_amount": 1000,
                    "category": "reserve",
                }
            )
        )
    )
    assert goal["name"] == "Emergency Fund"
    assert goal["current_amount"] == 1000.0

    goals = json.loads(_run(list_savings_goals({})))
    assert len(goals) == 1
    assert goals[0]["id"] == goal["id"]

    updated_goal = json.loads(
        _run(contribute_savings_goal({"goal_id": goal["id"], "amount": 250.5}))
    )
    assert updated_goal["current_amount"] == pytest.approx(1250.5)

    with pytest.raises(ValidationError):
        _run(contribute_savings_goal({"goal_id": goal["id"], "amount": -10}))
    with pytest.raises(ValueError, match="not found"):
        _run(contribute_savings_goal({"goal_id": other_goal_id, "amount": 50}))

    # Debts lifecycle
    debt = json.loads(
        _run(
            create_debt(
                {
                    "name": "Car Loan",
                    "balance": 12000,
                    "original_balance": 15000,
                    "interest_rate": 4.5,
                    "minimum_payment": 350,
                    "debt_type": "car_loan",
                }
            )
        )
    )
    assert debt["name"] == "Car Loan"
    assert debt["debt_type"] == "car_loan"

    debts = json.loads(_run(list_debts({})))
    assert len(debts) == 1
    assert debts[0]["id"] == debt["id"]

    updated_debt = json.loads(
        _run(
            update_debt(
                {
                    "debt_id": debt["id"],
                    "balance": 11500,
                    "interest_rate": 4.0,
                }
            )
        )
    )
    assert updated_debt["balance"] == 11500.0
    assert updated_debt["interest_rate"] == 4.0

    with pytest.raises(ValueError, match="not found"):
        _run(update_debt({"debt_id": other_debt_id, "balance": 0}))


def test_preferences_tools_and_no_secret_exposure(mcp_v2_env):
    from app.mcp.tools.setup import get_preferences, update_preferences

    secret_plaintext = "sk-test-secret-never-expose-999999"
    with mcp_v2_env["Session"]() as db:
        db.add(
            UserSecret(
                user_id=mcp_v2_env["user_id"],
                key_name=SECRET_AI_PROVIDER_KEY,
                encrypted_value=encrypt(secret_plaintext),
            )
        )
        db.commit()

    raw_get = _run(get_preferences({}))
    assert secret_plaintext not in raw_get
    prefs = json.loads(raw_get)
    assert prefs["currency"] == "USD"
    assert prefs["default_date_range_days"] == 30
    assert prefs["items_per_page"] == 25
    assert prefs["ai_auto_suggestions"] is True
    assert "ai_provider" in prefs
    assert "ai_model" in prefs
    assert "encrypted_value" not in prefs

    raw_upd = _run(
        update_preferences(
            {
                "currency": "THB",
                "default_date_range_days": 60,
                "items_per_page": 50,
                "ai_auto_suggestions": False,
                "ai_provider": "openai",
                "ai_model": "gpt-4.1-mini",
            }
        )
    )
    assert secret_plaintext not in raw_upd
    upd = json.loads(raw_upd)
    assert upd["currency"] == "THB"
    assert upd["default_date_range_days"] == 60
    assert upd["items_per_page"] == 50
    assert upd["ai_auto_suggestions"] is False
    assert upd["ai_provider"] == "openai"
    assert upd["ai_model"] == "gpt-4.1-mini"

    cleared = json.loads(
        _run(update_preferences({"ai_provider": "", "ai_model": ""}))
    )
    assert cleared["ai_provider"] is None
    assert cleared["ai_model"] is None

    with pytest.raises(ValueError, match="ai_provider"):
        _run(update_preferences({"ai_provider": "unsupported-vendor"}))


def test_bulk_setup_workspace_dry_run_atomic_and_rollback(mcp_v2_env):
    from app.mcp.tools.setup import bulk_setup_workspace

    payload = {
        "preferences": {
            "currency": "THB",
            "ai_provider": "openai",
            "ai_model": "gpt-4.1-mini",
        },
        "budgets": [
            {
                "name": "Groceries",
                "amount": 8000,
                "category": "groceries",
                "period_start": "2026-12-01",
                "period_end": "2026-12-31",
            }
        ],
        "savings_goals": [
            {
                "name": "Japan Trip",
                "target_amount": 60000,
                "current_amount": 10000,
            }
        ],
        "debts": [
            {
                "name": "Credit Card",
                "balance": 5000,
                "original_balance": 10000,
                "interest_rate": 18.0,
                "minimum_payment": 500,
                "debt_type": "credit_card",
            }
        ],
        "plans": [
            {
                "title": "Year-end Bonus Allocation",
                "category": "savings",
                "amount": 25000,
                "currency": "THB",
                "start_date": "2026-12-15",
            }
        ],
        "views": [
            {
                "slug": "thb-overview",
                "title": "THB Overview",
                "is_default": True,
                "config_yaml": SAMPLE_VIEW_YAML,
            }
        ],
    }

    # 1. dry_run=True validates everything without writing any DB rows
    dry_res = json.loads(_run(bulk_setup_workspace({"dry_run": True, **payload})))
    assert dry_res["dry_run"] is True
    assert dry_res["validated"] is True
    assert dry_res["summary"]["counts"] == {
        "preferences": 1,
        "budgets": 1,
        "savings_goals": 1,
        "debts": 1,
        "plans": 1,
        "views": 1,
    }
    assert dry_res["summary"]["view_slugs"] == ["thb-overview"]

    with mcp_v2_env["Session"]() as db:
        assert db.query(UserPreferences).count() == 0
        assert db.query(Budget).count() == 0
        assert db.query(SavingsGoal).count() == 0
        assert db.query(Debt).count() == 0
        assert db.query(Plan).count() == 0
        assert db.query(MoneyView).count() == 0

    # 2. Validation error (invalid view YAML) leaves 0 rows written
    bad_yaml_payload = {
        **payload,
        "views": [
            {
                "slug": "broken-view",
                "title": "Broken",
                "config_yaml": "widgets:\n  - id: bad\n    title: Bad\n    type: nonexistent_widget\n",
            }
        ],
    }
    with pytest.raises(Exception):
        _run(bulk_setup_workspace({"dry_run": False, **bad_yaml_payload}))

    with mcp_v2_env["Session"]() as db:
        assert db.query(UserPreferences).count() == 0
        assert db.query(Budget).count() == 0
        assert db.query(SavingsGoal).count() == 0
        assert db.query(Debt).count() == 0
        assert db.query(Plan).count() == 0
        assert db.query(MoneyView).count() == 0

    # 3. Mid-transaction DB failure (bad parent_id on plan after earlier flushes) rolls back all writes
    mid_fail_payload = {
        **payload,
        "plans": [
            {
                "title": "Orphan Child Plan",
                "category": "savings",
                "amount": 1000,
                "currency": "THB",
                "start_date": "2026-12-15",
                "parent_id": "nonexistent-parent-id",
            }
        ],
    }
    with pytest.raises(ValueError, match="Trip"):
        _run(bulk_setup_workspace({
            **payload, "dry_run": True,
            "budgets": [{**payload["budgets"][0], "trip_id": "missing-trip"}],
        }))
    with pytest.raises(ValueError, match="Parent plan"):
        _run(bulk_setup_workspace({"dry_run": True, **mid_fail_payload}))
    with pytest.raises(ValueError, match="Parent plan"):
        _run(bulk_setup_workspace({"dry_run": False, **mid_fail_payload}))

    with mcp_v2_env["Session"]() as db:
        assert db.query(UserPreferences).count() == 0
        assert db.query(Budget).count() == 0
        assert db.query(SavingsGoal).count() == 0
        assert db.query(Debt).count() == 0
        assert db.query(Plan).count() == 0
        assert db.query(MoneyView).count() == 0

    # 4. dry_run=False commits all entities atomically
    real_res = json.loads(_run(bulk_setup_workspace({"dry_run": False, **payload})))
    assert real_res["dry_run"] is False
    assert real_res["validated"] is True
    assert real_res["preferences_updated"] is True
    assert real_res["preferences"]["currency"] == "THB"
    assert len(real_res["budgets"]) == 1
    assert len(real_res["savings_goals"]) == 1
    assert len(real_res["debts"]) == 1
    assert len(real_res["plans"]) == 1
    assert real_res["view_slugs"] == ["thb-overview"]

    with mcp_v2_env["Session"]() as db:
        uid = mcp_v2_env["user_id"]
        assert db.query(UserPreferences).filter_by(user_id=uid).count() == 1
        assert db.query(Budget).filter_by(user_id=uid).count() == 1
        assert db.query(SavingsGoal).filter_by(user_id=uid).count() == 1
        assert db.query(Debt).filter_by(user_id=uid).count() == 1
        assert db.query(Plan).filter_by(user_id=uid).count() == 1
        view = db.query(MoneyView).filter_by(user_id=uid, slug="thb-overview").one()
        assert view.is_default is True


def test_server_check_flag_reports_status_without_secrets(mcp_v2_env, monkeypatch, capsys):
    from app.mcp.server import _run_check, build_server, main

    secret_plaintext = "sk-check-secret-must-not-print-777"
    with mcp_v2_env["Session"]() as db:
        db.add(
            UserSecret(
                user_id=mcp_v2_env["user_id"],
                key_name=SECRET_AI_PROVIDER_KEY,
                encrypted_value=encrypt(secret_plaintext),
            )
        )
        db.commit()

    server = build_server()
    assert server.name == "aegis"

    rc = _run_check()
    captured = capsys.readouterr().out
    assert secret_plaintext not in captured
    report = json.loads(captured)
    assert rc == 0
    assert report["status"] == "ok"
    assert report["server_version"] == "2.0.0"
    assert report["db"]["ok"] is True
    assert report["user"]["ok"] is True
    assert report["tools"]["ok"] is True
    assert report["tools"]["count"] >= 30
    assert report["ai"]["key_configured"] is True
    assert report["ai"]["key_source"] == "user_secret"

    # Missing/invalid AEGIS_USER_EMAIL exits 1 via SystemExit
    import app.mcp.session as mcp_session

    monkeypatch.setattr(mcp_session, "_cached_user_id", None)
    monkeypatch.setenv("AEGIS_USER_EMAIL", "missing@example.com")
    with pytest.raises(SystemExit) as exc_info:
        main(["--check"])
    assert exc_info.value.code == 1
    err_report = json.loads(capsys.readouterr().out)
    assert err_report["status"] == "error"
    assert err_report["user"]["ok"] is False

    # DB connectivity failure exits 1 and reports db.ok == False
    def _broken_session():
        raise RuntimeError("db unreachable")

    monkeypatch.setattr(mcp_session, "SessionLocal", _broken_session)
    monkeypatch.setattr(mcp_session, "_cached_user_id", None)
    assert _run_check() == 1
    db_err_report = json.loads(capsys.readouterr().out)
    assert db_err_report["status"] == "error"
    assert db_err_report["db"]["ok"] is False
