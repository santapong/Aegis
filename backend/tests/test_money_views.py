"""Tests for YAML/JSON config-driven Money Views engine, API, presets, and capabilities."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
import yaml
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models.money_view  # noqa: F401 — ensure table exists in Base.metadata pre-Stage-2
from app.database import Base
from app.main import app
from app.models.budget import Budget
from app.models.debt import Debt, DebtType
from app.models.investment import Investment
from app.models.money_view import MoneyView
from app.models.plan import Plan, PlanCategory, PlanStatus, Recurrence
from app.models.savings_goal import SavingsGoal
from app.models.tag import Tag
from app.models.transaction import Transaction, TransactionType
from app.models.trip import Trip, TripStatus
from app.models.user import User
from app.models.user_preferences import UserPreferences
from app.models.user_secret import (
    SECRET_AI_PROVIDER_KEY,
    SECRET_OPENAI_API_KEY,
    UserSecret,
)
from app.routers.capabilities import router as capabilities_router
from app.routers.views import router as views_router
from app.schemas.money_view import MoneyViewConfig
from app.services.secrets import encrypt
from app.services.view_engine import (
    delete_view_by_slug,
    dump_view_config_text,
    ensure_default_view,
    parse_view_config_text,
    render_view_config,
    serialize_view_response,
    upsert_view,
    validate_view_input,
)
from app.services.view_presets import (
    VIEW_PRESETS,
    default_overview_config,
    get_preset,
    list_presets,
)

from .conftest import _register


def _ensure_routers_mounted() -> None:
    """Mount views & capabilities routers in Stage 1 before main.py wires them."""
    paths = {getattr(route, "path", None) for route in app.routes}
    if "/api/views" not in paths:
        app.include_router(views_router)
    if "/api/capabilities" not in paths:
        app.include_router(capabilities_router)


_ensure_routers_mounted()


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(engine)


# --- Service-level tests -----------------------------------------------------


def test_presets_catalog_and_helpers():
    assert set(VIEW_PRESETS.keys()) == {
        "overview",
        "buckets_50_30_20",
        "debt_savings_runway",
        "plans_trips_timeline",
    }
    presets = list_presets()
    assert len(presets) == 4
    for p in presets:
        cfg = MoneyViewConfig.model_validate(p["config"])
        assert cfg.schema_version == 1
        assert len(cfg.widgets) >= 4
        assert p["yaml"]

    overview = default_overview_config()
    assert isinstance(overview, MoneyViewConfig)
    assert len(overview.widgets) == 8
    assert get_preset("nonexistent") is None

    # Returning copies prevents accidental mutation of VIEW_PRESETS
    copy_p = get_preset("overview")
    assert copy_p is not None
    copy_p["title"] = "Mutated"
    assert get_preset("overview")["title"] == "Personal Overview"


def test_parse_dump_and_validate_helpers():
    cfg = default_overview_config()
    yaml_text = dump_view_config_text(cfg, "yaml")
    json_text = dump_view_config_text(cfg, "json")

    assert parse_view_config_text(yaml_text, "yaml") == cfg
    assert parse_view_config_text(yaml_text, "auto") == cfg
    assert parse_view_config_text(json_text, "json") == cfg
    assert parse_view_config_text(json_text, "auto") == cfg

    # Non-dict payloads must fail cleanly
    for bad in ("", "   ", "- just\n- a\n- list", '"just a string"', "42"):
        with pytest.raises(ValueError):
            parse_view_config_text(bad, "auto")

    ok, parsed, errors = validate_view_input(raw=yaml_text, fmt="yaml")
    assert ok is True
    assert parsed == cfg
    assert errors == []

    # Invalid span and duplicate widget IDs
    bad_yaml = """
schema_version: 1
widgets:
  - id: w1
    title: Card 1
    type: kpi_card
    span: 5
  - id: w1
    title: Card 2
    type: kpi_card
    span: 6
"""
    ok, parsed, errors = validate_view_input(raw=bad_yaml, fmt="yaml")
    assert ok is False
    assert parsed is None
    assert len(errors) >= 1

    # Invalid YAML syntax
    ok, parsed, errors = validate_view_input(raw="widgets:\n  - [unclosed", fmt="yaml")
    assert ok is False
    assert errors[0]["loc"] == "raw"


def test_service_lifecycle_and_render_all_9_widgets(db_session):
    user = User(id="u-1", email="svc@example.com", username="svcuser")
    db_session.add(user)
    db_session.add(UserPreferences(user_id=user.id, currency="THB"))
    db_session.commit()

    # ensure_default_view seeds overview when user has none
    default_view = ensure_default_view(db_session, user.id)
    assert default_view.slug == "overview"
    assert default_view.is_default is True
    serialized = serialize_view_response(default_view)
    assert serialized.slug == "overview"
    assert "kpi_total_income" in serialized.yaml

    # Upsert another view and switch default
    buckets = get_preset("buckets_50_30_20")
    assert buckets is not None
    v2 = upsert_view(
        db_session,
        user_id=user.id,
        slug="my-buckets",
        title="My Buckets",
        config=buckets["config"],
        is_default=True,
    )
    db_session.refresh(default_view)
    assert v2.is_default is True
    assert default_view.is_default is False

    # Deleting default promotes oldest remaining view
    assert delete_view_by_slug(db_session, user.id, "my-buckets") is True
    db_session.refresh(default_view)
    assert default_view.is_default is True

    # Cannot delete the sole remaining view
    with pytest.raises(ValueError, match="only remaining"):
        delete_view_by_slug(db_session, user.id, "overview")

    # Seed comprehensive financial data for rendering all 9 widget types
    today = date.today()
    prev_day = today - timedelta(days=35)

    tag_essential = Tag(user_id=user.id, name="essential")
    tag_fun = Tag(user_id=user.id, name="fun")
    db_session.add_all([tag_essential, tag_fun])

    trip = Trip(
        user_id=user.id,
        title="Chiang Mai Retreat",
        destination="Chiang Mai",
        start_date=today - timedelta(days=5),
        end_date=today + timedelta(days=5),
        total_budget=10000,
        status=TripStatus.active,
    )
    db_session.add(trip)
    db_session.flush()

    txns = [
        Transaction(
            user_id=user.id,
            amount=50000,
            type=TransactionType.income,
            category="salary",
            date=today - timedelta(days=2),
            description="Monthly Salary",
        ),
        Transaction(
            user_id=user.id,
            amount=40000,
            type=TransactionType.income,
            category="salary",
            date=prev_day,
            description="Previous Salary",
        ),
        Transaction(
            user_id=user.id,
            amount=12000,
            type=TransactionType.expense,
            category="housing",
            date=today - timedelta(days=3),
            description="Rent",
            tags=[tag_essential],
        ),
        Transaction(
            user_id=user.id,
            amount=3000,
            type=TransactionType.expense,
            category="food",
            date=today - timedelta(days=1),
            description="Groceries",
            tags=[tag_essential],
        ),
        Transaction(
            user_id=user.id,
            amount=2000,
            type=TransactionType.expense,
            category="dining",
            date=today - timedelta(days=1),
            description="Street Food",
            trip_id=trip.id,
            tags=[tag_fun],
        ),
        Transaction(
            user_id=user.id,
            amount=5000,
            type=TransactionType.expense,
            category="savings",
            date=today,
            description="Emergency Transfer",
        ),
        Transaction(
            user_id=user.id,
            amount=1000,
            type=TransactionType.expense,
            category="misc",
            date=today,
            description="Uncategorized Misc",
        ),
        Transaction(
            user_id=user.id,
            amount=8000,
            type=TransactionType.expense,
            category="food",
            date=prev_day,
            description="Previous Period Food",
        ),
        # Workspace-scoped transaction MUST be excluded from legacy view queries
        Transaction(
            user_id=user.id,
            workspace_id="ws-123",
            amount=999999,
            type=TransactionType.expense,
            category="housing",
            date=today,
            description="Workspace Isolated",
        ),
    ]
    db_session.add_all(txns)

    db_session.add(
        Budget(
            user_id=user.id,
            name="Food Budget",
            amount=10000,
            category="food",
            period_start=today - timedelta(days=15),
            period_end=today + timedelta(days=15),
        )
    )
    db_session.add(
        SavingsGoal(
            user_id=user.id,
            name="Emergency Fund",
            target_amount=100000,
            current_amount=40000,
            deadline=today + timedelta(days=120),
        )
    )
    db_session.add(
        Debt(
            user_id=user.id,
            name="Car Loan",
            balance=25000,
            original_balance=50000,
            interest_rate=4.5,
            minimum_payment=2000,
            debt_type=DebtType.car_loan,
        )
    )
    db_session.add(
        Plan(
            user_id=user.id,
            title="Annual Insurance",
            category=PlanCategory.expense,
            amount=6000,
            start_date=today + timedelta(days=1),
            end_date=today + timedelta(days=10),
            recurrence=Recurrence.monthly,
            status=PlanStatus.planned,
            progress=25,
        )
    )
    db_session.add(
        Investment(
            user_id=user.id,
            name="Global ETF",
            tradingview_symbol="NASDAQ:VT",
            units=10,
            cost_basis=900,
            current_price=120,
            currency="USD",
        )
    )
    db_session.commit()

    full_cfg = MoneyViewConfig.model_validate(
        {
            "schema_version": 1,
            "global_filters": {"date_range": "30d"},
            "category_groups": {
                "Needs": ["housing", "utilities", "food", "transport", "healthcare"],
                "Wants": ["entertainment", "dining", "shopping"],
                "Future": ["savings", "investment"],
            },
            "widgets": [
                {
                    "id": "kpi_income",
                    "title": "Income",
                    "type": "kpi_card",
                    "span": 4,
                    "query": {"metric": "total_income", "compare_previous": True},
                },
                {
                    "id": "kpi_burn",
                    "title": "Burn Rate",
                    "type": "kpi_card",
                    "span": 4,
                    "query": {"metric": "burn_rate", "compare_previous": True},
                },
                {
                    "id": "kpi_debt",
                    "title": "Debt Total",
                    "type": "kpi_card",
                    "span": 4,
                    "query": {"metric": "debt_total"},
                },
                {
                    "id": "bar_groups",
                    "title": "50/30/20 Bars",
                    "type": "bar_chart",
                    "span": 6,
                    "query": {
                        "group_by": "category_group",
                        "transaction_type": "expense",
                    },
                },
                {
                    "id": "bar_budget_actual",
                    "title": "Budget vs Actual",
                    "type": "bar_chart",
                    "span": 6,
                    "query": {"group_by": "budget_vs_actual"},
                },
                {
                    "id": "bar_trip",
                    "title": "By Trip",
                    "type": "bar_chart",
                    "span": 6,
                    "query": {"group_by": "trip", "transaction_type": "expense"},
                },
                {
                    "id": "bar_tag",
                    "title": "By Tag",
                    "type": "bar_chart",
                    "span": 6,
                    "query": {"group_by": "tag", "transaction_type": "expense"},
                },
                {
                    "id": "line_cum",
                    "title": "Cumulative Balance",
                    "type": "line_area_chart",
                    "span": 6,
                    "query": {"series": "cumulative_balance", "granularity": "month"},
                },
                {
                    "id": "line_forecast",
                    "title": "Forecast",
                    "type": "line_area_chart",
                    "span": 6,
                    "query": {"series": "forecast_projection", "forecast_months": 4},
                },
                {
                    "id": "donut_groups",
                    "title": "Bucket Donut",
                    "type": "donut_chart",
                    "span": 6,
                    "query": {
                        "group_by": "category_group",
                        "transaction_type": "expense",
                    },
                },
                {
                    "id": "donut_inv",
                    "title": "Investments",
                    "type": "donut_chart",
                    "span": 6,
                    "query": {"group_by": "investment"},
                },
                {
                    "id": "budgets",
                    "title": "Budgets",
                    "type": "budget_progress",
                    "span": 6,
                },
                {
                    "id": "goals",
                    "title": "Goals & Debts",
                    "type": "goal_tracker",
                    "span": 6,
                },
                {
                    "id": "timeline",
                    "title": "Timeline",
                    "type": "gantt_timeline",
                    "span": 12,
                },
                {
                    "id": "txns",
                    "title": "Transactions",
                    "type": "transactions_table",
                    "span": 6,
                    "query": {"sort_by": "amount_desc", "limit": 2},
                },
                {
                    "id": "summary",
                    "title": "Summary",
                    "type": "ai_summary",
                    "span": 6,
                    "query": {"prompt_focus": "savings rate"},
                },
            ],
        }
    )

    rendered = render_view_config(db_session, user.id, full_cfg)
    assert rendered["currency"] == "THB"
    by_id = {w["id"]: w for w in rendered["widgets"]}

    # KPI compare_previous
    inc = by_id["kpi_income"]["data"]
    assert inc["value"] == 50000.0
    assert inc["previous_value"] == 40000.0
    assert inc["delta"] == 10000.0
    assert inc["delta_percent"] == 25.0
    assert inc["formatted"].startswith("฿")

    assert by_id["kpi_debt"]["data"]["value"] == 25000.0
    assert by_id["kpi_burn"]["data"]["value"] > 0

    # 50/30/20 category_groups (workspace 999999 must be excluded!)
    grp_map = {item["label"]: item["value"] for item in by_id["bar_groups"]["data"]["items"]}
    assert grp_map["Needs"] == 15000.0  # 12000 housing + 3000 food
    assert grp_map["Wants"] == 2000.0   # 2000 dining
    assert grp_map["Future"] == 5000.0  # 5000 savings
    assert grp_map["Other"] == 1000.0   # 1000 misc

    donut_map = {item["label"]: item for item in by_id["donut_groups"]["data"]["items"]}
    assert by_id["donut_groups"]["data"]["total"] == 23000.0
    assert donut_map["Needs"]["value"] == 15000.0
    assert donut_map["Needs"]["share_percent"] == 65.2
    share_sum = sum(i["share_percent"] for i in by_id["donut_groups"]["data"]["items"])
    assert 99.5 <= share_sum <= 100.5

    # Budget vs actual & budget_progress
    bva = by_id["bar_budget_actual"]["data"]["items"][0]
    assert bva["budget"] == 10000.0
    assert bva["actual"] == 3000.0
    assert by_id["budgets"]["data"]["items"][0]["remaining"] == 7000.0
    assert by_id["budgets"]["data"]["items"][0]["percent"] == 30.0

    # Trip & tag groupings
    assert by_id["bar_trip"]["data"]["items"] == [
        {"label": "Chiang Mai Retreat", "value": 2000.0}
    ]
    tag_map = {i["label"]: i["value"] for i in by_id["bar_tag"]["data"]["items"]}
    assert tag_map["essential"] == 15000.0
    assert tag_map["fun"] == 2000.0

    # Line charts (cumulative & forecast)
    cum_points = by_id["line_cum"]["data"]["points"]
    assert len(cum_points) >= 1
    assert "cumulative" in cum_points[-1]
    assert by_id["line_cum"]["basis"] == "actual"

    fc_points = by_id["line_forecast"]["data"]["points"]
    assert len(fc_points) == 4
    assert by_id["line_forecast"]["basis"] == "forecast"

    # Investments donut
    assert by_id["donut_inv"]["data"]["items"] == [
        {"label": "Global ETF", "value": 1200.0, "share_percent": 100.0}
    ]

    # Goal tracker
    gt = by_id["goals"]["data"]
    assert gt["goals"][0]["name"] == "Emergency Fund"
    assert gt["goals"][0]["percent"] == 40.0
    assert gt["debts"][0]["name"] == "Car Loan"
    assert gt["debts"][0]["paid_percent"] == 50.0

    # Gantt timeline includes both plan and trip
    kinds = {item["kind"] for item in by_id["timeline"]["data"]["items"]}
    assert kinds == {"plan", "trip"}
    assert by_id["timeline"]["basis"] == "planned"

    # Transactions table respects limit & total_count (7 non-workspace txns in 30d: 50k, 12k, 3k, 2k, 5k, 1k = 6!)
    tx_data = by_id["txns"]["data"]
    assert len(tx_data["rows"]) == 2
    assert tx_data["total_count"] == 6
    assert tx_data["rows"][0]["amount"] == 50000.0

    # AI summary deterministic compute
    ai_data = by_id["summary"]["data"]
    assert ai_data["source"] == "deterministic_summary"
    assert ai_data["stats"]["total_income"] == 50000.0
    assert ai_data["stats"]["total_expense"] == 23000.0
    assert any("savings rate" in b for b in ai_data["bullets"])


# --- HTTP Router tests -------------------------------------------------------


def test_views_auto_seed_and_crud_and_export_import_roundtrip(client):
    headers, _ = _register(client, email="v1@example.com", username="viewuser1")

    # First GET auto-seeds default 'overview'
    r = client.get("/api/views", headers=headers)
    assert r.status_code == 200, r.text
    views = r.json()
    assert len(views) == 1
    assert views[0]["slug"] == "overview"
    assert views[0]["is_default"] is True

    # Cannot delete sole remaining view
    r = client.delete("/api/views/overview", headers=headers)
    assert r.status_code == 400

    # Export YAML and JSON
    r_yaml = client.get("/api/views/overview/export?format=yaml", headers=headers)
    assert r_yaml.status_code == 200
    parsed_yaml = yaml.safe_load(r_yaml.text)
    assert parsed_yaml["schema_version"] == 1

    r_json = client.get("/api/views/overview/export?format=json", headers=headers)
    assert r_json.status_code == 200
    assert r_json.json()["schema_version"] == 1

    # Import modified YAML as new slug
    parsed_yaml["global_filters"]["currency"] = "EUR"
    modified_yaml = yaml.safe_dump(parsed_yaml, sort_keys=False)

    r_imp = client.post(
        "/api/views/import",
        json={
            "slug": "euro-overview",
            "title": "Euro Overview",
            "description": "Imported view",
            "is_default": True,
            "raw": modified_yaml,
            "format": "yaml",
        },
        headers=headers,
    )
    assert r_imp.status_code == 201, r_imp.text
    imp_body = r_imp.json()
    assert imp_body["slug"] == "euro-overview"
    assert imp_body["is_default"] is True
    assert imp_body["config"]["global_filters"]["currency"] == "EUR"

    # Original overview should no longer be default
    r_ov = client.get("/api/views/overview", headers=headers)
    assert r_ov.status_code == 200
    assert r_ov.json()["is_default"] is False

    # Render imported view
    r_ren = client.get("/api/views/euro-overview/render", headers=headers)
    assert r_ren.status_code == 200, r_ren.text
    rendered = r_ren.json()
    assert rendered["currency"] == "EUR"
    assert len(rendered["widgets"]) == 8

    # Update via PUT
    r_put = client.put(
        "/api/views/euro-overview",
        json={"title": "Euro Overview v2"},
        headers=headers,
    )
    assert r_put.status_code == 200
    assert r_put.json()["title"] == "Euro Overview v2"
    assert r_put.json()["is_default"] is True

    # Delete default -> overview promoted back to default
    r_del = client.delete("/api/views/euro-overview", headers=headers)
    assert r_del.status_code == 200
    assert client.get("/api/views/overview", headers=headers).json()["is_default"] is True


def test_views_validate_and_import_errors(client):
    headers, _ = _register(client, email="v2@example.com", username="viewuser2")

    valid_yaml = dump_view_config_text(default_overview_config(), "yaml")
    r_ok = client.post(
        "/api/views/validate",
        json={"raw": valid_yaml, "format": "yaml"},
        headers=headers,
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["valid"] is True
    assert r_ok.json()["config"]["schema_version"] == 1

    # Invalid YAML syntax
    r_bad_yaml = client.post(
        "/api/views/validate",
        json={"raw": "widgets:\n  - [oops", "format": "yaml"},
        headers=headers,
    )
    assert r_bad_yaml.status_code == 200
    assert r_bad_yaml.json()["valid"] is False
    assert len(r_bad_yaml.json()["errors"]) >= 1

    # Invalid schema (end before start in CustomDateRange)
    r_bad_schema = client.post(
        "/api/views/validate",
        json={
            "config": {
                "schema_version": 1,
                "global_filters": {
                    "date_range": {"start": "2026-12-10", "end": "2026-12-01"}
                },
                "widgets": [],
            }
        },
        headers=headers,
    )
    assert r_bad_schema.status_code == 200
    assert r_bad_schema.json()["valid"] is False
    assert any(
        "end date" in err["message"].lower()
        for err in r_bad_schema.json()["errors"]
    )

    # Import invalid payload returns 422
    r_imp_bad = client.post(
        "/api/views/import",
        json={
            "slug": "bad-import",
            "title": "Bad Import",
            "raw": "schema_version: 99\nwidgets: []",
            "format": "yaml",
        },
        headers=headers,
    )
    assert r_imp_bad.status_code == 422


def test_presets_endpoints_and_render(client):
    headers, _ = _register(client, email="v3@example.com", username="viewuser3")

    r_list = client.get("/api/views/presets", headers=headers)
    assert r_list.status_code == 200
    preset_ids = {p["id"] for p in r_list.json()}
    assert preset_ids == {
        "overview",
        "buckets_50_30_20",
        "debt_savings_runway",
        "plans_trips_timeline",
    }

    r_apply = client.post(
        "/api/views/presets/buckets_50_30_20?slug=buckets&set_default=true",
        headers=headers,
    )
    assert r_apply.status_code == 200, r_apply.text
    body = r_apply.json()
    assert body["slug"] == "buckets"
    assert body["is_default"] is True
    assert "Needs" in body["config"]["category_groups"]

    r_render = client.get("/api/views/buckets/render", headers=headers)
    assert r_render.status_code == 200
    assert len(r_render.json()["widgets"]) == 6

    # Apply plans_trips_timeline and debt_savings_runway and render both
    for pid in ("debt_savings_runway", "plans_trips_timeline"):
        assert client.post(f"/api/views/presets/{pid}", headers=headers).status_code == 200
        assert client.get(f"/api/views/{pid}/render", headers=headers).status_code == 200

    # Unknown preset returns 404
    assert client.post("/api/views/presets/does-not-exist", headers=headers).status_code == 404


def test_views_per_user_isolation(client):
    h1, _ = _register(client, email="iso1@example.com", username="iso1")
    h2, _ = _register(client, email="iso2@example.com", username="iso2")

    # User 1 creates a private view and private transaction
    cfg = default_overview_config().model_dump(mode="json")
    r_create = client.post(
        "/api/views",
        json={"slug": "user1-secret-view", "title": "Private", "config": cfg},
        headers=h1,
    )
    assert r_create.status_code == 201

    client.post(
        "/api/transactions/",
        json={
            "amount": 1234.0,
            "type": "income",
            "category": "salary",
            "date": date.today().isoformat(),
            "description": "User1 Income",
        },
        headers=h1,
    )

    # User 2 cannot read, render, update, export, or delete User 1's view
    assert client.get("/api/views/user1-secret-view", headers=h2).status_code == 404
    assert client.get("/api/views/user1-secret-view/render", headers=h2).status_code == 404
    assert client.get("/api/views/user1-secret-view/export", headers=h2).status_code == 404
    assert (
        client.put(
            "/api/views/user1-secret-view", json={"title": "Hijacked"}, headers=h2
        ).status_code
        == 404
    )
    assert client.delete("/api/views/user1-secret-view", headers=h2).status_code == 404

    # User 2's rendered overview must not include User 1's income
    r_u2_render = client.get("/api/views/overview/render", headers=h2)
    assert r_u2_render.status_code == 200
    u2_income = next(
        w for w in r_u2_render.json()["widgets"] if w["id"] == "kpi_total_income"
    )
    assert u2_income["data"]["value"] == 0.0


def test_capabilities_endpoint(client, monkeypatch):
    from app.config import SUPPORTED_AI_PROVIDERS, get_settings

    assert client.get("/api/capabilities").status_code in (401, 403)

    headers, user_id = _register(client, email="cap@example.com", username="capuser")
    settings = get_settings()

    monkeypatch.setattr(settings, "cashflow_workspaces_enabled", True, raising=False)
    monkeypatch.setattr(settings, "finance_ledger_enabled", True, raising=False)
    monkeypatch.setattr(settings, "ai_provider", "anthropic", raising=False)
    monkeypatch.setattr(settings, "anthropic_api_key", "", raising=False)
    monkeypatch.setattr(settings, "openai_api_key", "", raising=False)

    r = client.get("/api/capabilities", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body == {
        "cashflow_workspaces": True,
        "finance_ledger": True,
        "ai_provider": "anthropic",
        "ai_configured": False,
        "openai_configured": False,
        "supported_ai_providers": list(SUPPORTED_AI_PROVIDERS),
    }

    # Enabling openai_api_key flips openai_configured without leaking key
    fake_openai = "sk-TESTONLYnotarealkey1234567890"
    monkeypatch.setattr(settings, "openai_api_key", fake_openai, raising=False)
    r2 = client.get("/api/capabilities", headers=headers)
    assert r2.status_code == 200
    assert fake_openai not in r2.text
    assert r2.json()["openai_configured"] is True
    assert r2.json()["ai_configured"] is False

    # Clear env openai key and store user secret + user preference override -> openai
    monkeypatch.setattr(settings, "openai_api_key", "", raising=False)
    r_pref = client.put(
        "/api/preferences", json={"ai_provider": "openai"}, headers=headers
    )
    assert r_pref.status_code == 200
    r_oai_sec = client.put(
        f"/api/secrets/{SECRET_OPENAI_API_KEY}",
        json={"value": fake_openai},
        headers=headers,
    )
    assert r_oai_sec.status_code == 200

    r_oai = client.get("/api/capabilities", headers=headers)
    assert r_oai.status_code == 200
    assert fake_openai not in r_oai.text
    assert r_oai.json()["ai_provider"] == "openai"
    assert r_oai.json()["openai_configured"] is True
    assert r_oai.json()["ai_configured"] is True

    # Storing generic provider secret also marks active provider configured
    fake_ant = "sk-ant-TESTONLYnotarealkey1234567890"
    client.put("/api/preferences", json={"ai_provider": "anthropic"}, headers=headers)
    r_sec = client.put(
        f"/api/secrets/{SECRET_AI_PROVIDER_KEY}",
        json={"value": fake_ant},
        headers=headers,
    )
    assert r_sec.status_code == 200

    r3 = client.get("/api/capabilities", headers=headers)
    assert r3.status_code == 200
    assert fake_ant not in r3.text
    assert fake_openai not in r3.text
    assert r3.json()["ai_provider"] == "anthropic"
    assert r3.json()["ai_configured"] is True

    # Ensure encrypt() helper works cleanly as well when testing direct secret storage
    assert encrypt(fake_ant) != fake_ant
    assert user_id


def test_render_date_ranges_filters_and_chart_variants(db_session):
    user = User(id="u-var", email="var@example.com", username="varuser")
    db_session.add(user)
    tag_keep = Tag(user_id=user.id, name="keep")
    tag_drop = Tag(user_id=user.id, name="drop")
    db_session.add_all([tag_keep, tag_drop])

    today = date.today()
    trip = Trip(
        user_id=user.id,
        title="Tokyo",
        start_date=today - timedelta(days=3),
        end_date=today + timedelta(days=3),
        status=TripStatus.planned,
    )
    db_session.add(trip)
    db_session.flush()

    db_session.add_all(
        [
            Transaction(
                user_id=user.id,
                amount=1000,
                type=TransactionType.income,
                category="salary",
                date=today - timedelta(days=2),
                tags=[tag_keep],
            ),
            Transaction(
                user_id=user.id,
                amount=300,
                type=TransactionType.expense,
                category="food",
                date=today - timedelta(days=1),
                tags=[tag_keep],
                trip_id=trip.id,
            ),
            Transaction(
                user_id=user.id,
                amount=200,
                type=TransactionType.expense,
                category="excluded_cat",
                date=today,
                tags=[tag_drop],
            ),
        ]
    )
    db_session.add(
        Budget(
            user_id=user.id,
            name="Food Cap",
            amount=500,
            category="food",
            period_start=today - timedelta(days=10),
            period_end=today + timedelta(days=10),
        )
    )
    db_session.add(
        SavingsGoal(
            user_id=user.id,
            name="Reserve",
            target_amount=1000,
            current_amount=250,
        )
    )
    db_session.add(
        Debt(
            user_id=user.id,
            name="Card",
            balance=400,
            original_balance=1000,
            debt_type=DebtType.credit_card,
        )
    )
    db_session.commit()

    for preset_range in ("7d", "30d", "90d", "6m", "12m", "ytd"):
        cfg = MoneyViewConfig.model_validate(
            {
                "schema_version": 1,
                "global_filters": {
                    "date_range": preset_range,
                    "exclude_categories": ["excluded_cat"],
                    "tags": ["keep"],
                },
                "widgets": [
                    {
                        "id": "kpi_exp",
                        "title": "Exp",
                        "type": "kpi_card",
                        "span": 4,
                        "query": {"metric": "total_expense"},
                    },
                    {
                        "id": "kpi_net",
                        "title": "Net",
                        "type": "kpi_card",
                        "span": 4,
                        "query": {"metric": "net_savings"},
                    },
                    {
                        "id": "kpi_rate",
                        "title": "Rate",
                        "type": "kpi_card",
                        "span": 4,
                        "query": {"metric": "savings_rate"},
                    },
                    {
                        "id": "kpi_brem",
                        "title": "Budget Rem",
                        "type": "kpi_card",
                        "span": 6,
                        "query": {"metric": "budget_remaining"},
                    },
                    {
                        "id": "kpi_sav",
                        "title": "Savings",
                        "type": "kpi_card",
                        "span": 6,
                        "query": {"metric": "savings_total"},
                    },
                ],
            }
        )
        res = render_view_config(db_session, user.id, cfg)
        m = {w["id"]: w["data"] for w in res["widgets"]}
        assert m["kpi_exp"]["value"] == 300.0
        assert m["kpi_net"]["value"] == 700.0
        assert m["kpi_rate"]["value"] == 70.0
        assert m["kpi_rate"]["formatted"] == "70.0%"
        assert m["kpi_brem"]["value"] == 200.0
        assert m["kpi_sav"]["value"] == 250.0

    # CustomDateRange + chart granularities + donut debt/tag + trip filter
    custom_cfg = MoneyViewConfig.model_validate(
        {
            "schema_version": 1,
            "global_filters": {
                "date_range": {
                    "start": (today - timedelta(days=5)).isoformat(),
                    "end": today.isoformat(),
                },
                "exclude_categories": ["excluded_cat"],
            },
            "widgets": [
                {
                    "id": "bar_month",
                    "title": "Monthly",
                    "type": "bar_chart",
                    "span": 4,
                    "query": {"group_by": "month", "transaction_type": "expense"},
                },
                {
                    "id": "bar_week",
                    "title": "Weekly",
                    "type": "bar_chart",
                    "span": 4,
                    "query": {"group_by": "week", "transaction_type": "expense"},
                },
                {
                    "id": "bar_cat",
                    "title": "Cat",
                    "type": "bar_chart",
                    "span": 4,
                    "query": {"group_by": "category", "transaction_type": "expense"},
                },
                {
                    "id": "line_day",
                    "title": "Daily Net",
                    "type": "line_area_chart",
                    "span": 6,
                    "query": {"series": "net_cashflow", "granularity": "day"},
                },
                {
                    "id": "line_week",
                    "title": "Weekly Flow",
                    "type": "line_area_chart",
                    "span": 6,
                    "query": {"series": "income_vs_expense", "granularity": "week"},
                },
                {
                    "id": "donut_tag",
                    "title": "Donut Tag",
                    "type": "donut_chart",
                    "span": 6,
                    "query": {"group_by": "tag", "transaction_type": "expense"},
                },
                {
                    "id": "donut_debt",
                    "title": "Donut Debt",
                    "type": "donut_chart",
                    "span": 6,
                    "query": {"group_by": "debt"},
                },
            ],
        }
    )
    rendered = render_view_config(db_session, user.id, custom_cfg)
    assert "preset" not in rendered["date_range"]
    wmap = {w["id"]: w["data"] for w in rendered["widgets"]}
    assert sum(i["value"] for i in wmap["bar_month"]["items"]) == 300.0
    assert sum(i["value"] for i in wmap["bar_week"]["items"]) == 300.0
    assert wmap["bar_cat"]["items"] == [{"label": "food", "value": 300.0}]
    assert len(wmap["line_day"]["points"]) == 6
    assert len(wmap["line_week"]["points"]) >= 1
    assert wmap["donut_tag"]["items"] == [
        {"label": "keep", "value": 300.0, "share_percent": 100.0}
    ]
    assert wmap["donut_debt"]["items"] == [
        {"label": "Card", "value": 400.0, "share_percent": 100.0}
    ]


def test_views_auth_and_edge_cases(client):
    assert client.get("/api/views").status_code in (401, 403)
    assert client.get("/api/views/presets").status_code in (401, 403)

    headers, _ = _register(client, email="edge@example.com", username="edgeuser")

    # Partial PUT on nonexistent view returns 404
    assert (
        client.put("/api/views/missing-view", json={"title": "Nope"}, headers=headers)
        .status_code
        == 404
    )
    assert client.delete("/api/views/missing-view", headers=headers).status_code == 404
    assert client.get("/api/views/missing-view", headers=headers).status_code == 404

    # Invalid slug on preset application returns 422
    assert (
        client.post(
            "/api/views/presets/overview?slug=INVALID%20SLUG", headers=headers
        ).status_code
        == 422
    )

    # POST /api/views without raw or config returns 422
    assert (
        client.post(
            "/api/views",
            json={"slug": "empty-cfg", "title": "Empty"},
            headers=headers,
        ).status_code
        == 422
    )


def test_preset_copy_keeps_the_default_when_a_slug_is_taken(client):
    headers, _ = _register(client)
    assert client.get("/api/views", headers=headers).status_code == 200
    overview = client.get("/api/views/overview", headers=headers).json()
    assert overview["is_default"]

    # Use the same query-string contract as the preset picker.
    copy = client.post(
        "/api/views/presets/overview?slug=overview-2&set_default=false",
        headers=headers,
    )
    assert copy.status_code == 200
    assert copy.json()["id"] != overview["id"]
    assert not copy.json()["is_default"]

    conflict = client.post(
        "/api/views/presets/buckets_50_30_20?slug=overview-2&set_default=true",
        headers=headers,
    )
    assert conflict.status_code == 409
    assert client.get("/api/views/overview", headers=headers).json() == overview
    assert client.get("/api/views/overview-2", headers=headers).json() == copy.json()
