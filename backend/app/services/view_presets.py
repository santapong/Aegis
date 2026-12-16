"""Prebuilt money view presets for Aegis."""
from __future__ import annotations

import copy
from typing import Any

import yaml

from ..schemas.money_view import MoneyViewConfig


def _build_preset(
    preset_id: str,
    title: str,
    description: str,
    raw_config: dict[str, Any],
) -> dict[str, Any]:
    validated = MoneyViewConfig.model_validate(raw_config)
    config_dict = validated.model_dump(mode="json")
    return {
        "id": preset_id,
        "slug": preset_id,
        "title": title,
        "description": description,
        "config": config_dict,
        "yaml": yaml.safe_dump(config_dict, sort_keys=False, allow_unicode=True),
    }


VIEW_PRESETS: dict[str, dict[str, Any]] = {
    "overview": _build_preset(
        preset_id="overview",
        title="Personal Overview",
        description="Balanced overview of income, expenses, budgets, and recent activity.",
        raw_config={
            "schema_version": 1,
            "global_filters": {
                "date_range": "30d",
                "transaction_type": "all",
            },
            "category_groups": {},
            "layout": {"columns": 12},
            "widgets": [
                {
                    "id": "kpi_total_income",
                    "title": "Total Income",
                    "type": "kpi_card",
                    "span": 6,
                    "query": {
                        "metric": "total_income",
                        "compare_previous": True,
                    },
                },
                {
                    "id": "kpi_total_expense",
                    "title": "Total Expense",
                    "type": "kpi_card",
                    "span": 6,
                    "query": {
                        "metric": "total_expense",
                        "compare_previous": True,
                    },
                },
                {
                    "id": "kpi_net_savings",
                    "title": "Net Savings",
                    "type": "kpi_card",
                    "span": 6,
                    "query": {
                        "metric": "net_savings",
                        "compare_previous": True,
                    },
                },
                {
                    "id": "kpi_savings_rate",
                    "title": "Savings Rate",
                    "type": "kpi_card",
                    "span": 6,
                    "query": {
                        "metric": "savings_rate",
                        "compare_previous": True,
                    },
                },
                {
                    "id": "expense_by_category",
                    "title": "Expense by Category",
                    "type": "donut_chart",
                    "span": 6,
                    "query": {
                        "group_by": "category",
                        "transaction_type": "expense",
                    },
                },
                {
                    "id": "income_vs_expense_6m",
                    "title": "6-Month Income vs Expense",
                    "type": "line_area_chart",
                    "span": 6,
                    "query": {
                        "series": "income_vs_expense",
                        "date_range": "6m",
                        "granularity": "month",
                    },
                },
                {
                    "id": "active_budgets",
                    "title": "Active Budgets",
                    "type": "budget_progress",
                    "span": 6,
                    "query": {
                        "limit": 10,
                    },
                },
                {
                    "id": "recent_transactions",
                    "title": "Recent Transactions",
                    "type": "transactions_table",
                    "span": 6,
                    "query": {
                        "sort_by": "date_desc",
                        "limit": 10,
                    },
                },
            ],
        },
    ),
    "buckets_50_30_20": _build_preset(
        preset_id="buckets_50_30_20",
        title="50/30/20 Money Buckets",
        description="Track spending across Needs, Wants, and Future buckets using the 50/30/20 rule.",
        raw_config={
            "schema_version": 1,
            "global_filters": {
                "date_range": "30d",
                "transaction_type": "all",
            },
            "category_groups": {
                "Needs": ["housing", "utilities", "food", "transport", "healthcare"],
                "Wants": ["entertainment", "dining", "shopping"],
                "Future": ["savings", "investment"],
            },
            "layout": {"columns": 12},
            "widgets": [
                {
                    "id": "kpi_net_savings",
                    "title": "Net Savings",
                    "type": "kpi_card",
                    "span": 4,
                    "query": {
                        "metric": "net_savings",
                        "compare_previous": True,
                    },
                },
                {
                    "id": "kpi_burn_rate",
                    "title": "Daily Burn Rate",
                    "type": "kpi_card",
                    "span": 4,
                    "query": {
                        "metric": "burn_rate",
                        "compare_previous": True,
                    },
                },
                {
                    "id": "kpi_budget_remaining",
                    "title": "Budget Remaining",
                    "type": "kpi_card",
                    "span": 4,
                    "query": {
                        "metric": "budget_remaining",
                    },
                },
                {
                    "id": "bucket_allocation",
                    "title": "Bucket Allocation",
                    "type": "donut_chart",
                    "span": 6,
                    "query": {
                        "group_by": "category_group",
                        "transaction_type": "expense",
                    },
                },
                {
                    "id": "bucket_comparison",
                    "title": "Group Comparison",
                    "type": "bar_chart",
                    "span": 6,
                    "query": {
                        "group_by": "category_group",
                        "transaction_type": "expense",
                    },
                },
                {
                    "id": "buckets_goal_tracker",
                    "title": "Goal Tracker",
                    "type": "goal_tracker",
                    "span": 12,
                    "query": {
                        "limit": 10,
                    },
                },
            ],
        },
    ),
    "debt_savings_runway": _build_preset(
        preset_id="debt_savings_runway",
        title="Savings & Debt Runway",
        description="Monitor savings goals, debt breakdown, and a 6-month cashflow runway projection.",
        raw_config={
            "schema_version": 1,
            "global_filters": {
                "date_range": "90d",
                "transaction_type": "all",
            },
            "category_groups": {},
            "layout": {"columns": 12},
            "widgets": [
                {
                    "id": "kpi_savings_total",
                    "title": "Total Savings",
                    "type": "kpi_card",
                    "span": 4,
                    "query": {
                        "metric": "savings_total",
                    },
                },
                {
                    "id": "kpi_debt_total",
                    "title": "Total Debt",
                    "type": "kpi_card",
                    "span": 4,
                    "query": {
                        "metric": "debt_total",
                    },
                },
                {
                    "id": "kpi_runway_net_savings",
                    "title": "Net Savings (90d)",
                    "type": "kpi_card",
                    "span": 4,
                    "query": {
                        "metric": "net_savings",
                        "compare_previous": True,
                    },
                },
                {
                    "id": "runway_goal_tracker",
                    "title": "Savings Goals & Debts",
                    "type": "goal_tracker",
                    "span": 6,
                    "query": {
                        "limit": 10,
                    },
                },
                {
                    "id": "debt_breakdown",
                    "title": "Debt Breakdown",
                    "type": "donut_chart",
                    "span": 6,
                    "query": {
                        "group_by": "debt",
                    },
                },
                {
                    "id": "forecast_6m",
                    "title": "6-Month Forecast Projection",
                    "type": "line_area_chart",
                    "span": 6,
                    "query": {
                        "series": "forecast_projection",
                        "forecast_months": 6,
                        "granularity": "month",
                    },
                },
                {
                    "id": "plans_timeline",
                    "title": "Plans Timeline",
                    "type": "gantt_timeline",
                    "span": 6,
                    "query": {
                        "limit": 20,
                    },
                },
            ],
        },
    ),
    "plans_trips_timeline": _build_preset(
        preset_id="plans_trips_timeline",
        title="Plans & Trips Timeline",
        description="Track financial plans, trip spending, and budget vs actual performance.",
        raw_config={
            "schema_version": 1,
            "global_filters": {
                "date_range": "90d",
                "transaction_type": "all",
            },
            "category_groups": {},
            "layout": {"columns": 12},
            "widgets": [
                {
                    "id": "kpi_trips_budget_remaining",
                    "title": "Budget Remaining",
                    "type": "kpi_card",
                    "span": 4,
                    "query": {
                        "metric": "budget_remaining",
                    },
                },
                {
                    "id": "kpi_trips_total_expense",
                    "title": "Total Expense",
                    "type": "kpi_card",
                    "span": 4,
                    "query": {
                        "metric": "total_expense",
                        "compare_previous": True,
                    },
                },
                {
                    "id": "kpi_trips_total_income",
                    "title": "Total Income",
                    "type": "kpi_card",
                    "span": 4,
                    "query": {
                        "metric": "total_income",
                        "compare_previous": True,
                    },
                },
                {
                    "id": "plans_and_trips_gantt",
                    "title": "Plans & Trips Timeline",
                    "type": "gantt_timeline",
                    "span": 12,
                    "query": {
                        "limit": 25,
                    },
                },
                {
                    "id": "spending_by_trip",
                    "title": "Spending by Trip",
                    "type": "bar_chart",
                    "span": 6,
                    "query": {
                        "group_by": "trip",
                        "transaction_type": "expense",
                    },
                },
                {
                    "id": "budget_vs_actual",
                    "title": "Budget vs Actual",
                    "type": "bar_chart",
                    "span": 6,
                    "query": {
                        "group_by": "budget_vs_actual",
                    },
                },
                {
                    "id": "filtered_transactions",
                    "title": "Filtered Transactions",
                    "type": "transactions_table",
                    "span": 12,
                    "query": {
                        "sort_by": "date_desc",
                        "limit": 15,
                    },
                },
            ],
        },
    ),
}


def list_presets() -> list[dict[str, Any]]:
    """Return all available presets as independent dictionary copies."""
    return [copy.deepcopy(preset) for preset in VIEW_PRESETS.values()]


def get_preset(preset_id: str) -> dict[str, Any] | None:
    """Return a single preset copy by id, or None if not found."""
    preset = VIEW_PRESETS.get(preset_id)
    return copy.deepcopy(preset) if preset is not None else None


def default_overview_config() -> MoneyViewConfig:
    """Return a validated MoneyViewConfig for the default Personal Overview preset."""
    return MoneyViewConfig.model_validate(VIEW_PRESETS["overview"]["config"])
