"""Cross-check money views and agent tools against independent financial records."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from app.database import Base
from app.models import Budget, Plan, Transaction, User, UserPreferences
from app.models.plan import PlanCategory, Recurrence
from app.models.transaction import TransactionType
from app.routers.budgets import budget_comparison
from app.routers.dashboard import get_summary
from app.schemas.money_view import MoneyViewConfig
from app.services import ai_agent, finance_reads, money_ledger
from app.services.ai_engine import AIEngine
from app.services.money_activity import occurrences
from app.services.view_engine import render_view_config
from app.services.view_presets import default_overview_config
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from .test_money_ledger import sessions as migrated_sessions  # noqa: F401


@pytest.fixture
def owner_db():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def fk(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine) as db:
        owner = User(
            username="primary", email="one@example.invalid", hashed_password="example"
        )
        db.add(owner)
        db.flush()
        db.add(UserPreferences(user_id=owner.id, currency="THB"))
        db.commit()
        yield db, owner
    engine.dispose()


def agent(db, owner):
    # No provider or transport is needed to compare accounting logic.
    helper = object.__new__(AIEngine)
    helper.user_id = owner.id
    helper.db = db
    return helper


def view(db, owner, widgets, **filters):
    layout = MoneyViewConfig.model_validate(
        {
            "global_filters": filters,
            "widgets": [
                {"id": str(i), "title": kind, "type": kind, "query": query}
                for i, (kind, query) in enumerate(widgets)
            ],
        }
    )
    return render_view_config(db, owner.id, layout)


def expense(db, owner, amount, when, **fields):
    db.add(
        Transaction(
            user_id=owner.id,
            amount=Decimal(str(amount)),
            date=when,
            type=TransactionType.expense,
            category="food",
            **fields,
        )
    )


def tracked(db, owner):
    account = money_ledger.create_account(
        db, owner.id, {"name": "Example bank", "subtype": "bank"}, "bank"
    )
    money_ledger.create_openings(
        db,
        owner.id,
        {
            "cutoff_at": "2020-01-01T00:00:00+07:00",
            "reviewed": True,
            "accounts": [
                {"account_id": account["id"], "signed_balance_minor": "200000"}
            ],
        },
        "opening",
    )
    db.commit()
    today = finance_reads.financial_today(db, owner.id)

    def post(kind, amount, **extra):
        fields = dict(
            type=kind,
            amount_minor=str(amount),
            occurred_on=today.isoformat(),
            description="Example " + kind,
            category="food",
            currency="THB",
            **extra,
        )
        fields["source_account_id" if kind == "expense" else "target_account_id"] = (
            account["id"]
        )
        draft = money_ledger.create_draft(db, owner.id, fields)
        result = money_ledger.confirm_draft(
            db, owner.id, draft["id"], draft["version"], "post-" + kind
        )
        db.commit()
        return result["journal_id"]

    original = post("expense", 15025)
    post("refund", 2025, original_expense_entry_id=original)
    post("income", 40000)
    return today, original


def test_widgets_and_agent_use_posted_effects_once(owner_db):
    db, owner = owner_db
    today, journal = tracked(db, owner)
    expense(
        db, owner, 150.25, today, migration_currency="THB", migrated_journal_id=journal
    )
    expense(
        db, owner, 777, today
    )  # Unreviewed history must not become posted activity.
    db.commit()
    assert get_summary(db, owner).monthly_expenses == 130
    result = render_view_config(db, owner.id, default_overview_config())
    data = {w["id"]: w["data"] for w in result["widgets"]}
    assert data["kpi_total_income"]["value"] == 400
    assert data["kpi_total_expense"]["value"] == 130
    assert data["kpi_net_savings"]["value"] == 270
    assert data["recent_transactions"]["total_count"] == 3
    assert sorted(r["amount"] for r in data["recent_transactions"]["rows"]) == [
        -20.25,
        150.25,
        400,
    ]
    assert data["expense_by_category"]["total"] == 130
    assert data["income_vs_expense_6m"]["points"][-1]["net"] == 270
    helper = agent(db, owner)
    assert ai_agent._tool_get_financial_summary(helper, {})["total_expenses"] == 130
    for mode in ("aggregate", "rows"):
        values = ai_agent._tool_query_financial_data(
            helper,
            {"dataset": "transactions", "mode": mode, "transaction_type": "expense"},
        )
        assert values["total_count"] == 2
        assert values["currency"] == "THB"
        assert values["total_amount"] == 130
    chart, summary = view(
        db, owner, [("bar_chart", {"transaction_type": "expense"}), ("ai_summary", {})]
    )["widgets"]
    assert chart["data"]["items"] == [{"label": "food", "value": 130}]
    assert summary["data"]["stats"]["total_expense"] == 130


def test_unconfirmed_limit_is_never_assumed_to_be_baht(owner_db):
    db, owner = owner_db
    today, _ = tracked(db, owner)
    limit = Budget(
        user_id=owner.id,
        name="Food",
        category="food",
        amount=200,
        period_start=today,
        period_end=today,
    )
    db.add(limit)
    db.commit()
    widgets = [("kpi_card", {"metric": "budget_remaining"}), ("budget_progress", {})]
    assert all("notice" in w["data"] for w in view(db, owner, widgets)["widgets"])
    assert "error" in ai_agent._tool_query_financial_data(
        agent(db, owner), {"dataset": "budgets"}
    )
    finance_reads.confirm_currency(db, owner.id, "budget", limit)
    db.commit()
    assert view(db, owner, widgets)["widgets"][0]["data"]["value"] == 70


@pytest.mark.parametrize("days", [7, 30, 90])
def test_inclusive_dates_and_no_relabeling(owner_db, days):
    db, owner = owner_db
    today = finance_reads.financial_today(db, owner.id)
    expense(db, owner, 10, today - timedelta(days=days))
    expense(db, owner, 60, today - timedelta(days=days - 1))
    expense(db, owner, 40, today)
    expense(db, owner, 500, today + timedelta(days=1))
    db.commit()
    result = view(
        db,
        owner,
        [("kpi_card", {"metric": "total_expense", "compare_previous": True})],
        date_range=f"{days}d",
        currency="USD",
    )
    assert result["currency"] == "THB"
    rendered = result["widgets"][0]
    assert rendered["data"]["value"] == 100
    assert rendered["data"]["formatted"] == "฿100.00"
    assert rendered["data"]["previous_value"] == 10
    assert (
        result["date_range"]["start"] == (today - timedelta(days=days - 1)).isoformat()
    )
    assert agent(db, owner)._gather_context(days)["total_expenses"] == 100


def test_budget_overlap_is_deduplicated_and_dates_are_clipped(owner_db):
    db, owner = owner_db
    today = finance_reads.financial_today(db, owner.id)
    expense(db, owner, 100, today)
    expense(db, owner, 12, today - timedelta(days=9))
    for name in ("First", "Second"):
        db.add(
            Budget(
                user_id=owner.id,
                name=name,
                category="food",
                amount=200,
                period_start=today - timedelta(days=14),
                period_end=today,
            )
        )
    db.commit()
    start = today - timedelta(days=6)
    result = view(
        db, owner, [("kpi_card", {"metric": "budget_remaining"})], date_range="7d"
    )
    other = ai_agent._tool_query_financial_data(
        agent(db, owner),
        {
            "dataset": "budgets",
            "date_from": start.isoformat(),
            "date_to": today.isoformat(),
        },
    )
    assert (
        other["total_spent"]
        == budget_comparison(start, today, db, owner).total_spent
        == 100
    )
    assert result["widgets"][0]["data"]["value"] == other["total_remaining"] == 300
    assert [g["spent"] for g in other["groups"]] == [100, 100]


def test_no_out_of_window_plan_in_projection(owner_db):
    db, owner = owner_db
    today = finance_reads.financial_today(db, owner.id)
    for title, start, end in [
        ("Later", today + timedelta(days=400), None),
        ("Ended", today - timedelta(days=60), today),
    ]:
        db.add(
            Plan(
                user_id=owner.id,
                title=title,
                amount=350,
                category=PlanCategory.expense,
                currency="THB",
                recurrence=Recurrence.monthly,
                start_date=start,
                end_date=end,
            )
        )
    db.commit()
    forecast = ai_agent._tool_run_cashflow_forecast(
        agent(db, owner), {"months_ahead": 3}
    )
    assert forecast["projected_expenses"] == 0
    chart = view(db, owner, [("line_area_chart", {"series": "forecast_projection"})])
    assert all(p["expense"] == 0 for p in chart["widgets"][0]["data"]["points"])


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        (Recurrence.once, 0),
        (Recurrence.monthly, 1),
        (Recurrence.yearly, 0),
        (Recurrence.daily, 28),
        (Recurrence.weekly, 4),
    ],
)
def test_actual_calendar_boundaries(rule, expected):
    plan = Plan(start_date=date(2027, 1, 31), recurrence=rule)
    assert occurrences(plan, date(2027, 2, 1)) == expected
    plan.end_date = date(2027, 2, 27)
    if rule == Recurrence.monthly:
        assert occurrences(plan, date(2027, 2, 1)) == 0
    leap = Plan(start_date=date(2024, 2, 29), recurrence=Recurrence.yearly)
    assert occurrences(leap, date(2027, 2, 1)) == 1


def test_effects_match_detailed_report_and_verify_control_postings(owner_db):
    from app.models.finance_ledger import FinancialTransactionProjection
    from fastapi import HTTPException

    db, owner = owner_db
    today, journal = tracked(db, owner)
    original = finance_reads.report(db, owner.id, today, today)
    reduced = finance_reads.report(db, owner.id, today, today, effects_only=True)
    for field in (
        "income_minor",
        "expense_minor",
        "net_movement_minor",
        "expense_by_category_minor",
    ):
        assert reduced[field] == original[field]
    for row in reduced["transactions"]:
        assert "account_effects" not in row and "evidence_ids" not in row
    projection = (
        db.query(FinancialTransactionProjection)
        .filter_by(journal_entry_id=journal)
        .one()
    )
    projection.expense_effect_minor += 1
    db.flush()
    with pytest.raises(HTTPException) as blocked:
        render_view_config(db, owner.id, default_overview_config())
    assert blocked.value.status_code == 503
    assert blocked.value.detail["code"] == "PROJECTION_MISMATCH"


def test_default_view_queries_are_batched(owner_db):
    db, owner = owner_db
    tracked(db, owner)
    count = []
    event.listen(db.get_bind(), "before_cursor_execute", lambda *_: count.append(1))
    render_view_config(db, owner.id, default_overview_config())
    assert len(count) < 20


def test_verified_grouping_on_postgres(migrated_sessions):  # noqa: F811
    with migrated_sessions() as db:
        if db.get_bind().dialect.name != "postgresql":
            pytest.skip("Needs real PostgreSQL grouping semantics")
        owner = User(
            username="pg-check",
            email="pg-check@example.invalid",
            hashed_password="synthetic",
        )
        db.add(owner)
        db.commit()
        tracked(db, owner)
        result = render_view_config(db, owner.id, default_overview_config())
        assert result["currency"] == "THB"
        assert result["widgets"][1]["data"]["value"] == 130


def test_mixed_units_are_never_added(owner_db):
    from app.models.investment import Investment

    db, owner = owner_db
    today = finance_reads.financial_today(db, owner.id)
    for unit, value in (("THB", 20), ("USD", 10)):
        db.add(
            Plan(
                user_id=owner.id,
                title="Sample",
                currency=unit,
                amount=value,
                start_date=today,
                category=PlanCategory.expense,
            )
        )
        db.add(
            Investment(
                user_id=owner.id,
                name="Sample",
                tradingview_symbol="EXAMPLE",
                units=2,
                cost_basis=1,
                current_price=value,
                currency=unit,
            )
        )
    db.commit()
    helper = agent(db, owner)
    plans = ai_agent._tool_query_financial_data(helper, {"dataset": "plans"})
    assert plans["total_amount"] is None
    assert plans["totals_by_currency"] == {"THB": 20, "USD": 10}
    assert len(plans["groups"]) == 2
    investments = ai_agent._tool_query_financial_data(
        helper, {"dataset": "investments"}
    )
    assert investments["total_market_value"] is None
    assert investments["totals_by_currency"]["USD"]["total_market_value"] == 20
    assert investments["totals_by_currency"]["THB"]["unrealized_gain"] == 39
    donut = view(db, owner, [("donut_chart", {"group_by": "investment"})])
    assert "notice" in donut["widgets"][0]["data"]


def test_latest_same_day_entry_and_owner_boundary(owner_db):
    from datetime import datetime, timezone

    from fastapi import HTTPException

    db, owner = owner_db
    today = finance_reads.financial_today(db, owner.id)
    for hour in (8, 18):
        expense(
            db,
            owner,
            hour,
            today,
            created_at=datetime(2026, 1, 1, hour, tzinfo=timezone.utc),
        )
    other = User(
        username="other", email="other@example.invalid", hashed_password="example"
    )
    db.add(other)
    db.flush()
    expense(db, other, 999, today)
    db.commit()
    helper = agent(db, owner)
    assert helper._gather_context(7)["total_expenses"] == 26
    result = view(db, owner, [("transactions_table", {"limit": 1})])
    assert result["widgets"][0]["data"]["rows"][0]["amount"] == 18
    args = {"mode": "rows", "dataset": "transactions", "limit": 1}
    assert ai_agent._tool_query_financial_data(helper, args)["rows"][0]["amount"] == 18
    args["sort_by"] = "date_asc"
    assert ai_agent._tool_query_financial_data(helper, args)["rows"][0]["amount"] == 8
    for invalid in (
        {"categories": "food"},
        {"transaction_type": []},
        {"min_amount": {}},
    ):
        assert "error" in ai_agent._tool_query_financial_data(
            helper, {**args, **invalid}
        )
    helper.user_id = None
    with pytest.raises(HTTPException) as blocked:
        helper._gather_context(7)
    assert blocked.value.status_code == 401


def test_missing_projection_is_reported(owner_db):
    from app.models.finance_ledger import FinancialTransactionProjection
    from fastapi import HTTPException

    db, owner = owner_db
    today, journal = tracked(db, owner)
    db.query(FinancialTransactionProjection).filter_by(
        journal_entry_id=journal
    ).delete()
    db.flush()
    for compact in (False, True):
        with pytest.raises(HTTPException) as blocked:
            finance_reads.report(db, owner.id, today, today, effects_only=compact)
        assert blocked.value.detail["code"] == "PROJECTION_MISMATCH"


def test_unbounded_daily_chart_requests_a_shorter_window(owner_db):
    db, owner = owner_db
    result = view(
        db,
        owner,
        [("line_area_chart", {"granularity": "day"})],
        date_range={"start": "0001-01-01", "end": "9999-12-31"},
    )
    assert "notice" in result["widgets"][0]["data"]
