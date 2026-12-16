"""Aegis Financial Agent — read-only financial queries, forecasting, and
confirmation-gated write proposals across all 8 AI providers."""
from __future__ import annotations

import hmac
import json
import math
import time
import re
import uuid
from collections import defaultdict
from datetime import date, timedelta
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
from ..models.transaction import Transaction, TransactionType
from ..models.user_preferences import DEFAULT_CURRENCY, UserPreferences
from ..schemas.money_view import MoneyViewConfig
from .ai_engine import (
    AIEngine,
    _normalize_generated_view_config,
    _redact,
    _swapped_token_kwarg,
    _token_limit_kwarg,
)
from .finance_reads import financial_today, lock_legacy_owner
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
            "Propose creating or updating a MoneyView dashboard for the user to "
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
    stmt = db.query(Transaction).filter(
        (Transaction.user_id == user_id) & Transaction.workspace_id.is_(None)
    )

    date_from = _parse_iso_date(args.get("date_from"), "date_from")
    date_to = _parse_iso_date(args.get("date_to"), "date_to")
    if date_from is not None:
        stmt = stmt.filter(Transaction.date >= date_from)
    if date_to is not None:
        stmt = stmt.filter(Transaction.date <= date_to)

    txn_type = args.get("transaction_type")
    if txn_type in ("income", "expense"):
        stmt = stmt.filter(Transaction.type == TransactionType(txn_type))

    categories = args.get("categories")
    if isinstance(categories, list) and categories:
        clean_cats = [str(c).strip().lower() for c in categories if str(c).strip()]
        if clean_cats:
            stmt = stmt.filter(sa_func.lower(Transaction.category).in_(clean_cats))

    search = str(args.get("search") or "").strip()
    if search:
        pattern = f"%{search}%"
        stmt = stmt.filter(
            or_(
                Transaction.description.ilike(pattern),
                Transaction.category.ilike(pattern),
            )
        )

    if args.get("min_amount") is not None:
        stmt = stmt.filter(Transaction.amount >= float(args["min_amount"]))
    if args.get("max_amount") is not None:
        stmt = stmt.filter(Transaction.amount <= float(args["max_amount"]))

    sort_by = args.get("sort_by") or (
        "date_desc" if mode == "rows" else "total_desc"
    )

    if mode == "rows":
        total_count = int(stmt.count())
        total_amount = float(
            stmt.with_entities(
                sa_func.coalesce(sa_func.sum(Transaction.amount), 0)
            ).scalar()
            or 0
        )
        if sort_by in ("amount_desc", "total_desc"):
            ordered = stmt.order_by(Transaction.amount.desc(), Transaction.date.desc())
        elif sort_by == "total_asc":
            ordered = stmt.order_by(Transaction.amount.asc(), Transaction.date.desc())
        else:
            ordered = stmt.order_by(
                Transaction.date.desc(), Transaction.created_at.desc()
            )
        rows = [
            {
                "id": t.id,
                "date": t.date.isoformat(),
                "type": t.type.value,
                "category": t.category,
                "amount": round(float(t.amount or 0), 2),
                "description": t.description,
            }
            for t in ordered.limit(limit).all()
        ]
        return {
            "dataset": "transactions",
            "mode": "rows",
            "basis": "actual",
            "total_count": total_count,
            "total_amount": round(total_amount, 2),
            "rows": rows,
        }

    group_by = args.get("group_by") or "category"
    buckets: list[dict[str, Any]] = []

    if group_by == "month":
        grouped_rows = (
            stmt.with_entities(
                sa_func.extract("year", Transaction.date).label("y"),
                sa_func.extract("month", Transaction.date).label("m"),
                sa_func.coalesce(sa_func.sum(Transaction.amount), 0).label("total"),
                sa_func.count(Transaction.id).label("cnt"),
            )
            .group_by("y", "m")
            .all()
        )
        for y, m, tot, cnt in grouped_rows:
            buckets.append(
                {
                    "group": f"{int(y):04d}-{int(m):02d}",
                    "total": round(float(tot or 0), 2),
                    "count": int(cnt or 0),
                }
            )
    elif group_by == "week":
        week_totals: dict[date, list[float | int]] = defaultdict(lambda: [0.0, 0])
        for d, amt in stmt.with_entities(Transaction.date, Transaction.amount).all():
            wk = d - timedelta(days=d.weekday())
            week_totals[wk][0] = float(week_totals[wk][0]) + float(amt or 0)
            week_totals[wk][1] = int(week_totals[wk][1]) + 1
        for wk, (tot, cnt) in week_totals.items():
            buckets.append(
                {
                    "group": wk.isoformat(),
                    "total": round(float(tot), 2),
                    "count": int(cnt),
                }
            )
    elif group_by == "type":
        grouped_rows = (
            stmt.with_entities(
                Transaction.type,
                sa_func.coalesce(sa_func.sum(Transaction.amount), 0),
                sa_func.count(Transaction.id),
            )
            .group_by(Transaction.type)
            .all()
        )
        for ttype, tot, cnt in grouped_rows:
            buckets.append(
                {
                    "group": ttype.value if hasattr(ttype, "value") else str(ttype),
                    "total": round(float(tot or 0), 2),
                    "count": int(cnt or 0),
                }
            )
    else:
        grouped_rows = (
            stmt.with_entities(
                Transaction.category,
                sa_func.coalesce(sa_func.sum(Transaction.amount), 0),
                sa_func.count(Transaction.id),
            )
            .group_by(Transaction.category)
            .all()
        )
        for cat, tot, cnt in grouped_rows:
            buckets.append(
                {
                    "group": cat,
                    "total": round(float(tot or 0), 2),
                    "count": int(cnt or 0),
                }
            )

    if sort_by == "total_asc":
        buckets.sort(key=lambda b: (b["total"], b["group"]))
    elif sort_by == "count_desc":
        buckets.sort(key=lambda b: (-b["count"], -b["total"]))
    elif sort_by == "date_desc" and group_by in ("month", "week"):
        buckets.sort(key=lambda b: b["group"], reverse=True)
    else:
        buckets.sort(key=lambda b: (-b["total"], -b["count"]))

    total_amount = round(sum(b["total"] for b in buckets), 2)
    total_count = sum(b["count"] for b in buckets)
    return {
        "dataset": "transactions",
        "mode": "aggregate",
        "group_by": group_by,
        "basis": "actual",
        "total_amount": total_amount,
        "total_count": total_count,
        "groups": buckets[:limit],
    }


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
    rows: list[dict[str, Any]] = []
    if budgets:
        min_start = min(b.period_start for b in budgets)
        max_end = max(b.period_end for b in budgets)
        cats_lower = list({b.category.lower() for b in budgets})
        txns = (
            db.query(
                Transaction.category,
                Transaction.date,
                Transaction.amount,
                Transaction.trip_id,
            )
            .filter(
                (Transaction.user_id == user_id) & Transaction.workspace_id.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date >= min_start,
                Transaction.date <= max_end,
                sa_func.lower(Transaction.category).in_(cats_lower),
            )
            .all()
        )
        for b in budgets:
            b_cat = b.category.lower()
            spent = sum(
                float(t.amount or 0)
                for t in txns
                if t.category.lower() == b_cat
                and (b.trip_id is None or t.trip_id == b.trip_id)
                and b.period_start <= t.date <= b.period_end
            )
            limit_amt = float(b.amount or 0)
            rows.append(
                {
                    "id": b.id,
                    "name": b.name,
                    "category": b.category,
                    "amount": round(limit_amt, 2),
                    "spent": round(spent, 2),
                    "remaining": round(limit_amt - spent, 2),
                    "period_start": b.period_start.isoformat(),
                    "period_end": b.period_end.isoformat(),
                }
            )

    if mode == "rows":
        return {
            "dataset": "budgets",
            "mode": "rows",
            "basis": "mixed",
            "total_count": len(rows),
            "rows": rows[:limit],
        }
    total_budgeted = round(sum(r["amount"] for r in rows), 2)
    total_spent = round(sum(r["spent"] for r in rows), 2)
    return {
        "dataset": "budgets",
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
    grouped: dict[str, dict[str, Any]] = {}
    for r in rows:
        k = r[group_key]
        entry = grouped.setdefault(k, {"group": k, "total": 0.0, "count": 0})
        entry["total"] = round(entry["total"] + r["amount"], 2)
        entry["count"] += 1
    groups = sorted(grouped.values(), key=lambda g: -g["total"])[:limit]
    return {
        "dataset": "plans",
        "mode": "aggregate",
        "group_by": group_key,
        "basis": "planned",
        "count": len(rows),
        "total_amount": round(sum(r["amount"] for r in rows), 2),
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
    total_cost = round(sum(r["cost_basis"] for r in rows), 2)
    total_mkt = round(sum(r["market_value"] for r in rows), 2)
    return {
        "dataset": "investments",
        "mode": "aggregate",
        "basis": "actual",
        "count": len(rows),
        "total_cost_basis": total_cost,
        "total_market_value": total_mkt,
        "unrealized_gain": round(total_mkt - total_cost, 2),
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
    except ValueError as exc:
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


def _monthly_plan_factor(recurrence: Recurrence) -> float:
    return {
        Recurrence.daily: 30.0,
        Recurrence.weekly: 4.33,
        Recurrence.monthly: 1.0,
        Recurrence.yearly: 1.0 / 12.0,
    }.get(recurrence, 0.0)


def _tool_run_cashflow_forecast(engine: AIEngine, args: dict[str, Any]) -> dict[str, Any]:
    months_ahead = _clamp_int(args.get("months_ahead"), 3, 1, 24)
    ctx = engine._gather_context(days=180)
    hist_monthly_income = float(ctx.get("total_income", 0.0)) / 6.0
    hist_monthly_expenses = float(ctx.get("total_expenses", 0.0)) / 6.0

    planned_monthly_income = 0.0
    planned_monthly_expenses = 0.0
    once_items: list[tuple[PlanCategory, date, float]] = []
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
        for p in plans:
            amt = float(p.amount or 0)
            if p.recurrence == Recurrence.once:
                once_items.append((p.category, p.start_date, amt))
                continue
            factor = _monthly_plan_factor(p.recurrence)
            if p.category == PlanCategory.income:
                planned_monthly_income += amt * factor
            elif p.category == PlanCategory.expense:
                planned_monthly_expenses += amt * factor

        debts = engine.db.query(Debt).filter(Debt.user_id == engine.user_id).all()
        debt_minimum_monthly = sum(
            float(d.minimum_payment or 0)
            for d in debts
            if float(d.balance or 0) > 0
        )

    monthly_proj_income = hist_monthly_income + planned_monthly_income
    monthly_proj_expenses = (
        hist_monthly_expenses + planned_monthly_expenses + debt_minimum_monthly
    )

    projection: list[dict[str, Any]] = []
    cumulative_net = 0.0
    total_income = 0.0
    total_expenses = 0.0

    for idx in range(1, months_ahead + 1):
        target_month_num = (today.month - 1 + idx) % 12 + 1
        target_year = today.year + (today.month - 1 + idx) // 12
        m_inc = monthly_proj_income
        m_exp = monthly_proj_expenses
        for cat, sdate, amt in once_items:
            if sdate.year == target_year and sdate.month == target_month_num:
                if cat == PlanCategory.income:
                    m_inc += amt
                elif cat == PlanCategory.expense:
                    m_exp += amt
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
        "currency": _user_currency(engine.db, engine.user_id),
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

    is_default = bool(args.get("is_default", False))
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


def _propose_create_budget(
    engine: AIEngine, args: dict[str, Any], proposals: list[dict[str, Any]]
) -> dict[str, Any]:
    name = str(args.get("name") or "").strip()[:255]
    category = str(args.get("category") or "").strip()[:100]
    try:
        amount = float(args.get("amount"))
    except (TypeError, ValueError):
        return {"error": "amount must be a positive number"}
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
        "period_start": p_start.isoformat(),
        "period_end": p_end.isoformat(),
    }
    proposals.append(
        {
            "id": str(uuid.uuid4()),
            "action_type": "create_budget",
            "title": f"Create Budget: {name}",
            "summary": (
                f"{category} budget of {amount:,.2f} "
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
    args: dict[str, Any], proposals: list[dict[str, Any]]
) -> dict[str, Any]:
    name = str(args.get("name") or "").strip()[:255]
    try:
        target = float(args.get("target_amount"))
    except (TypeError, ValueError):
        return {"error": "target_amount must be a positive number"}
    try:
        current = float(args.get("current_amount") or 0)
    except (TypeError, ValueError):
        return {"error": "current_amount must be a number"}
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
        "deadline": deadline.isoformat() if deadline else None,
        "category": category,
    }
    proposals.append(
        {
            "id": str(uuid.uuid4()),
            "action_type": "create_goal",
            "title": f"Create Savings Goal: {name}",
            "summary": f"Target {target:,.2f} ({category}).",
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
        amount = float(args.get("amount"))
    except (TypeError, ValueError):
        return {"error": "amount must be a non-negative number"}
    if not math.isfinite(amount) or amount < 0:
        return {"error": "amount must be >= 0"}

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
                f"{category.title()} plan '{title}' of {amount:,.2f} "
                f"({recurrence}, starting {sdate.isoformat()})."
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
        result = _propose_create_goal(args, proposals)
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
    clean = msg or raw
    return _redact(clean)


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
            logger.warning("anthropic agent chat failed: {}", _redact(str(exc)))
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
            if round_idx == 0 and not _is_fatal_provider_error(exc):
                # Graceful fallback when the model/endpoint does not support tool calling:
                # pre-fetch live 90d summary + views and inject as context without tools.
                logger.warning(
                    "{} tool-enabled chat failed on first round ({}); falling back to context injection",
                    engine.provider,
                    _redact(str(exc)),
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
                        _redact(str(fb_exc)),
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

            logger.warning("{} agent chat failed: {}", engine.provider, _redact(str(exc)))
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
