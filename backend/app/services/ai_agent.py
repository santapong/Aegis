"""Aegis Financial Agent — read-only financial queries, forecasting, and
confirmation-gated write proposals across all 8 AI providers."""
from __future__ import annotations

import hmac
import json
import math
import re
import time
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import HTTPException
from loguru import logger
from pydantic import ValidationError
from sqlalchemy import func as sa_func
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..cache import invalidate_user_all
from ..config import get_settings
from ..models.budget import Budget
from ..models.debt import Debt
from ..models.investment import Investment
from ..models.money_view import MoneyView
from ..models.plan import Plan, PlanCategory, PlanStatus, Priority, Recurrence
from ..models.savings_goal import SavingsGoal
from ..models.user_preferences import DEFAULT_CURRENCY, UserPreferences
from ..schemas.money_view import MoneyViewConfig
from .ai_engine import (
    AIEngine,
    _normalize_generated_view_config,
    _redact,
    _swapped_token_kwarg,
    _token_limit_kwarg,
    provider_failure_message,
)
from .finance_reads import cutover_active, financial_today, lock_legacy_owner
from .money_activity import Activity, month_plan_totals, order_movements
from .money_ledger import _replay, _save, digest
from .view_engine import upsert_view

_MAX_TOOL_ROUNDS = 5
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

# ---------------------------------------------------------------------------
# Tool Definitions (Anthropic native format; converted dynamically for OpenAI)
# ---------------------------------------------------------------------------

AGENT_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_financial_summary",
        "description": (
            "Get a high-level summary of the user's actual income, expenses, "
            "net savings, savings rate, category breakdown, active plans, and "
            "counts of budgets, goals, and debts over the last N days."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 365,
                    "default": 90,
                    "description": "Lookback window in days (1..365, default 90).",
                },
            },
        },
    },
    {
        "name": "query_financial_data",
        "description": (
            "Query and aggregate the user's transactions, budgets, savings goals, "
            "debts, financial plans, or investments with filters and sorting."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "dataset": {
                    "type": "string",
                    "enum": [
                        "transactions",
                        "budgets",
                        "goals",
                        "debts",
                        "plans",
                        "investments",
                    ],
                },
                "mode": {
                    "type": "string",
                    "enum": ["aggregate", "rows"],
                    "default": "aggregate",
                },
                "group_by": {
                    "type": "string",
                    "enum": [
                        "category",
                        "month",
                        "week",
                        "type",
                        "status",
                        "debt_type",
                    ],
                },
                "date_from": {
                    "type": "string",
                    "description": "Inclusive start date YYYY-MM-DD.",
                },
                "date_to": {
                    "type": "string",
                    "description": "Inclusive end date YYYY-MM-DD.",
                },
                "transaction_type": {
                    "type": "string",
                    "enum": ["income", "expense", "all"],
                },
                "categories": {
                    "type": "array",
                    "items": {"type": "string"},
                },
                "search": {
                    "type": "string",
                    "description": "Case-insensitive substring match on description/title/name.",
                },
                "min_amount": {"type": "number"},
                "max_amount": {"type": "number"},
                "sort_by": {
                    "type": "string",
                    "enum": [
                        "total_desc",
                        "total_asc",
                        "date_desc",
                        "amount_desc",
                        "count_desc",
                    ],
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 20,
                },
            },
            "required": ["dataset"],
        },
    },
    {
        "name": "list_user_views",
        "description": "List the user's saved MoneyView dashboards.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "run_cashflow_forecast",
        "description": (
            "Compute a deterministic cashflow forecast from recent 180-day "
            "history, active recurring plans, and debt minimum payments."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "months_ahead": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 24,
                    "default": 3,
                },
            },
        },
    },
    {
        "name": "propose_create_view",
        "description": (
            "Propose creating a new MoneyView dashboard with an unused slug for the user to "
            "review and confirm before saving."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "slug": {"type": "string"},
                "description": {"type": "string"},
                "config": {"type": "object"},
                "is_default": {"type": "boolean"},
            },
            "required": ["title", "config"],
        },
    },
    {
        "name": "propose_create_budget",
        "description": (
            "Propose creating a category budget for the user to review and "
            "confirm before saving."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "category": {"type": "string"},
                "amount": {"type": "number"},
                "period_start": {"type": "string", "description": "YYYY-MM-DD"},
                "period_end": {"type": "string", "description": "YYYY-MM-DD"},
            },
            "required": ["name", "category", "amount"],
        },
    },
    {
        "name": "propose_create_goal",
        "description": (
            "Propose creating a savings goal for the user to review and confirm "
            "before saving."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "target_amount": {"type": "number"},
                "current_amount": {"type": "number"},
                "deadline": {"type": "string", "description": "YYYY-MM-DD"},
                "category": {"type": "string"},
            },
            "required": ["name", "target_amount"],
        },
    },
    {
        "name": "propose_create_plan",
        "description": (
            "Propose creating a financial plan item for the user to review and "
            "confirm before saving."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "category": {
                    "type": "string",
                    "enum": ["income", "expense", "investment", "savings"],
                },
                "amount": {"type": "number"},
                "start_date": {"type": "string", "description": "YYYY-MM-DD"},
                "end_date": {"type": "string", "description": "YYYY-MM-DD"},
                "recurrence": {
                    "type": "string",
                    "enum": ["once", "daily", "weekly", "monthly", "yearly"],
                },
                "priority": {
                    "type": "string",
                    "enum": ["low", "medium", "high", "critical"],
                },
            },
            "required": ["title", "category", "amount"],
        },
    },
]


def _openai_tools_schema() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "parameters": tool["input_schema"],
            },
        }
        for tool in AGENT_TOOLS
    ]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _user_currency(db: Session, user_id: str | None) -> str:
    if not user_id:
        return DEFAULT_CURRENCY
    if cutover_active(db, user_id):
        return "THB"
    try:
        pref = (
            db.query(UserPreferences.currency)
            .filter(UserPreferences.user_id == user_id)
            .scalar()
        )
        return (pref or DEFAULT_CURRENCY).upper()
    except Exception:  # pragma: no cover - defensive
        return DEFAULT_CURRENCY


def _parse_iso_date(val: Any, field_name: str) -> date | None:
    if val is None or val == "":
        return None
    if isinstance(val, date):
        return val
    if not isinstance(val, str):
        raise ValueError(f"{field_name} must be YYYY-MM-DD")
    try:
        return date.fromisoformat(val.strip())
    except ValueError as exc:
        raise ValueError(f"{field_name} must be YYYY-MM-DD") from exc


def _month_bounds(ref: date) -> tuple[date, date]:
    start = ref.replace(day=1)
    if ref.month == 12:
        next_first = ref.replace(year=ref.year + 1, month=1, day=1)
    else:
        next_first = ref.replace(month=ref.month + 1, day=1)
    return start, next_first - timedelta(days=1)


def _slugify(raw: str) -> str:
    s = raw.strip().lower()
    s = re.sub(r"[^a-z0-9_-]+", "-", s)
    s = re.sub(r"-{2,}", "-", s)
    s = re.sub(r"^[^a-z0-9]+", "", s)
    s = s.rstrip("-_")
    if not s:
        s = "custom-view"
    return s[:64]


def _clamp_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(parsed, high))


# ---------------------------------------------------------------------------
# Read-only Tool Implementations
# ---------------------------------------------------------------------------


def _tool_get_financial_summary(engine: AIEngine, args: dict[str, Any]) -> dict[str, Any]:
    days = _clamp_int(args.get("days"), 90, 1, 365)
    ctx = dict(engine._gather_context(days))
    ctx.setdefault("currency", _user_currency(engine.db, engine.user_id))
    ctx["basis"] = "actual"

    if engine.user_id:
        ctx["budgets_count"] = int(
            engine.db.query(sa_func.count(Budget.id))
            .filter(Budget.user_id == engine.user_id)
            .scalar()
            or 0
        )
        ctx["savings_goals_count"] = int(
            engine.db.query(sa_func.count(SavingsGoal.id))
            .filter(SavingsGoal.user_id == engine.user_id)
            .scalar()
            or 0
        )
        ctx["debts_count"] = int(
            engine.db.query(sa_func.count(Debt.id))
            .filter(Debt.user_id == engine.user_id)
            .scalar()
            or 0
        )
    else:
        ctx["budgets_count"] = 0
        ctx["savings_goals_count"] = 0
        ctx["debts_count"] = 0
    return ctx


def _query_transactions(
    db: Session,
    user_id: str,
    args: dict[str, Any],
    mode: str,
    limit: int,
) -> dict[str, Any]:
    activity = Activity(db, user_id)
    categories = {str(c).strip().lower() for c in (args.get("categories") or []) if str(c).strip()}
    search = str(args.get("search") or "").strip().casefold()
    requested_kind = args.get("transaction_type")
    rows = activity.rows(
        _parse_iso_date(args.get("date_from"), "date_from"),
        _parse_iso_date(args.get("date_to"), "date_to"),
        kind=requested_kind if requested_kind in {"expense", "income"} else "all",
        categories=categories or None,
    )
    if search:
        rows = [r for r in rows if search in (r.description or "").casefold() or search in r.category.casefold()]
    if args.get("min_amount") is not None:
        minimum = float(args["min_amount"])
        rows = [r for r in rows if r.amount >= minimum]
    if args.get("max_amount") is not None:
        maximum = float(args["max_amount"])
        rows = [r for r in rows if r.amount <= maximum]

    sort_by = args.get("sort_by") or ("date_desc" if mode == "rows" else "total_desc")
    income = sum(r.minor for r in rows if r.type == "income")
    expense = sum(r.minor for r in rows if r.type == "expense")
    result = {
        "dataset": "transactions", "mode": mode, "basis": "actual",
        "currency": activity.currency,
        "total_count": len(rows), "total_amount": (income + expense) / 100,
        "total_income": income / 100, "total_expenses": expense / 100,
        "net": (income - expense) / 100,
    }
    if mode == "rows":
        order_movements(rows, sort_by)
        return {**result, "rows": [r.as_dict() for r in rows[:limit]]}

    group_by = args.get("group_by") or "category"
    groups = defaultdict(lambda: [0, 0])
    for row in rows:
        if group_by == "month":
            group = row.date.strftime("%Y-%m")
        elif group_by == "week":
            group = (row.date - timedelta(days=row.date.weekday())).isoformat()
        elif group_by == "type":
            group = row.type
        else:
            group = row.category
        groups[group][0] += row.minor
        groups[group][1] += 1
    buckets = [{"group": k, "total": total / 100, "count": count}
               for k, (total, count) in groups.items()]

    if sort_by == "total_asc":
        buckets.sort(key=lambda b: (b["total"], b["group"]))
    elif sort_by == "count_desc":
        buckets.sort(key=lambda b: (-b["count"], -b["total"]))
    elif sort_by == "date_desc" and group_by in ("month", "week"):
        buckets.sort(key=lambda b: b["group"], reverse=True)
    else:
        buckets.sort(key=lambda b: (-b["total"], -b["count"]))

    return {**result, "group_by": group_by, "groups": buckets[:limit]}


def _query_budgets(
    db: Session, user_id: str, args: dict[str, Any], mode: str, limit: int
) -> dict[str, Any]:
    stmt = db.query(Budget).filter(Budget.user_id == user_id)
    date_from = _parse_iso_date(args.get("date_from"), "date_from")
    date_to = _parse_iso_date(args.get("date_to"), "date_to")
    if date_from is not None:
        stmt = stmt.filter(Budget.period_end >= date_from)
    if date_to is not None:
        stmt = stmt.filter(Budget.period_start <= date_to)

    categories = args.get("categories")
    if isinstance(categories, list) and categories:
        clean_cats = [str(c).strip().lower() for c in categories if str(c).strip()]
        if clean_cats:
            stmt = stmt.filter(sa_func.lower(Budget.category).in_(clean_cats))

    search = str(args.get("search") or "").strip()
    if search:
        pattern = f"%{search}%"
        stmt = stmt.filter(
            or_(Budget.name.ilike(pattern), Budget.category.ilike(pattern))
        )

    if args.get("min_amount") is not None:
        stmt = stmt.filter(Budget.amount >= float(args["min_amount"]))
    if args.get("max_amount") is not None:
        stmt = stmt.filter(Budget.amount <= float(args["max_amount"]))

    budgets = stmt.order_by(Budget.period_start.desc(), Budget.name.asc()).all()
    activity = Activity(db, user_id)
    spent_by_id, covered = {}, 0
    if budgets:
        start = date_from or min(b.period_start for b in budgets)
        end = date_to or max(b.period_end for b in budgets)
        spent_by_id, covered = activity.spending(budgets, activity.rows(start, end, kind="expense"))
    rows = []
    for b in budgets:
        spent = spent_by_id[b.id] / 100
        rows.append({
            "id": b.id, "name": b.name, "category": b.category,
            "amount": round(float(b.amount), 2), "spent": spent,
            "remaining": round(float(b.amount) - spent, 2),
            "period_start": b.period_start.isoformat(), "period_end": b.period_end.isoformat(),
        })

    if mode == "rows":
        return {
            "dataset": "budgets",
            "currency": activity.currency,
            "mode": "rows",
            "basis": "mixed",
            "total_count": len(rows),
            "rows": rows[:limit],
        }
    total_budgeted = round(sum(r["amount"] for r in rows), 2)
    total_spent = covered / 100
    return {
        "dataset": "budgets",
        "currency": activity.currency,
        "mode": "aggregate",
        "basis": "mixed",
        "count": len(rows),
        "total_budgeted": total_budgeted,
        "total_spent": total_spent,
        "total_remaining": round(total_budgeted - total_spent, 2),
        "groups": rows[:limit],
    }


def _query_goals(
    db: Session, user_id: str, args: dict[str, Any], mode: str, limit: int
) -> dict[str, Any]:
    stmt = db.query(SavingsGoal).filter(SavingsGoal.user_id == user_id)
    categories = args.get("categories")
    if isinstance(categories, list) and categories:
        clean_cats = [str(c).strip().lower() for c in categories if str(c).strip()]
        if clean_cats:
            stmt = stmt.filter(sa_func.lower(SavingsGoal.category).in_(clean_cats))
    search = str(args.get("search") or "").strip()
    if search:
        pattern = f"%{search}%"
        stmt = stmt.filter(
            or_(SavingsGoal.name.ilike(pattern), SavingsGoal.category.ilike(pattern))
        )
    if args.get("min_amount") is not None:
        stmt = stmt.filter(SavingsGoal.target_amount >= float(args["min_amount"]))
    if args.get("max_amount") is not None:
        stmt = stmt.filter(SavingsGoal.target_amount <= float(args["max_amount"]))

    goals = stmt.order_by(SavingsGoal.created_at.desc()).all()
    rows = [
        {
            "id": g.id,
            "name": g.name,
            "category": g.category,
            "current_amount": round(float(g.current_amount or 0), 2),
            "target_amount": round(float(g.target_amount or 0), 2),
            "deadline": g.deadline.isoformat() if g.deadline else None,
        }
        for g in goals
    ]
    if mode == "rows":
        return {
            "dataset": "goals",
            "mode": "rows",
            "basis": "actual",
            "total_count": len(rows),
            "rows": rows[:limit],
        }
    return {
        "dataset": "goals",
        "mode": "aggregate",
        "basis": "actual",
        "count": len(rows),
        "total_saved": round(sum(r["current_amount"] for r in rows), 2),
        "total_target": round(sum(r["target_amount"] for r in rows), 2),
        "groups": rows[:limit],
    }


def _query_debts(
    db: Session, user_id: str, args: dict[str, Any], mode: str, limit: int
) -> dict[str, Any]:
    stmt = db.query(Debt).filter(Debt.user_id == user_id)
    search = str(args.get("search") or "").strip()
    if search:
        stmt = stmt.filter(Debt.name.ilike(f"%{search}%"))
    if args.get("min_amount") is not None:
        stmt = stmt.filter(Debt.balance >= float(args["min_amount"]))
    if args.get("max_amount") is not None:
        stmt = stmt.filter(Debt.balance <= float(args["max_amount"]))

    debts = stmt.order_by(Debt.balance.desc()).all()
    rows = [
        {
            "id": d.id,
            "name": d.name,
            "debt_type": d.debt_type.value,
            "balance": round(float(d.balance or 0), 2),
            "original_balance": round(float(d.original_balance or 0), 2),
            "interest_rate": float(d.interest_rate or 0),
            "minimum_payment": round(float(d.minimum_payment or 0), 2),
            "due_date": d.due_date.isoformat() if d.due_date else None,
        }
        for d in debts
    ]
    if mode == "rows":
        return {
            "dataset": "debts",
            "mode": "rows",
            "basis": "actual",
            "total_count": len(rows),
            "rows": rows[:limit],
        }
    if args.get("group_by") == "debt_type":
        by_type: dict[str, dict[str, Any]] = {}
        for r in rows:
            dt = r["debt_type"]
            entry = by_type.setdefault(
                dt, {"group": dt, "total": 0.0, "minimum_payment": 0.0, "count": 0}
            )
            entry["total"] = round(entry["total"] + r["balance"], 2)
            entry["minimum_payment"] = round(
                entry["minimum_payment"] + r["minimum_payment"], 2
            )
            entry["count"] += 1
        groups = sorted(by_type.values(), key=lambda g: -g["total"])[:limit]
    else:
        groups = rows[:limit]
    return {
        "dataset": "debts",
        "mode": "aggregate",
        "basis": "actual",
        "count": len(rows),
        "total_balance": round(sum(r["balance"] for r in rows), 2),
        "total_minimum_payment": round(sum(r["minimum_payment"] for r in rows), 2),
        "groups": groups,
    }


def _query_plans(
    db: Session, user_id: str, args: dict[str, Any], mode: str, limit: int
) -> dict[str, Any]:
    stmt = db.query(Plan).filter(Plan.user_id == user_id)
    date_from = _parse_iso_date(args.get("date_from"), "date_from")
    date_to = _parse_iso_date(args.get("date_to"), "date_to")
    if date_from is not None:
        stmt = stmt.filter(Plan.start_date >= date_from)
    if date_to is not None:
        stmt = stmt.filter(Plan.start_date <= date_to)

    categories = args.get("categories")
    if isinstance(categories, list) and categories:
        valid_cats = [
            PlanCategory(str(c).strip().lower())
            for c in categories
            if str(c).strip().lower() in {e.value for e in PlanCategory}
        ]
        if valid_cats:
            stmt = stmt.filter(Plan.category.in_(valid_cats))

    search = str(args.get("search") or "").strip()
    if search:
        stmt = stmt.filter(Plan.title.ilike(f"%{search}%"))
    if args.get("min_amount") is not None:
        stmt = stmt.filter(Plan.amount >= float(args["min_amount"]))
    if args.get("max_amount") is not None:
        stmt = stmt.filter(Plan.amount <= float(args["max_amount"]))

    plans = stmt.order_by(Plan.start_date.asc()).all()
    rows = [
        {
            "id": p.id,
            "title": p.title,
            "category": p.category.value,
            "status": p.status.value,
            "recurrence": p.recurrence.value,
            "priority": p.priority.value,
            "amount": round(float(p.amount or 0), 2),
            "currency": p.currency,
            "start_date": p.start_date.isoformat(),
            "end_date": p.end_date.isoformat() if p.end_date else None,
            "progress": p.progress,
        }
        for p in plans
    ]
    if mode == "rows":
        return {
            "dataset": "plans",
            "mode": "rows",
            "basis": "planned",
            "total_count": len(rows),
            "rows": rows[:limit],
        }
    group_key = "status" if args.get("group_by") == "status" else "category"
    totals: dict[str, float] = {}
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        k, currency = r[group_key], r["currency"].upper()
        totals[currency] = round(totals.get(currency, 0) + r["amount"], 2)
        entry = grouped.setdefault(
            (k, currency), {"group": k, "currency": currency, "total": 0.0, "count": 0}
        )
        entry["total"] = round(entry["total"] + r["amount"], 2)
        entry["count"] += 1
    groups = sorted(grouped.values(), key=lambda g: -g["total"])[:limit]
    return {
        "dataset": "plans",
        "mode": "aggregate",
        "group_by": group_key,
        "basis": "planned",
        "count": len(rows),
        "currency": next(iter(totals)) if len(totals) == 1 else None,
        "total_amount": next(iter(totals.values()), 0) if len(totals) <= 1 else None,
        "totals_by_currency": totals,
        "groups": groups,
    }


def _query_investments(
    db: Session, user_id: str, args: dict[str, Any], mode: str, limit: int
) -> dict[str, Any]:
    stmt = db.query(Investment).filter(Investment.user_id == user_id)
    search = str(args.get("search") or "").strip()
    if search:
        pattern = f"%{search}%"
        stmt = stmt.filter(
            or_(
                Investment.name.ilike(pattern),
                Investment.tradingview_symbol.ilike(pattern),
            )
        )

    holdings = stmt.order_by(Investment.updated_at.desc()).all()
    rows = []
    for inv in holdings:
        units = float(inv.units or 0)
        price = float(inv.current_price or 0)
        cost = float(inv.cost_basis or 0)
        mkt = round(units * price, 2)
        if args.get("min_amount") is not None and mkt < float(args["min_amount"]):
            continue
        if args.get("max_amount") is not None and mkt > float(args["max_amount"]):
            continue
        rows.append(
            {
                "id": inv.id,
                "name": inv.name,
                "symbol": inv.tradingview_symbol,
                "units": units,
                "current_price": price,
                "cost_basis": round(cost, 2),
                "market_value": mkt,
                "unrealized_gain": round(mkt - cost, 2),
                "currency": inv.currency,
            }
        )

    if mode == "rows":
        return {
            "dataset": "investments",
            "mode": "rows",
            "basis": "actual",
            "total_count": len(rows),
            "rows": rows[:limit],
        }
    totals = {}
    for row in rows:
        unit = row["currency"].upper()
        bucket = totals.setdefault(unit, {
            "total_cost_basis": 0, "total_market_value": 0, "unrealized_gain": 0,
        })
        for field, source in (("total_cost_basis", "cost_basis"),
                              ("total_market_value", "market_value"),
                              ("unrealized_gain", "unrealized_gain")):
            bucket[field] = round(bucket[field] + row[source], 2)
    amount = None if len(totals) > 1 else 0
    summary = next(iter(totals.values())) if len(totals) == 1 else {
        "total_cost_basis": amount, "total_market_value": amount, "unrealized_gain": amount,
    }
    return {
        "dataset": "investments",
        "mode": "aggregate",
        "basis": "actual",
        "count": len(rows),
        "currency": next(iter(totals)) if len(totals) == 1 else None,
        "totals_by_currency": totals,
        **summary,
        "groups": rows[:limit],
    }


def _tool_query_financial_data(engine: AIEngine, args: dict[str, Any]) -> dict[str, Any]:
    if not engine.user_id:
        return {"error": "Authentication required for financial queries."}

    dataset = str(args.get("dataset") or "").strip().lower()
    mode = str(args.get("mode") or "aggregate").strip().lower()
    if mode not in ("aggregate", "rows"):
        mode = "aggregate"
    limit = _clamp_int(args.get("limit"), 20, 1, 50)

    try:
        if args.get("categories") is not None and not isinstance(args["categories"], list):
            return {"error": "categories must be an array."}
        if args.get("transaction_type") not in (None, "all", "expense", "income"):
            return {"error": "Unknown transaction type."}
        for field in ("min_amount", "max_amount"):
            if args.get(field) is not None:
                value = args[field]
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (str, float, int))
                    or not math.isfinite(float(value))
                ):
                    return {"error": f"{field} must be a finite number."}
        if dataset == "transactions":
            return _query_transactions(engine.db, engine.user_id, args, mode, limit)
        if dataset == "budgets":
            return _query_budgets(engine.db, engine.user_id, args, mode, limit)
        if dataset == "goals":
            return _query_goals(engine.db, engine.user_id, args, mode, limit)
        if dataset == "debts":
            return _query_debts(engine.db, engine.user_id, args, mode, limit)
        if dataset == "plans":
            return _query_plans(engine.db, engine.user_id, args, mode, limit)
        if dataset == "investments":
            return _query_investments(engine.db, engine.user_id, args, mode, limit)
    except (ValueError, OverflowError) as exc:
        return {"error": str(exc)}

    return {"error": f"Unknown dataset {dataset!r}"}


def _tool_list_user_views(engine: AIEngine) -> dict[str, Any]:
    if not engine.user_id:
        return {"views": []}
    rows = (
        engine.db.query(MoneyView)
        .filter(MoneyView.user_id == engine.user_id)
        .order_by(MoneyView.is_default.desc(), MoneyView.created_at.asc())
        .all()
    )
    return {
        "views": [
            {
                "slug": v.slug,
                "title": v.title,
                "is_default": bool(v.is_default),
                "widget_count": len((v.config_json or {}).get("widgets") or []),
            }
            for v in rows
        ]
    }


def _tool_run_cashflow_forecast(engine: AIEngine, args: dict[str, Any]) -> dict[str, Any]:
    months_ahead = _clamp_int(args.get("months_ahead"), 3, 1, 24)
    ctx = engine._gather_context(days=180)
    hist_monthly_income = float(ctx.get("total_income", 0.0)) / 6.0
    hist_monthly_expenses = float(ctx.get("total_expenses", 0.0)) / 6.0

    planned_monthly_income = 0.0
    planned_monthly_expenses = 0.0
    plans = []
    currency = _user_currency(engine.db, engine.user_id)
    debt_minimum_monthly = 0.0
    today = financial_today(engine.db, engine.user_id)

    if engine.user_id:
        plans = (
            engine.db.query(Plan)
            .filter(
                Plan.user_id == engine.user_id,
                Plan.status.in_([PlanStatus.planned, PlanStatus.in_progress]),
            )
            .all()
        )
        debts = engine.db.query(Debt).filter(Debt.user_id == engine.user_id).all()
        debt_minimum_monthly = sum(
            float(d.minimum_payment or 0)
            for d in debts
            if float(d.balance or 0) > 0
        )

    projection: list[dict[str, Any]] = []
    cumulative_net = 0.0
    total_income = 0.0
    total_expenses = 0.0

    for idx in range(1, months_ahead + 1):
        target_month_num = (today.month - 1 + idx) % 12 + 1
        target_year = today.year + (today.month - 1 + idx) // 12
        month = date(target_year, target_month_num, 1)
        plan_income, plan_expense = month_plan_totals(plans, month, currency)
        planned_monthly_income += plan_income / months_ahead
        planned_monthly_expenses += plan_expense / months_ahead
        m_inc = round(hist_monthly_income + plan_income, 2)
        m_exp = round(hist_monthly_expenses + plan_expense + debt_minimum_monthly, 2)
        m_net = m_inc - m_exp
        cumulative_net += m_net
        total_income += m_inc
        total_expenses += m_exp
        projection.append(
            {
                "month": f"{target_year:04d}-{target_month_num:02d}",
                "projected_income": round(m_inc, 2),
                "projected_expenses": round(m_exp, 2),
                "projected_net": round(m_net, 2),
                "cumulative_net": round(cumulative_net, 2),
            }
        )

    return {
        "basis": "forecast",
        "currency": currency,
        "excluded_foreign_plans": sum(1 for p in plans if p.currency.upper() != currency),
        "months_ahead": months_ahead,
        "historical_monthly_income": round(hist_monthly_income, 2),
        "historical_monthly_expenses": round(hist_monthly_expenses, 2),
        "planned_monthly_income": round(planned_monthly_income, 2),
        "planned_monthly_expenses": round(planned_monthly_expenses, 2),
        "debt_minimum_monthly": round(debt_minimum_monthly, 2),
        "projected_income": round(total_income, 2),
        "projected_expenses": round(total_expenses, 2),
        "projected_net_cashflow": round(cumulative_net, 2),
        "monthly_projection": projection,
    }


# ---------------------------------------------------------------------------
# Confirmation-Gated Proposal Tools (never mutate DB)
# ---------------------------------------------------------------------------


def _propose_create_view(
    args: dict[str, Any], proposals: list[dict[str, Any]]
) -> dict[str, Any]:
    title = str(args.get("title") or "").strip()[:120]
    if not title:
        return {"error": "title is required"}

    raw_config = args.get("config")
    if not isinstance(raw_config, dict):
        return {"error": "config must be an object"}

    normalized = _normalize_generated_view_config(raw_config)
    try:
        validated = MoneyViewConfig.model_validate(normalized)
    except ValidationError as exc:
        return {"error": f"Invalid view config: {exc}"}

    raw_slug = str(args.get("slug") or "").strip().lower()
    slug = _slugify(raw_slug if raw_slug else title)
    if not _SLUG_RE.match(slug):
        return {"error": f"Invalid slug {slug!r}"}

    desc_raw = args.get("description")
    description = str(desc_raw).strip() if desc_raw is not None else None
    if description == "":
        description = None

    is_default = args.get("is_default", False)
    if not isinstance(is_default, bool):
        return {"error": "is_default must be a boolean"}
    payload = {
        "slug": slug,
        "title": title,
        "description": description,
        "config": validated.model_dump(mode="json"),
        "is_default": is_default,
    }
    proposals.append(
        {
            "id": str(uuid.uuid4()),
            "action_type": "create_view",
            "title": f"Create View: {title}",
            "summary": (
                f"Save view '{title}' (slug: {slug}, "
                f"{len(validated.widgets)} widget(s))."
                + (" Make this the default dashboard." if is_default else "")
            ),
            "payload": payload,
        }
    )
    return {
        "status": "proposed",
        "action_type": "create_view",
        "slug": slug,
        "title": title,
        "message": "Proposal recorded for user confirmation; not saved yet.",
    }


def _proposal_amount(raw: Any) -> float:
    """Match the NUMERIC(12, 2) storage used for budgets, plans and goals."""
    try:
        value = Decimal(str(raw))
    except InvalidOperation as exc:
        raise ValueError("Invalid amount") from exc
    if not value.is_finite() or not 0 <= value < 10**10 or value != round(value, 2):
        raise ValueError("Enter a non-negative amount below 10 billion with at most two decimals.")
    return float(value)


def _propose_create_budget(
    engine: AIEngine, args: dict[str, Any], proposals: list[dict[str, Any]]
) -> dict[str, Any]:
    name = str(args.get("name") or "").strip()[:255]
    category = str(args.get("category") or "").strip()[:100]
    try:
        amount = _proposal_amount(args.get("amount"))
    except ValueError as exc:
        return {"error": str(exc)}
    if not name or not category or not math.isfinite(amount) or round(amount, 2) <= 0:
        return {"error": "name, category, and positive amount are required"}

    today = financial_today(engine.db, engine.user_id)
    default_start, default_end = _month_bounds(today)
    try:
        p_start = _parse_iso_date(args.get("period_start"), "period_start") or default_start
        p_end = _parse_iso_date(args.get("period_end"), "period_end") or default_end
    except ValueError as exc:
        return {"error": str(exc)}
    if p_end < p_start:
        return {"error": "period_end must be on or after period_start"}

    payload = {
        "name": name,
        "category": category,
        "amount": round(amount, 2),
        "currency": _user_currency(engine.db, engine.user_id),
        "period_start": p_start.isoformat(),
        "period_end": p_end.isoformat(),
    }
    proposals.append(
        {
            "id": str(uuid.uuid4()),
            "action_type": "create_budget",
            "title": f"Create Budget: {name}",
            "summary": (
                f"{category} budget of {payload['currency']} {amount:,.2f} "
                f"({p_start.isoformat()} to {p_end.isoformat()})."
            ),
            "payload": payload,
        }
    )
    return {
        "status": "proposed",
        "action_type": "create_budget",
        "message": "Proposal recorded for user confirmation; not saved yet.",
        **payload,
    }


def _propose_create_goal(
    engine: AIEngine, args: dict[str, Any], proposals: list[dict[str, Any]]
) -> dict[str, Any]:
    name = str(args.get("name") or "").strip()[:255]
    try:
        target = _proposal_amount(args.get("target_amount"))
        current = _proposal_amount(args.get("current_amount", 0))
    except ValueError as exc:
        return {"error": str(exc)}
    if not name or not math.isfinite(target) or not math.isfinite(current) or round(target, 2) <= 0 or current < 0:
        return {"error": "name, positive target_amount, and non-negative current_amount are required"}

    try:
        deadline = _parse_iso_date(args.get("deadline"), "deadline")
    except ValueError as exc:
        return {"error": str(exc)}

    category = str(args.get("category") or "general").strip()[:100] or "general"
    payload = {
        "name": name,
        "target_amount": round(target, 2),
        "current_amount": round(current, 2),
        "currency": _user_currency(engine.db, engine.user_id),
        "deadline": deadline.isoformat() if deadline else None,
        "category": category,
    }
    proposals.append(
        {
            "id": str(uuid.uuid4()),
            "action_type": "create_goal",
            "title": f"Create Savings Goal: {name}",
            "summary": (
                f"Target {payload['currency']} {target:,.2f} ({category}). "
                f"Already saved {payload['currency']} {current:,.2f}."
                + (f" Due {deadline.isoformat()}." if deadline else "")
            ),
            "payload": payload,
        }
    )
    return {
        "status": "proposed",
        "action_type": "create_goal",
        "message": "Proposal recorded for user confirmation; not saved yet.",
        **payload,
    }


def _propose_create_plan(
    engine: AIEngine, args: dict[str, Any], proposals: list[dict[str, Any]]
) -> dict[str, Any]:
    title = str(args.get("title") or "").strip()[:255]
    category = str(args.get("category") or "").strip().lower()
    if not title or category not in {e.value for e in PlanCategory}:
        return {"error": "title and valid category (income/expense/investment/savings) are required"}
    try:
        amount = _proposal_amount(args.get("amount"))
    except ValueError as exc:
        return {"error": str(exc)}

    today = financial_today(engine.db, engine.user_id)
    try:
        sdate = _parse_iso_date(args.get("start_date"), "start_date") or today
        edate = _parse_iso_date(args.get("end_date"), "end_date")
    except ValueError as exc:
        return {"error": str(exc)}
    if edate is not None and edate < sdate:
        return {"error": "end_date must be on or after start_date"}

    recurrence = str(args.get("recurrence") or "once").strip().lower()
    if recurrence not in {e.value for e in Recurrence}:
        recurrence = "once"
    priority = str(args.get("priority") or "medium").strip().lower()
    if priority not in {e.value for e in Priority}:
        priority = "medium"

    payload = {
        "title": title,
        "category": category,
        "amount": round(amount, 2),
        "currency": _user_currency(engine.db, engine.user_id)[:3],
        "start_date": sdate.isoformat(),
        "end_date": edate.isoformat() if edate else None,
        "recurrence": recurrence,
        "priority": priority,
    }
    proposals.append(
        {
            "id": str(uuid.uuid4()),
            "action_type": "create_plan",
            "title": f"Create Plan: {title}",
            "summary": (
                f"{category.title()} plan of {payload['currency']} {amount:,.2f} "
                f"({recurrence}, {priority} priority), starting {sdate.isoformat()}"
                + (f" and ending {edate.isoformat()}." if edate else ".")
            ),
            "payload": payload,
        }
    )
    return {
        "status": "proposed",
        "action_type": "create_plan",
        "message": "Proposal recorded for user confirmation; not saved yet.",
        **payload,
    }


def _summarize_tool_result(tool_name: str, result: dict[str, Any]) -> str:
    if "error" in result:
        return f"{tool_name}: {result['error']}"
    if tool_name == "get_financial_summary":
        return (
            f"Summary ({result.get('period_days', 90)}d): "
            f"income={result.get('total_income', 0):.2f}, "
            f"expenses={result.get('total_expenses', 0):.2f}"
        )
    if tool_name == "query_financial_data":
        ds = result.get("dataset", "data")
        cnt = result.get("total_count", result.get("count", len(result.get("groups", []))))
        return f"Queried {ds} ({cnt} record(s))"
    if tool_name == "list_user_views":
        return f"Listed {len(result.get('views', []))} view(s)"
    if tool_name == "run_cashflow_forecast":
        return (
            f"Forecast {result.get('months_ahead', 3)}m: "
            f"net={result.get('projected_net_cashflow', 0):.2f}"
        )
    if tool_name.startswith("propose_"):
        return f"Proposed {result.get('action_type', tool_name)}"
    return tool_name


def _execute_agent_tool(
    engine: AIEngine,
    tool_name: str,
    args: dict[str, Any],
    traces: list[dict[str, Any]],
    proposals: list[dict[str, Any]],
) -> dict[str, Any]:
    if not isinstance(args, dict):
        args = {}

    if tool_name == "get_financial_summary":
        result = _tool_get_financial_summary(engine, args)
    elif tool_name == "query_financial_data":
        result = _tool_query_financial_data(engine, args)
    elif tool_name == "list_user_views":
        result = _tool_list_user_views(engine)
    elif tool_name == "run_cashflow_forecast":
        result = _tool_run_cashflow_forecast(engine, args)
    elif tool_name == "propose_create_view":
        result = _propose_create_view(args, proposals)
    elif tool_name == "propose_create_budget":
        result = _propose_create_budget(engine, args, proposals)
    elif tool_name == "propose_create_goal":
        result = _propose_create_goal(engine, args, proposals)
    elif tool_name == "propose_create_plan":
        result = _propose_create_plan(engine, args, proposals)
    else:
        result = {"error": f"Unknown tool {tool_name!r}"}

    traces.append(
        {
            "tool": tool_name,
            "arguments": args,
            "summary": _summarize_tool_result(tool_name, result),
        }
    )
    return result


# ---------------------------------------------------------------------------
# Chat Loop
# ---------------------------------------------------------------------------


def _build_system_prompt(engine: AIEngine, active_view_slug: str | None) -> str:
    currency = _user_currency(engine.db, engine.user_id)
    today = financial_today(engine.db, engine.user_id).isoformat()
    view_line = (
        f"- Active dashboard view slug: {active_view_slug}\n"
        if active_view_slug
        else ""
    )
    return (
        "You are the Aegis Financial Agent, a precise personal-finance assistant.\n"
        f"- Preferred currency: {currency}\n"
        f"- Current financial date: {today}\n"
        f"{view_line}"
        "- Always inspect real user data using tools (`get_financial_summary`, "
        "`query_financial_data`, `list_user_views`, `run_cashflow_forecast`) "
        "before quoting specific numbers.\n"
        "- Clearly distinguish actual historical figures from projected forecasts.\n"
        "- Reply concisely in the user's language (Thai or English).\n"
        "- Never claim a view, budget, savings goal, or plan is already saved; "
        "always use the `propose_*` tools and ask the user to confirm."
    )


def _normalize_chat_messages(messages: list[Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for m in messages:
        role = m.role if hasattr(m, "role") else m["role"]
        content = m.content if hasattr(m, "content") else m["content"]
        out.append({"role": role, "content": content})
    return out


def _serialize_anthropic_block(block: Any) -> dict[str, Any]:
    if hasattr(block, "model_dump"):
        return block.model_dump()
    btype = getattr(block, "type", None)
    if btype == "tool_use":
        return {
            "type": "tool_use",
            "id": getattr(block, "id", ""),
            "name": getattr(block, "name", ""),
            "input": getattr(block, "input", {}) or {},
        }
    return {"type": "text", "text": getattr(block, "text", "")}


def _extract_provider_error_details(exc: Exception) -> tuple[str | None, str | None, str]:
    """Pull structured `(code, message, raw)` from OpenAI/Anthropic SDK exceptions."""
    raw = str(exc)
    code: str | None = getattr(exc, "code", None)
    body = getattr(exc, "body", None)
    msg: str | None = None
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            code = str(err.get("code") or code or "") or None
            if err.get("message"):
                msg = str(err["message"])
        elif body.get("message"):
            msg = str(body["message"])
    if msg is None:
        m_msg = re.search(r"['\"]message['\"]\s*:\s*(['\"])(.*?)\1", raw)
        if m_msg:
            msg = m_msg.group(2)
    if code is None:
        m_code = re.search(r"['\"]code['\"]\s*:\s*(['\"])(.*?)\1", raw)
        if m_code:
            code = m_code.group(2)
    return code, msg, raw


def _is_fatal_provider_error(exc: Exception) -> bool:
    """Return True for non-tool errors where toolless fallback would also fail."""
    status = getattr(exc, "status_code", None)
    code, _, raw = _extract_provider_error_details(exc)
    lower = raw.lower()
    if status in (401, 403, 404, 429):
        return True
    if code in ("model_not_found", "invalid_api_key", "insufficient_quota"):
        return True
    return any(
        tok in lower
        for tok in (
            "model_not_found",
            "does not exist",
            "invalid_api_key",
            "401 unauthorized",
            "authentication",
        )
    )


def _format_provider_error(exc: Exception, provider: str, model: str) -> str:
    """Format a redacted, actionable error message instead of raw SDK dict repr."""
    code, msg, raw = _extract_provider_error_details(exc)
    lower = f"{code or ''} {msg or raw}".lower()
    if (
        code == "model_not_found"
        or "model_not_found" in lower
        or ("model" in lower and ("does not exist" in lower or "not found" in lower))
    ):
        return _redact(
            f"Model '{model}' is not available on {provider}. "
            "Select an available model from the dropdown or reset to the default model."
        )
    if (
        code == "invalid_api_key"
        or "incorrect api key" in lower
        or "authentication" in lower
    ):
        return _redact(
            f"Authentication failed for {provider}. Check your API key in Settings."
        )
    return provider_failure_message(exc)


def _unsupported_tools(exc: Exception) -> bool:
    """Only an explicit tool incompatibility warrants sending fallback context."""
    if _is_fatal_provider_error(exc):
        return False
    code, msg, raw = _extract_provider_error_details(exc)
    text = f"{code or ''} {msg or raw}".lower()
    return ("tool" in text or "function calling" in text) and any(
        reason in text for reason in ("not supported", "does not support", "unsupported", "not available")
    )


def _run_anthropic_loop(
    engine: AIEngine,
    system_prompt: str,
    chat_messages: list[dict[str, str]],
    traces: list[dict[str, Any]],
    proposals: list[dict[str, Any]],
) -> str:
    messages: list[dict[str, Any]] = list(chat_messages)
    last_text = ""

    for _ in range(_MAX_TOOL_ROUNDS):
        try:
            response = engine._anthropic.messages.create(
                model=engine.model,
                max_tokens=2048,
                system=system_prompt,
                messages=messages,
                tools=AGENT_TOOLS,
            )
        except Exception as exc:
            logger.warning("anthropic agent chat failed: {}", provider_failure_message(exc))
            raise HTTPException(
                status_code=502,
                detail={
                    "error": "ai_chat_failed",
                    "message": _format_provider_error(
                        exc, engine.provider, engine.model
                    ),
                },
            ) from exc

        usage = getattr(response, "usage", None)
        engine._record_usage(
            "agent_chat",
            getattr(usage, "input_tokens", 0),
            getattr(usage, "output_tokens", 0),
        )

        blocks = list(getattr(response, "content", None) or [])
        text_parts = [
            getattr(b, "text", "")
            for b in blocks
            if getattr(b, "type", None) == "text" and getattr(b, "text", "")
        ]
        if text_parts:
            last_text = "\n".join(text_parts).strip()

        tool_blocks = [b for b in blocks if getattr(b, "type", None) == "tool_use"]
        if not tool_blocks and getattr(response, "stop_reason", None) != "tool_use":
            return last_text

        if not tool_blocks:
            return last_text

        messages.append(
            {
                "role": "assistant",
                "content": [_serialize_anthropic_block(b) for b in blocks],
            }
        )
        tool_results = []
        for tb in tool_blocks:
            tb_input = getattr(tb, "input", None)
            args = tb_input if isinstance(tb_input, dict) else {}
            res = _execute_agent_tool(
                engine, getattr(tb, "name", ""), args, traces, proposals
            )
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": getattr(tb, "id", ""),
                    "content": json.dumps(res, default=str),
                }
            )
        messages.append({"role": "user", "content": tool_results})

    # Final synthesis turn without tools if all 5 rounds invoked tools
    try:
        response = engine._anthropic.messages.create(
            model=engine.model,
            max_tokens=2048,
            system=system_prompt,
            messages=messages,
        )
        usage = getattr(response, "usage", None)
        engine._record_usage(
            "agent_chat",
            getattr(usage, "input_tokens", 0),
            getattr(usage, "output_tokens", 0),
        )
        blocks = list(getattr(response, "content", None) or [])
        text_parts = [
            getattr(b, "text", "")
            for b in blocks
            if getattr(b, "type", None) == "text" and getattr(b, "text", "")
        ]
        if text_parts:
            return "\n".join(text_parts).strip()
    except Exception:  # pragma: no cover - defensive
        pass
    return last_text or "Completed tool lookups."


def _openai_create_with_token_retry(
    engine: AIEngine,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    max_tokens: int = 2048,
):
    kwarg = _token_limit_kwarg(engine.provider, max_tokens)
    extra: dict[str, Any] = {}
    if tools is not None:
        extra["tools"] = tools
        extra["tool_choice"] = "auto"

    try:
        return engine._openai.chat.completions.create(
            model=engine.model,
            messages=messages,
            **extra,
            **kwarg,
        )
    except Exception as first_exc:
        swapped = _swapped_token_kwarg(first_exc, kwarg, max_tokens)
        if swapped is None:
            raise
        return engine._openai.chat.completions.create(
            model=engine.model,
            messages=messages,
            **extra,
            **swapped,
        )


def _run_openai_loop(
    engine: AIEngine,
    system_prompt: str,
    chat_messages: list[dict[str, str]],
    traces: list[dict[str, Any]],
    proposals: list[dict[str, Any]],
    warnings: list[str],
) -> str:
    openai_tools = _openai_tools_schema()
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        *chat_messages,
    ]
    last_text = ""

    for round_idx in range(_MAX_TOOL_ROUNDS):
        try:
            response = _openai_create_with_token_retry(
                engine, messages, tools=openai_tools, max_tokens=2048
            )
        except Exception as exc:
            if round_idx == 0 and _unsupported_tools(exc):
                # Graceful fallback when the model/endpoint does not support tool calling:
                # pre-fetch live 90d summary + views and inject as context without tools.
                logger.warning(
                    "{} tool-enabled chat failed on first round ({}); falling back to context injection",
                    engine.provider,
                    provider_failure_message(exc),
                )
                summary = _execute_agent_tool(
                    engine, "get_financial_summary", {"days": 90}, traces, proposals
                )
                views = _execute_agent_tool(
                    engine, "list_user_views", {}, traces, proposals
                )
                warnings.append(
                    "Native tool calling was unavailable for this model; "
                    "90-day live financial summary and saved views were injected into context instead."
                )
                injected_system = (
                    system_prompt
                    + "\n\nLive user financial context (actuals):\n"
                    + json.dumps({"summary": summary, "views": views}, default=str)
                )
                fallback_messages = [
                    {"role": "system", "content": injected_system},
                    *chat_messages,
                ]
                try:
                    fb_resp = _openai_create_with_token_retry(
                        engine, fallback_messages, tools=None, max_tokens=2048
                    )
                except Exception as fb_exc:
                    logger.warning(
                        "{} chat fallback failed: {}",
                        engine.provider,
                        provider_failure_message(fb_exc),
                    )
                    raise HTTPException(
                        status_code=502,
                        detail={
                            "error": "ai_chat_failed",
                            "message": _format_provider_error(
                                fb_exc, engine.provider, engine.model
                            ),
                        },
                    ) from fb_exc

                fb_usage = getattr(fb_resp, "usage", None)
                engine._record_usage(
                    "agent_chat",
                    getattr(fb_usage, "prompt_tokens", 0),
                    getattr(fb_usage, "completion_tokens", 0),
                )
                fb_msg = fb_resp.choices[0].message
                return str(getattr(fb_msg, "content", None) or "").strip()

            logger.warning("{} agent chat failed: {}", engine.provider, provider_failure_message(exc))
            raise HTTPException(
                status_code=502,
                detail={
                    "error": "ai_chat_failed",
                    "message": _format_provider_error(
                        exc, engine.provider, engine.model
                    ),
                },
            ) from exc

        usage = getattr(response, "usage", None)
        engine._record_usage(
            "agent_chat",
            getattr(usage, "prompt_tokens", 0),
            getattr(usage, "completion_tokens", 0),
        )

        msg = response.choices[0].message
        content_text = getattr(msg, "content", None)
        if isinstance(content_text, str) and content_text.strip():
            last_text = content_text.strip()

        tool_calls = getattr(msg, "tool_calls", None) or []
        if not tool_calls:
            return str(content_text or "").strip()

        serialized_tcs = []
        parsed_tcs: list[tuple[str, str, dict[str, Any]]] = []
        for idx, tc in enumerate(tool_calls):
            tc_id = getattr(tc, "id", None) or f"call_{round_idx}_{idx}"
            fn_name = tc.function.name
            raw_args = tc.function.arguments
            args_str = (
                raw_args if isinstance(raw_args, str) else json.dumps(raw_args)
            )
            serialized_tcs.append(
                {
                    "id": tc_id,
                    "type": "function",
                    "function": {"name": fn_name, "arguments": args_str},
                }
            )
            if isinstance(raw_args, dict):
                parsed_args = raw_args
            else:
                try:
                    loaded = json.loads(raw_args or "{}")
                    parsed_args = loaded if isinstance(loaded, dict) else {}
                except json.JSONDecodeError:
                    parsed_args = {}
            parsed_tcs.append((tc_id, fn_name, parsed_args))

        messages.append(
            {
                "role": "assistant",
                "content": content_text,
                "tool_calls": serialized_tcs,
            }
        )
        for tc_id, fn_name, parsed_args in parsed_tcs:
            res = _execute_agent_tool(engine, fn_name, parsed_args, traces, proposals)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": json.dumps(res, default=str),
                }
            )

    # Final synthesis turn without tools if all 5 rounds invoked tools
    try:
        final_resp = _openai_create_with_token_retry(
            engine, messages, tools=None, max_tokens=2048
        )
        usage = getattr(final_resp, "usage", None)
        engine._record_usage(
            "agent_chat",
            getattr(usage, "prompt_tokens", 0),
            getattr(usage, "completion_tokens", 0),
        )
        final_msg = final_resp.choices[0].message
        final_text = str(getattr(final_msg, "content", None) or "").strip()
        if final_text:
            return final_text
    except Exception:  # pragma: no cover - defensive
        pass
    return last_text or "Completed tool lookups."


def run_agent_chat(
    engine: AIEngine,
    messages: list[Any],
    active_view_slug: str | None = None,
) -> dict[str, Any]:
    """Run an agentic financial conversation and return reply, traces, and proposals."""
    system_prompt = _build_system_prompt(engine, active_view_slug)
    chat_messages = _normalize_chat_messages(messages)
    traces: list[dict[str, Any]] = []
    proposals: list[dict[str, Any]] = []
    warnings: list[str] = []

    if engine.provider == "anthropic":
        reply = _run_anthropic_loop(
            engine, system_prompt, chat_messages, traces, proposals
        )
    else:
        reply = _run_openai_loop(
            engine, system_prompt, chat_messages, traces, proposals, warnings
        )

    # Sign only the validated proposal returned to the owner. The model
    # never receives the proof in tool results or conversation history.
    for action in proposals:
        seal_proposal(engine.user_id, action)

    return {
        "reply": reply,
        "provider": engine.provider,
        "model": engine.model,
        "tool_traces": traces,
        "proposed_actions": proposals,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Confirmation-Gated Apply Endpoint Service
# ---------------------------------------------------------------------------


_APPLY_SCOPE = "ai:apply:v1"


def _wire_numbers(value):
    # Browser JSON round trips serialize 100.0 as 100. Sign the same value
    # on both sides, without accepting a change of type to a numeric string.
    if isinstance(value, dict):
        return {k: _wire_numbers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_wire_numbers(v) for v in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise HTTPException(422, "Expected a finite number.")
        if value.is_integer():
            return int(value)
    return value


def _proof(owner, action_type, fields, identity, expires):
    message = digest([_APPLY_SCOPE, owner, action_type, fields, identity, expires])
    return hmac.digest(get_settings().jwt_secret_key.encode(), message.encode(), "sha256").hex()


def seal_proposal(owner: str, proposal: dict) -> None:
    """Keep the proof inside payload for existing clients that forward it unchanged."""
    if not owner:
        raise HTTPException(401, "Sign in before confirming a proposal.")
    expires = int(time.time()) + 1800
    identity = proposal["id"]
    fields = _wire_numbers(proposal["payload"])
    signature = _proof(owner, proposal["action_type"], fields, identity, expires)
    proposal["payload"] = {**fields, "_confirmation": f"{identity}.{expires}.{signature}"}


def apply_proposed_action(
    db: Session, user_id: str, action_type: str, payload: dict[str, Any],
) -> dict[str, Any]:
    """Validate owner and immutable contents, then atomically record the result once."""
    fields = _wire_numbers(payload)
    proof = fields.pop("_confirmation", None) if isinstance(fields, dict) else None
    if not isinstance(proof, str) or not re.fullmatch(
        r"[a-f0-9-]{36}\.[0-9]{1,12}\.[a-f0-9]{64}", proof
    ):
        raise HTTPException(422, "Request a new proposal before confirming.")
    identity, timestamp, signature = proof.split(".")
    expected = _proof(user_id, action_type, fields, identity, int(timestamp))
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(409, "The proposal no longer matches. Request a new one.")
    body = {"action_type": action_type, "fields": fields}
    try:
        lock_legacy_owner(db, user_id)
        receipt = _replay(db, user_id, _APPLY_SCOPE, identity, body)
        if receipt is not None:
            db.rollback()  # release the owner lock without a second write
            return receipt
        if int(timestamp) <= time.time():
            raise HTTPException(409, "This proposal has expired. Request a new one.")
        if action_type in ("create_budget", "create_goal") and (
            "currency" in fields and fields["currency"] != _user_currency(db, user_id)
        ):
            raise HTTPException(409, "The ledger currency changed. Request a new proposal.")
        result = _create_resource(db, user_id, action_type, fields)
        _save(db, user_id, _APPLY_SCOPE, identity, body, result)
        db.commit()
    except Exception:
        db.rollback()
        raise
    invalidate_user_all(user_id)
    return result


def _create_resource(
    db: Session,
    user_id: str,
    action_type: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Persist a user-confirmed proposed action strictly scoped to `user_id`."""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="payload must be an object")

    if action_type == "create_view":
        title = str(payload.get("title") or "").strip()[:120]
        raw_slug = str(payload.get("slug") or "").strip().lower()
        slug = _slugify(raw_slug if raw_slug else title) if title or raw_slug else ""
        if not title or not slug or not _SLUG_RE.match(slug):
            raise HTTPException(
                status_code=422,
                detail="create_view requires valid title and slug matching ^[a-z0-9][a-z0-9_-]{0,63}$",
            )
        raw_config = payload.get("config")
        if not isinstance(raw_config, dict):
            raise HTTPException(status_code=422, detail="create_view requires config object")
        try:
            cfg = MoneyViewConfig.model_validate(
                _normalize_generated_view_config(raw_config)
            )
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=f"Invalid view config: {exc}") from exc

        desc_raw = payload.get("description")
        description = str(desc_raw).strip() if desc_raw is not None else None
        if description == "":
            description = None
        view = upsert_view(
            db=db,
            user_id=user_id,
            slug=slug,
            title=title,
            config=cfg,
            description=description,
            is_default=bool(payload.get("is_default", False)),
            create_only=True,
            commit=False,
        )
        return {
            "status": "applied",
            "action_type": "create_view",
            "resource_id": view.id,
            "title": view.title,
            "slug": view.slug,
            "link": f"/views/{view.slug}",
        }

    if action_type == "create_budget":
        name = str(payload.get("name") or "").strip()[:255]
        category = str(payload.get("category") or "").strip()[:100]
        try:
            amount = float(payload.get("amount"))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="Invalid budget amount") from exc
        if not name or not category or not math.isfinite(amount) or round(amount, 2) <= 0:
            raise HTTPException(
                status_code=422,
                detail="create_budget requires name, category, and positive amount",
            )
        today = financial_today(db, user_id)
        default_start, default_end = _month_bounds(today)
        try:
            p_start = _parse_iso_date(payload.get("period_start"), "period_start") or default_start
            p_end = _parse_iso_date(payload.get("period_end"), "period_end") or default_end
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if p_end < p_start:
            raise HTTPException(
                status_code=422, detail="period_end must be on or after period_start"
            )
        budget = Budget(
            user_id=user_id,
            name=name,
            category=category,
            amount=round(amount, 2),
            period_start=p_start,
            period_end=p_end,
        )
        db.add(budget)
        db.flush()
        return {
            "status": "applied",
            "action_type": "create_budget",
            "resource_id": budget.id,
            "title": budget.name,
            "slug": None,
            "link": "/budgets",
        }

    if action_type == "create_goal":
        name = str(payload.get("name") or "").strip()[:255]
        try:
            target = float(payload.get("target_amount"))
            current = float(payload.get("current_amount") or 0)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="Invalid goal amounts") from exc
        if not name or not math.isfinite(target) or not math.isfinite(current) or round(target, 2) <= 0 or current < 0:
            raise HTTPException(
                status_code=422,
                detail="create_goal requires name, positive target_amount, and non-negative current_amount",
            )
        try:
            deadline = _parse_iso_date(payload.get("deadline"), "deadline")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        category = str(payload.get("category") or "general").strip()[:100] or "general"
        goal = SavingsGoal(
            user_id=user_id,
            name=name,
            target_amount=round(target, 2),
            current_amount=round(current, 2),
            deadline=deadline,
            category=category,
        )
        db.add(goal)
        db.flush()
        return {
            "status": "applied",
            "action_type": "create_goal",
            "resource_id": goal.id,
            "title": goal.name,
            "slug": None,
            "link": "/savings",
        }

    if action_type == "create_plan":
        title = str(payload.get("title") or "").strip()[:255]
        cat_raw = str(payload.get("category") or "").strip().lower()
        if not title or cat_raw not in {e.value for e in PlanCategory}:
            raise HTTPException(
                status_code=422,
                detail="create_plan requires title and valid category",
            )
        try:
            amount = float(payload.get("amount"))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="Invalid plan amount") from exc
        if not math.isfinite(amount) or amount < 0:
            raise HTTPException(status_code=422, detail="plan amount must be >= 0")
        today = financial_today(db, user_id)
        try:
            sdate = _parse_iso_date(payload.get("start_date"), "start_date") or today
            edate = _parse_iso_date(payload.get("end_date"), "end_date")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if edate is not None and edate < sdate:
            raise HTTPException(
                status_code=422, detail="end_date must be on or after start_date"
            )
        rec_raw = str(payload.get("recurrence") or "once").strip().lower()
        prio_raw = str(payload.get("priority") or "medium").strip().lower()
        if rec_raw not in {e.value for e in Recurrence}:
            raise HTTPException(status_code=422, detail="Invalid recurrence")
        if prio_raw not in {e.value for e in Priority}:
            raise HTTPException(status_code=422, detail="Invalid priority")
        currency = str(payload.get("currency") or _user_currency(db, user_id)).strip().upper()[:3]
        plan = Plan(
            user_id=user_id,
            title=title,
            category=PlanCategory(cat_raw),
            amount=round(amount, 2),
            currency=currency or "USD",
            start_date=sdate,
            end_date=edate,
            recurrence=Recurrence(rec_raw),
            priority=Priority(prio_raw),
        )
        db.add(plan)
        db.flush()
        return {
            "status": "applied",
            "action_type": "create_plan",
            "resource_id": plan.id,
            "title": plan.title,
            "slug": None,
            "link": "/plans",
        }

    raise HTTPException(
        status_code=422, detail=f"Unsupported action_type {action_type!r}"
    )
