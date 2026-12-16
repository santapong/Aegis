"""Service layer for validating, storing, and rendering MoneyView configs."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

import yaml
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import case, false as sa_false, func as sa_func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..models.budget import Budget
from ..models.debt import Debt
from ..models.investment import Investment
from ..models.money_view import MoneyView
from ..models.plan import Plan, PlanCategory, PlanStatus, Recurrence
from ..models.savings_goal import SavingsGoal
from ..models.tag import Tag
from ..models.transaction import Transaction, TransactionType
from ..models.trip import Trip, TripStatus
from ..models.user_preferences import DEFAULT_CURRENCY, UserPreferences
from ..schemas.money_view import (
    CustomDateRange,
    DateRangePreset,
    MoneyViewConfig,
    MoneyViewResponse,
    WidgetConfig,
    WidgetQuery,
)
from .finance_reads import financial_today, lock_legacy_owner
from .view_presets import default_overview_config, get_preset

_CURRENCY_SYMBOLS: dict[str, str] = {
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "THB": "฿",
    "JPY": "¥",
}

_TRIP_STATUS_COLORS: dict[TripStatus, str] = {
    TripStatus.planned: "#8B5CF6",
    TripStatus.active: "#3B82F6",
    TripStatus.completed: "#10B981",
}

_TRIP_STATUS_PROGRESS: dict[TripStatus, int] = {
    TripStatus.planned: 0,
    TripStatus.active: 50,
    TripStatus.completed: 100,
}


def parse_view_config_text(raw: str, fmt: str = "auto") -> MoneyViewConfig:
    """Parse raw YAML or JSON text into a validated MoneyViewConfig."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("View configuration text must not be empty")

    fmt_norm = (fmt or "auto").lower()
    if fmt_norm not in ("auto", "yaml", "json"):
        raise ValueError(
            f"Unsupported format {fmt!r}; expected 'auto', 'yaml', or 'json'"
        )

    if fmt_norm == "json":
        data = json.loads(raw)
    elif fmt_norm == "auto" and raw.lstrip().startswith("{"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = yaml.safe_load(raw)
    else:
        data = yaml.safe_load(raw)

    if not isinstance(data, dict):
        raise ValueError("View configuration must parse to a mapping/object")

    return MoneyViewConfig.model_validate(data)


def dump_view_config_text(
    config: MoneyViewConfig | dict[str, Any], fmt: str = "yaml"
) -> str:
    """Serialize a MoneyViewConfig (or dict) to formatted YAML or JSON text."""
    normalized = MoneyViewConfig.model_validate(config).model_dump(mode="json")
    fmt_norm = (fmt or "yaml").lower()
    if fmt_norm == "yaml":
        return yaml.safe_dump(normalized, sort_keys=False, allow_unicode=True)
    if fmt_norm == "json":
        return json.dumps(normalized, indent=2, ensure_ascii=False)
    raise ValueError(f"Unsupported format {fmt!r}; expected 'yaml' or 'json'")


def validate_view_input(
    config_dict: dict[str, Any] | None = None,
    raw: str | None = None,
    fmt: str = "auto",
) -> tuple[bool, MoneyViewConfig | None, list[dict[str, str]]]:
    """Validate either a config dict or raw YAML/JSON text, returning structured errors."""
    if raw is None and config_dict is None:
        return (
            False,
            None,
            [{"loc": "input", "message": "Provide either 'config' or 'raw'"}],
        )

    source_loc = "raw" if raw is not None else "config"
    try:
        if raw is not None:
            parsed = parse_view_config_text(raw, fmt=fmt)
        else:
            parsed = MoneyViewConfig.model_validate(config_dict)
        return True, parsed, []
    except ValidationError as exc:
        errors = [
            {
                "loc": ".".join(str(part) for part in err.get("loc", ())) or source_loc,
                "message": err.get("msg", "Invalid configuration"),
            }
            for err in exc.errors()
        ]
        return False, None, errors
    except (yaml.YAMLError, json.JSONDecodeError, ValueError) as exc:
        return False, None, [{"loc": source_loc, "message": str(exc)}]


def ensure_default_view(db: Session, user_id: str) -> MoneyView:
    """Ensure the user has a default MoneyView, promoting or seeding 'overview' if needed."""
    existing_default = (
        db.query(MoneyView)
        .filter(MoneyView.user_id == user_id, MoneyView.is_default.is_(True))
        .first()
    )
    if existing_default is not None:
        return existing_default

    first_view = (
        db.query(MoneyView)
        .filter(MoneyView.user_id == user_id)
        .order_by(MoneyView.created_at.asc(), MoneyView.id.asc())
        .first()
    )
    if first_view is not None:
        first_view.is_default = True
        db.commit()
        db.refresh(first_view)
        return first_view

    cfg = default_overview_config()
    overview_preset = get_preset("overview") or {}
    seeded = MoneyView(
        user_id=user_id,
        slug="overview",
        title=overview_preset.get("title", "Personal Overview"),
        description=overview_preset.get("description"),
        is_default=True,
        schema_version=cfg.schema_version,
        config_json=cfg.model_dump(mode="json"),
    )
    try:
        db.add(seeded)
        db.commit()
        db.refresh(seeded)
        return seeded
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(MoneyView)
            .filter(MoneyView.user_id == user_id, MoneyView.slug == "overview")
            .first()
        )
        if existing is not None:
            return existing
        raise


def upsert_view(
    db: Session,
    user_id: str,
    slug: str,
    title: str,
    config: MoneyViewConfig | dict[str, Any],
    description: str | None = None,
    is_default: bool = False,
    *,
    create_only: bool = False,
    commit: bool = True,
) -> MoneyView:
    """Explicit edits may update a slug. New views must never destroy a saved one."""
    validated = MoneyViewConfig.model_validate(config)
    normalized_json = validated.model_dump(mode="json")

    if create_only:
        lock_legacy_owner(db, user_id)
    view = (
        db.query(MoneyView)
        .filter(MoneyView.user_id == user_id, MoneyView.slug == slug)
        .first()
    )
    if view is not None and create_only:
        raise HTTPException(409, "That view ID is in use. Choose a different ID or edit the saved view.")

    if is_default:
        (
            db.query(MoneyView)
            .filter(
                MoneyView.user_id == user_id,
                MoneyView.slug != slug,
                MoneyView.is_default.is_(True),
            )
            .update({"is_default": False}, synchronize_session=False)
        )

    if view is None:
        view = MoneyView(
            user_id=user_id,
            slug=slug,
            title=title,
            description=description,
            is_default=bool(is_default),
            schema_version=validated.schema_version,
            config_json=normalized_json,
        )
        db.add(view)
    else:
        view.title = title
        view.description = description
        view.is_default = bool(is_default)
        view.schema_version = validated.schema_version
        view.config_json = normalized_json
        view.updated_at = datetime.utcnow()

    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "A saved view changed. Reload and choose a unique ID.") from exc
    if commit:
        db.commit()
        db.refresh(view)
    return view


def delete_view_by_slug(db: Session, user_id: str, slug: str) -> bool:
    """Delete a user's view by slug, preventing deletion of their sole remaining view."""
    view = (
        db.query(MoneyView)
        .filter(MoneyView.user_id == user_id, MoneyView.slug == slug)
        .first()
    )
    if view is None:
        raise ValueError("View not found")

    total = (
        db.query(sa_func.count(MoneyView.id))
        .filter(MoneyView.user_id == user_id)
        .scalar()
        or 0
    )
    if total <= 1:
        raise ValueError("Cannot delete the only remaining view")

    was_default = view.is_default
    db.delete(view)
    db.flush()

    if was_default:
        replacement = (
            db.query(MoneyView)
            .filter(MoneyView.user_id == user_id)
            .order_by(MoneyView.created_at.asc(), MoneyView.id.asc())
            .first()
        )
        if replacement is not None:
            replacement.is_default = True

    db.commit()
    return True


def serialize_view_response(view: MoneyView) -> MoneyViewResponse:
    """Build a MoneyViewResponse including validated config and canonical YAML."""
    cfg = MoneyViewConfig.model_validate(view.config_json)
    return MoneyViewResponse(
        id=view.id,
        slug=view.slug,
        title=view.title,
        description=view.description,
        is_default=view.is_default,
        schema_version=view.schema_version,
        config=cfg,
        yaml=dump_view_config_text(cfg, "yaml"),
        created_at=view.created_at,
        updated_at=view.updated_at,
    )


def _format_value(value: float, currency: str, is_percent: bool = False) -> str:
    if is_percent:
        return f"{value:.1f}%"
    symbol = _CURRENCY_SYMBOLS.get(currency.upper())
    sign = "-" if value < 0 else ""
    abs_val = abs(value)
    if symbol is not None:
        return f"{sign}{symbol}{abs_val:,.2f}"
    return f"{sign}{currency.upper()} {abs_val:,.2f}"


def _resolve_currency(db: Session, user_id: str, config: MoneyViewConfig) -> str:
    if config.global_filters.currency:
        return config.global_filters.currency.strip().upper()
    pref_currency = (
        db.query(UserPreferences.currency)
        .filter(UserPreferences.user_id == user_id)
        .scalar()
    )
    return (pref_currency or DEFAULT_CURRENCY).upper()


def _months_back_start(today: date, months_back: int) -> date:
    m = (today.month - months_back - 1) % 12 + 1
    y = today.year - (1 if today.month - months_back <= 0 else 0)
    return date(y, m, 1)


def _resolve_date_range(
    date_range: DateRangePreset | CustomDateRange, today: date
) -> tuple[date, date, str]:
    if isinstance(date_range, CustomDateRange):
        return (
            date_range.start,
            date_range.end,
            f"{date_range.start.isoformat()}..{date_range.end.isoformat()}",
        )
    if date_range == "7d":
        return today - timedelta(days=7), today, "7d"
    if date_range == "30d":
        return today - timedelta(days=30), today, "30d"
    if date_range == "90d":
        return today - timedelta(days=90), today, "90d"
    if date_range == "6m":
        return _months_back_start(today, 5), today, "6m"
    if date_range == "12m":
        return _months_back_start(today, 11), today, "12m"
    if date_range == "ytd":
        return date(today.year, 1, 1), today, "ytd"
    raise ValueError(f"Unsupported date_range {date_range!r}")


def _previous_period(start_date: date, end_date: date) -> tuple[date, date]:
    span_days = (end_date - start_date).days + 1
    prev_end = start_date - timedelta(days=1)
    prev_start = prev_end - timedelta(days=span_days - 1)
    return prev_start, prev_end


def _effective_filters(
    config: MoneyViewConfig, query: WidgetQuery, today: date
) -> dict[str, Any]:
    gf = config.global_filters
    active_range = query.date_range if query.date_range is not None else gf.date_range
    start_date, end_date, period_label = _resolve_date_range(active_range, today)

    g_cats = [c.strip().lower() for c in gf.categories if c.strip()]
    w_cats = [c.strip().lower() for c in query.categories if c.strip()]
    if g_cats and w_cats:
        g_set = set(g_cats)
        include_cats = [c for c in w_cats if c in g_set]
        has_include_cats = True
    elif w_cats:
        include_cats = w_cats
        has_include_cats = True
    elif g_cats:
        include_cats = g_cats
        has_include_cats = True
    else:
        include_cats = []
        has_include_cats = False

    exclude_cats = [c.strip().lower() for c in gf.exclude_categories if c.strip()]
    tags = [t.strip().lower() for t in gf.tags if t.strip()]
    txn_type = (
        query.transaction_type
        if query.transaction_type != "all"
        else gf.transaction_type
    )

    scope_parts: list[str] = []
    if query.date_range is not None or w_cats or query.transaction_type != "all":
        scope_parts.append("widget")
    else:
        scope_parts.append("global")
    if txn_type != "all":
        scope_parts.append(txn_type)
    if include_cats:
        scope_parts.append(f"categories={','.join(include_cats)}")
    if tags:
        scope_parts.append(f"tags={','.join(tags)}")
    if gf.trip_id:
        scope_parts.append(f"trip={gf.trip_id}")

    return {
        "start_date": start_date,
        "end_date": end_date,
        "period_label": period_label,
        "include_cats": include_cats,
        "has_include_cats": has_include_cats,
        "exclude_cats": exclude_cats,
        "tags": tags,
        "trip_id": gf.trip_id,
        "transaction_type": txn_type,
        "filter_scope": "; ".join(scope_parts),
    }


def _apply_txn_filters(
    stmt,
    user_id: str,
    filters: dict[str, Any],
    start_date: date | None = None,
    end_date: date | None = None,
    txn_type_override: str | None = None,
):
    stmt = stmt.filter(
        (Transaction.user_id == user_id) & Transaction.workspace_id.is_(None)
    )
    if start_date is not None:
        stmt = stmt.filter(Transaction.date >= start_date)
    if end_date is not None:
        stmt = stmt.filter(Transaction.date <= end_date)

    eff_type = (
        txn_type_override
        if txn_type_override is not None
        else filters["transaction_type"]
    )
    if eff_type in ("income", "expense"):
        stmt = stmt.filter(Transaction.type == TransactionType(eff_type))

    if filters["has_include_cats"]:
        if filters["include_cats"]:
            stmt = stmt.filter(
                sa_func.lower(Transaction.category).in_(filters["include_cats"])
            )
        else:
            stmt = stmt.filter(sa_false())

    if filters["exclude_cats"]:
        stmt = stmt.filter(
            sa_func.lower(Transaction.category).notin_(filters["exclude_cats"])
        )

    if filters["tags"]:
        stmt = stmt.filter(
            Transaction.tags.any(sa_func.lower(Tag.name).in_(filters["tags"]))
        )

    if filters["trip_id"]:
        stmt = stmt.filter(Transaction.trip_id == filters["trip_id"])

    return stmt


def _income_expense_totals(
    db: Session,
    user_id: str,
    filters: dict[str, Any],
    start_date: date,
    end_date: date,
) -> tuple[float, float]:
    income_sum = sa_func.coalesce(
        sa_func.sum(
            case(
                (Transaction.type == TransactionType.income, Transaction.amount),
                else_=0,
            )
        ),
        0,
    )
    expense_sum = sa_func.coalesce(
        sa_func.sum(
            case(
                (Transaction.type == TransactionType.expense, Transaction.amount),
                else_=0,
            )
        ),
        0,
    )
    row = _apply_txn_filters(
        db.query(income_sum.label("income"), expense_sum.label("expense")),
        user_id,
        filters,
        start_date=start_date,
        end_date=end_date,
    ).one()
    return float(row.income or 0), float(row.expense or 0)


def _matching_budgets_with_spent(
    db: Session,
    user_id: str,
    filters: dict[str, Any],
    start_date: date,
    end_date: date,
) -> list[tuple[Budget, float, float]]:
    bq = db.query(Budget).filter(
        Budget.user_id == user_id,
        Budget.period_start <= end_date,
        Budget.period_end >= start_date,
    )
    if filters["trip_id"]:
        bq = bq.filter(Budget.trip_id == filters["trip_id"])
    if filters["has_include_cats"]:
        if filters["include_cats"]:
            bq = bq.filter(sa_func.lower(Budget.category).in_(filters["include_cats"]))
        else:
            bq = bq.filter(sa_false())
    if filters["exclude_cats"]:
        bq = bq.filter(sa_func.lower(Budget.category).notin_(filters["exclude_cats"]))

    budgets = bq.order_by(Budget.period_start.desc(), Budget.name.asc()).all()
    if not budgets:
        return []

    min_start = min(b.period_start for b in budgets)
    max_end = max(b.period_end for b in budgets)
    categories_lower = list({b.category.lower() for b in budgets})

    txns = (
        _apply_txn_filters(
            db.query(
                Transaction.category,
                Transaction.date,
                Transaction.amount,
                Transaction.trip_id,
            ),
            user_id,
            filters,
            start_date=min_start,
            end_date=max_end,
            txn_type_override="expense",
        )
        .filter(sa_func.lower(Transaction.category).in_(categories_lower))
        .all()
    )

    out: list[tuple[Budget, float, float]] = []
    for b in budgets:
        b_cat = b.category.lower()
        spent = sum(
            float(t.amount or 0)
            for t in txns
            if t.category.lower() == b_cat
            and (b.trip_id is None or t.trip_id == b.trip_id)
            and b.period_start <= t.date <= b.period_end
        )
        out.append((b, float(b.amount or 0), round(spent, 2)))
    return out


def _category_group_lookup(category_groups: dict[str, list[str]]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for group_name, categories in category_groups.items():
        for cat in categories:
            key = cat.strip().lower()
            if key and key not in lookup:
                lookup[key] = group_name
    return lookup


def _aggregate_category_groups(
    category_totals: list[tuple[str, float]],
    category_groups: dict[str, list[str]],
) -> list[tuple[str, float]]:
    lookup = _category_group_lookup(category_groups)
    grouped: dict[str, float] = {group_name: 0.0 for group_name in category_groups}
    other_total = 0.0
    for cat, amt in category_totals:
        grp = lookup.get((cat or "").strip().lower())
        if grp is not None:
            grouped[grp] += amt
        else:
            other_total += amt
    items = [(grp, round(val, 2)) for grp, val in grouped.items()]
    if other_total > 0:
        items.append(("Other", round(other_total, 2)))
    return items


def _compute_kpi_metric(
    db: Session,
    user_id: str,
    metric: str,
    filters: dict[str, Any],
    start_date: date,
    end_date: date,
) -> float:
    if metric in (
        "total_income",
        "total_expense",
        "net_savings",
        "savings_rate",
        "burn_rate",
    ):
        income, expense = _income_expense_totals(
            db, user_id, filters, start_date, end_date
        )
        if metric == "total_income":
            return round(income, 2)
        if metric == "total_expense":
            return round(expense, 2)
        if metric == "net_savings":
            return round(income - expense, 2)
        if metric == "savings_rate":
            return round((income - expense) / income * 100, 1) if income > 0 else 0.0
        span_days = max((end_date - start_date).days + 1, 1)
        return round(expense / span_days, 2)

    if metric == "budget_remaining":
        budgets = _matching_budgets_with_spent(
            db, user_id, filters, start_date, end_date
        )
        return round(sum(limit - spent for _, limit, spent in budgets), 2)

    if metric == "debt_total":
        total = (
            db.query(sa_func.coalesce(sa_func.sum(Debt.balance), 0))
            .filter(Debt.user_id == user_id)
            .scalar()
        )
        return round(float(total or 0), 2)

    if metric == "savings_total":
        total = (
            db.query(sa_func.coalesce(sa_func.sum(SavingsGoal.current_amount), 0))
            .filter(SavingsGoal.user_id == user_id)
            .scalar()
        )
        return round(float(total or 0), 2)

    return 0.0


def _render_kpi_card(
    db: Session,
    user_id: str,
    widget: WidgetConfig,
    filters: dict[str, Any],
    currency: str,
) -> tuple[str, dict[str, Any]]:
    metric = widget.query.metric or "net_savings"
    start_date = filters["start_date"]
    end_date = filters["end_date"]
    value = _compute_kpi_metric(db, user_id, metric, filters, start_date, end_date)

    prev_val: float | None = None
    delta: float | None = None
    delta_percent: float | None = None
    flow_metrics = {
        "total_income",
        "total_expense",
        "net_savings",
        "savings_rate",
        "burn_rate",
    }
    if widget.query.compare_previous and metric in flow_metrics:
        prev_start, prev_end = _previous_period(start_date, end_date)
        prev_val = _compute_kpi_metric(
            db, user_id, metric, filters, prev_start, prev_end
        )
        delta = round(value - prev_val, 2)
        if prev_val != 0:
            delta_percent = round((value - prev_val) / abs(prev_val) * 100, 1)

    basis = "mixed" if metric == "budget_remaining" else "actual"
    formatted = _format_value(value, currency, is_percent=(metric == "savings_rate"))
    return basis, {
        "metric": metric,
        "value": value,
        "previous_value": prev_val,
        "delta": delta,
        "delta_percent": delta_percent,
        "formatted": formatted,
    }


def _iter_month_starts(start_date: date, end_date: date) -> list[date]:
    months: list[date] = []
    y, m = start_date.year, start_date.month
    while (y, m) <= (end_date.year, end_date.month):
        months.append(date(y, m, 1))
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1
    return months


def _iter_week_starts(start_date: date, end_date: date) -> list[date]:
    curr = start_date - timedelta(days=start_date.weekday())
    end_monday = end_date - timedelta(days=end_date.weekday())
    weeks: list[date] = []
    while curr <= end_monday:
        weeks.append(curr)
        curr += timedelta(days=7)
    return weeks


def _render_bar_chart(
    db: Session,
    user_id: str,
    config: MoneyViewConfig,
    widget: WidgetConfig,
    filters: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    group_by = widget.query.group_by or "category"
    start_date = filters["start_date"]
    end_date = filters["end_date"]
    limit = widget.query.limit

    if group_by == "budget_vs_actual":
        budgets = _matching_budgets_with_spent(
            db, user_id, filters, start_date, end_date
        )
        items = [
            {
                "label": b.name,
                "value": round(spent, 2),
                "budget": round(cap, 2),
                "actual": round(spent, 2),
            }
            for b, cap, spent in budgets[:limit]
        ]
        return "mixed", {"items": items}

    if group_by == "category_group":
        rows = (
            _apply_txn_filters(
                db.query(
                    Transaction.category,
                    sa_func.coalesce(sa_func.sum(Transaction.amount), 0),
                ),
                user_id,
                filters,
                start_date=start_date,
                end_date=end_date,
            )
            .group_by(Transaction.category)
            .all()
        )
        cat_totals = [(cat, float(tot or 0)) for cat, tot in rows]
        grouped = _aggregate_category_groups(cat_totals, config.category_groups)
        items = [{"label": lbl, "value": val} for lbl, val in grouped[:limit]]
        return "actual", {"items": items}

    if group_by == "month":
        rows = (
            _apply_txn_filters(
                db.query(
                    sa_func.extract("year", Transaction.date).label("y"),
                    sa_func.extract("month", Transaction.date).label("m"),
                    sa_func.coalesce(sa_func.sum(Transaction.amount), 0),
                ),
                user_id,
                filters,
                start_date=start_date,
                end_date=end_date,
            )
            .group_by("y", "m")
            .all()
        )
        bucket = {(int(y), int(m)): float(tot or 0) for y, m, tot in rows}
        months = _iter_month_starts(start_date, end_date)[-limit:]
        items = [
            {
                "label": ms.strftime("%b %Y"),
                "value": round(bucket.get((ms.year, ms.month), 0.0), 2),
            }
            for ms in months
        ]
        return "actual", {"items": items}

    if group_by == "week":
        txns = _apply_txn_filters(
            db.query(Transaction.date, Transaction.amount),
            user_id,
            filters,
            start_date=start_date,
            end_date=end_date,
        ).all()
        bucket_wk: dict[date, float] = defaultdict(float)
        for d, amt in txns:
            wk = d - timedelta(days=d.weekday())
            bucket_wk[wk] += float(amt or 0)
        weeks = _iter_week_starts(start_date, end_date)[-limit:]
        items = [
            {"label": wk.isoformat(), "value": round(bucket_wk.get(wk, 0.0), 2)}
            for wk in weeks
        ]
        return "actual", {"items": items}

    if group_by == "tag":
        txns = (
            _apply_txn_filters(
                db.query(Transaction).options(selectinload(Transaction.tags)),
                user_id,
                filters,
                start_date=start_date,
                end_date=end_date,
            )
            .all()
        )
        tag_totals: dict[str, float] = defaultdict(float)
        for t in txns:
            for tag in t.tags:
                tag_totals[tag.name] += float(t.amount or 0)
        sorted_items = sorted(tag_totals.items(), key=lambda kv: kv[1], reverse=True)
        return "actual", {
            "items": [
                {"label": k, "value": round(v, 2)} for k, v in sorted_items[:limit]
            ]
        }

    if group_by == "trip":
        rows = (
            _apply_txn_filters(
                db.query(
                    Trip.title,
                    sa_func.coalesce(sa_func.sum(Transaction.amount), 0),
                ).join(Trip, Transaction.trip_id == Trip.id),
                user_id,
                filters,
                start_date=start_date,
                end_date=end_date,
            )
            .filter(Trip.user_id == user_id)
            .group_by(Trip.id, Trip.title)
            .order_by(sa_func.sum(Transaction.amount).desc())
            .limit(limit)
            .all()
        )
        return "actual", {
            "items": [
                {"label": title, "value": round(float(tot or 0), 2)}
                for title, tot in rows
            ]
        }

    # Default: category
    rows = (
        _apply_txn_filters(
            db.query(
                Transaction.category,
                sa_func.coalesce(sa_func.sum(Transaction.amount), 0),
            ),
            user_id,
            filters,
            start_date=start_date,
            end_date=end_date,
        )
        .group_by(Transaction.category)
        .order_by(sa_func.sum(Transaction.amount).desc())
        .limit(limit)
        .all()
    )
    return "actual", {
        "items": [
            {"label": cat, "value": round(float(tot or 0), 2)} for cat, tot in rows
        ]
    }


def _render_line_area_chart(
    db: Session,
    user_id: str,
    widget: WidgetConfig,
    filters: dict[str, Any],
    today: date,
) -> tuple[str, dict[str, Any]]:
    series = widget.query.series or "income_vs_expense"
    start_date = filters["start_date"]
    end_date = filters["end_date"]

    if series == "forecast_projection":
        curr_inc, curr_exp = _income_expense_totals(
            db, user_id, filters, date(1900, 1, 1), today
        )
        running_balance = curr_inc - curr_exp

        lookback_start = today - timedelta(days=90)
        income_sum = sa_func.coalesce(
            sa_func.sum(
                case(
                    (Transaction.type == TransactionType.income, Transaction.amount),
                    else_=0,
                )
            ),
            0,
        )
        expense_sum = sa_func.coalesce(
            sa_func.sum(
                case(
                    (Transaction.type == TransactionType.expense, Transaction.amount),
                    else_=0,
                )
            ),
            0,
        )
        recent_rows = (
            _apply_txn_filters(
                db.query(
                    sa_func.extract("year", Transaction.date).label("y"),
                    sa_func.extract("month", Transaction.date).label("m"),
                    income_sum.label("income"),
                    expense_sum.label("expense"),
                ),
                user_id,
                filters,
                start_date=lookback_start,
                end_date=today,
            )
            .group_by("y", "m")
            .all()
        )
        months_in_window = max(len(recent_rows), 1)
        avg_income = (
            sum(float(inc or 0) for _, _, inc, _ in recent_rows) / months_in_window
            if recent_rows
            else 0.0
        )
        avg_expense = (
            sum(float(exp or 0) for _, _, _, exp in recent_rows) / months_in_window
            if recent_rows
            else 0.0
        )

        recurring_plans = (
            db.query(Plan)
            .filter(
                Plan.user_id == user_id,
                Plan.recurrence != Recurrence.once,
                Plan.status.in_([PlanStatus.planned, PlanStatus.in_progress]),
            )
            .all()
        )
        for p in recurring_plans:
            if p.recurrence == Recurrence.monthly:
                if p.category == PlanCategory.income:
                    avg_income += float(p.amount or 0) * 0.3
                elif p.category == PlanCategory.expense:
                    avg_expense += float(p.amount or 0) * 0.3

        points: list[dict[str, Any]] = []
        for i in range(1, widget.query.forecast_months + 1):
            m = (today.month + i - 1) % 12 + 1
            y = today.year + (today.month + i - 1) // 12
            period_label = date(y, m, 1).strftime("%b %Y")
            net = avg_income - avg_expense
            running_balance += net
            points.append(
                {
                    "period": period_label,
                    "income": round(avg_income, 2),
                    "expense": round(avg_expense, 2),
                    "net": round(net, 2),
                    "cumulative": round(running_balance, 2),
                }
            )
        return "forecast", {"points": points}

    granularity = widget.query.granularity
    txns = _apply_txn_filters(
        db.query(Transaction.date, Transaction.type, Transaction.amount),
        user_id,
        filters,
        start_date=start_date,
        end_date=end_date,
    ).all()

    buckets: dict[Any, list[float]] = defaultdict(lambda: [0.0, 0.0])
    if granularity == "day":
        for d, ttype, amt in txns:
            idx = 0 if ttype == TransactionType.income else 1
            buckets[d][idx] += float(amt or 0)
        periods: list[tuple[Any, str]] = []
        curr = start_date
        while curr <= end_date:
            periods.append((curr, curr.isoformat()))
            curr += timedelta(days=1)
    elif granularity == "week":
        for d, ttype, amt in txns:
            wk = d - timedelta(days=d.weekday())
            idx = 0 if ttype == TransactionType.income else 1
            buckets[wk][idx] += float(amt or 0)
        periods = [
            (wk, wk.isoformat()) for wk in _iter_week_starts(start_date, end_date)
        ]
    else:
        for d, ttype, amt in txns:
            idx = 0 if ttype == TransactionType.income else 1
            buckets[(d.year, d.month)][idx] += float(amt or 0)
        periods = [
            ((ms.year, ms.month), ms.strftime("%b %Y"))
            for ms in _iter_month_starts(start_date, end_date)
        ]

    running_cum = 0.0
    if series == "cumulative_balance":
        prior_inc, prior_exp = _income_expense_totals(
            db, user_id, filters, date(1900, 1, 1), start_date - timedelta(days=1)
        )
        running_cum = prior_inc - prior_exp

    points = []
    for key, label in periods:
        inc, exp = buckets.get(key, [0.0, 0.0])
        net = inc - exp
        point: dict[str, Any] = {
            "period": label,
            "income": round(inc, 2),
            "expense": round(exp, 2),
            "net": round(net, 2),
        }
        if series == "cumulative_balance":
            running_cum += net
            point["cumulative"] = round(running_cum, 2)
        points.append(point)

    return "actual", {"points": points}


def _render_donut_chart(
    db: Session,
    user_id: str,
    config: MoneyViewConfig,
    widget: WidgetConfig,
    filters: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    group_by = widget.query.group_by or "category"
    start_date = filters["start_date"]
    end_date = filters["end_date"]
    limit = widget.query.limit
    raw_items: list[tuple[str, float]] = []

    if group_by == "category_group":
        rows = (
            _apply_txn_filters(
                db.query(
                    Transaction.category,
                    sa_func.coalesce(sa_func.sum(Transaction.amount), 0),
                ),
                user_id,
                filters,
                start_date=start_date,
                end_date=end_date,
            )
            .group_by(Transaction.category)
            .all()
        )
        raw_items = _aggregate_category_groups(
            [(cat, float(tot or 0)) for cat, tot in rows], config.category_groups
        )[:limit]
    elif group_by == "tag":
        txns = (
            _apply_txn_filters(
                db.query(Transaction).options(selectinload(Transaction.tags)),
                user_id,
                filters,
                start_date=start_date,
                end_date=end_date,
            )
            .all()
        )
        tag_totals: dict[str, float] = defaultdict(float)
        for t in txns:
            for tag in t.tags:
                tag_totals[tag.name] += float(t.amount or 0)
        raw_items = sorted(tag_totals.items(), key=lambda kv: kv[1], reverse=True)[
            :limit
        ]
    elif group_by == "debt":
        debts = (
            db.query(Debt)
            .filter(Debt.user_id == user_id)
            .order_by(Debt.balance.desc())
            .limit(limit)
            .all()
        )
        raw_items = [
            (d.name, round(float(d.balance or 0), 2))
            for d in debts
            if float(d.balance or 0) > 0
        ]
    elif group_by == "investment":
        holdings = (
            db.query(Investment)
            .filter(Investment.user_id == user_id, Investment.units > 0)
            .all()
        )
        raw_items = sorted(
            [
                (
                    h.name,
                    round(float(h.units or 0) * float(h.current_price or 0), 2),
                )
                for h in holdings
                if float(h.units or 0) * float(h.current_price or 0) > 0
            ],
            key=lambda kv: kv[1],
            reverse=True,
        )[:limit]
    else:
        rows = (
            _apply_txn_filters(
                db.query(
                    Transaction.category,
                    sa_func.coalesce(sa_func.sum(Transaction.amount), 0),
                ),
                user_id,
                filters,
                start_date=start_date,
                end_date=end_date,
            )
            .group_by(Transaction.category)
            .order_by(sa_func.sum(Transaction.amount).desc())
            .limit(limit)
            .all()
        )
        raw_items = [(cat, round(float(tot or 0), 2)) for cat, tot in rows]

    total = round(sum(val for _, val in raw_items), 2)
    items = [
        {
            "label": label,
            "value": round(val, 2),
            "share_percent": round(val / total * 100, 1) if total > 0 else 0.0,
        }
        for label, val in raw_items
    ]
    return "actual", {"items": items, "total": total}


def _render_budget_progress(
    db: Session,
    user_id: str,
    widget: WidgetConfig,
    filters: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    budgets = _matching_budgets_with_spent(
        db, user_id, filters, filters["start_date"], filters["end_date"]
    )
    items = []
    for b, cap, spent in budgets[: widget.query.limit]:
        percent = round(spent / cap * 100, 1) if cap > 0 else 0.0
        items.append(
            {
                "id": b.id,
                "name": b.name,
                "category": b.category,
                "limit": round(cap, 2),
                "spent": round(spent, 2),
                "remaining": round(cap - spent, 2),
                "percent": percent,
            }
        )
    return "mixed", {"items": items}


def _render_goal_tracker(
    db: Session,
    user_id: str,
    widget: WidgetConfig,
) -> tuple[str, dict[str, Any]]:
    limit = widget.query.limit
    goals_rows = (
        db.query(SavingsGoal)
        .filter(SavingsGoal.user_id == user_id)
        .order_by(SavingsGoal.created_at.asc())
        .limit(limit)
        .all()
    )
    debts_rows = (
        db.query(Debt)
        .filter(Debt.user_id == user_id)
        .order_by(Debt.balance.desc())
        .limit(limit)
        .all()
    )

    goals = []
    for g in goals_rows:
        target = float(g.target_amount or 0)
        current = float(g.current_amount or 0)
        pct = round(min(current / target * 100, 100.0), 1) if target > 0 else 0.0
        goals.append(
            {
                "id": g.id,
                "name": g.name,
                "category": g.category,
                "target_amount": round(target, 2),
                "current_amount": round(current, 2),
                "remaining": round(max(target - current, 0.0), 2),
                "percent": pct,
                "deadline": g.deadline.isoformat() if g.deadline else None,
                "color": g.color,
                "icon": g.icon,
            }
        )

    debts = []
    for d in debts_rows:
        bal = float(d.balance or 0)
        orig = float(d.original_balance or 0)
        paid_pct = (
            round(min(max(orig - bal, 0.0) / orig * 100, 100.0), 1)
            if orig > 0
            else 0.0
        )
        debts.append(
            {
                "id": d.id,
                "name": d.name,
                "debt_type": d.debt_type.value,
                "balance": round(bal, 2),
                "original_balance": round(orig, 2),
                "paid_percent": paid_pct,
                "interest_rate": float(d.interest_rate or 0),
                "minimum_payment": round(float(d.minimum_payment or 0), 2),
                "due_date": d.due_date.isoformat() if d.due_date else None,
                "color": d.color,
            }
        )

    return "mixed", {"goals": goals, "debts": debts}


def _render_gantt_timeline(
    db: Session,
    user_id: str,
    widget: WidgetConfig,
    filters: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    start_date = filters["start_date"]
    end_date = filters["end_date"]
    has_custom_range = isinstance(widget.query.date_range, CustomDateRange)
    items: list[dict[str, Any]] = []

    if not filters["trip_id"]:
        plans = (
            db.query(Plan)
            .filter(Plan.user_id == user_id)
            .order_by(Plan.start_date.asc())
            .all()
        )
        for p in plans:
            p_end = p.end_date or p.start_date
            if p_end < start_date:
                continue
            if has_custom_range and p.start_date > end_date:
                continue
            items.append(
                {
                    "id": p.id,
                    "title": p.title,
                    "kind": "plan",
                    "start_date": p.start_date.isoformat(),
                    "end_date": p_end.isoformat(),
                    "amount": round(float(p.amount or 0), 2),
                    "progress": int(p.progress or 0),
                    "status": p.status.value,
                    "color": p.color,
                }
            )

    trip_query = db.query(Trip).filter(Trip.user_id == user_id)
    if filters["trip_id"]:
        trip_query = trip_query.filter(Trip.id == filters["trip_id"])
    trips = trip_query.order_by(Trip.start_date.asc()).all()

    trip_ids = [t.id for t in trips if t.total_budget is None]
    trip_spend: dict[str, float] = {}
    if trip_ids:
        spend_rows = (
            db.query(
                Transaction.trip_id,
                sa_func.coalesce(sa_func.sum(Transaction.amount), 0),
            )
            .filter(
                Transaction.user_id == user_id,
                Transaction.workspace_id.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.trip_id.in_(trip_ids),
            )
            .group_by(Transaction.trip_id)
            .all()
        )
        trip_spend = {tid: float(tot or 0) for tid, tot in spend_rows if tid}

    for tr in trips:
        if tr.end_date < start_date:
            continue
        if has_custom_range and tr.start_date > end_date:
            continue
        amount = (
            float(tr.total_budget)
            if tr.total_budget is not None
            else trip_spend.get(tr.id, 0.0)
        )
        items.append(
            {
                "id": tr.id,
                "title": tr.title,
                "kind": "trip",
                "start_date": tr.start_date.isoformat(),
                "end_date": tr.end_date.isoformat(),
                "amount": round(amount, 2),
                "progress": _TRIP_STATUS_PROGRESS.get(tr.status, 0),
                "status": tr.status.value,
                "color": _TRIP_STATUS_COLORS.get(tr.status, "#3B82F6"),
            }
        )

    items.sort(key=lambda item: (item["start_date"], item["end_date"], item["title"]))
    return "planned", {"items": items[: widget.query.limit]}


def _render_transactions_table(
    db: Session,
    user_id: str,
    widget: WidgetConfig,
    filters: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    base_q = _apply_txn_filters(
        db.query(Transaction),
        user_id,
        filters,
        start_date=filters["start_date"],
        end_date=filters["end_date"],
    )
    total_count = int(base_q.count())

    order_map = {
        "date_desc": (Transaction.date.desc(), Transaction.created_at.desc()),
        "date_asc": (Transaction.date.asc(), Transaction.created_at.asc()),
        "amount_desc": (Transaction.amount.desc(), Transaction.date.desc()),
        "amount_asc": (Transaction.amount.asc(), Transaction.date.desc()),
    }
    rows_orm = (
        base_q.order_by(*order_map[widget.query.sort_by])
        .limit(widget.query.limit)
        .all()
    )
    rows = [
        {
            "id": t.id,
            "date": t.date.isoformat(),
            "description": t.description,
            "category": t.category,
            "type": t.type.value,
            "amount": round(float(t.amount or 0), 2),
        }
        for t in rows_orm
    ]
    return "actual", {"rows": rows, "total_count": total_count}


def _render_ai_summary(
    db: Session,
    user_id: str,
    widget: WidgetConfig,
    filters: dict[str, Any],
    currency: str,
) -> tuple[str, dict[str, Any]]:
    start_date = filters["start_date"]
    end_date = filters["end_date"]
    period_label = filters["period_label"]

    income, expense = _income_expense_totals(db, user_id, filters, start_date, end_date)
    net = round(income - expense, 2)
    savings_rate = round((income - expense) / income * 100, 1) if income > 0 else 0.0

    txn_count = int(
        _apply_txn_filters(
            db.query(sa_func.count(Transaction.id)),
            user_id,
            filters,
            start_date=start_date,
            end_date=end_date,
        ).scalar()
        or 0
    )

    top_cats_rows = (
        _apply_txn_filters(
            db.query(
                Transaction.category,
                sa_func.coalesce(sa_func.sum(Transaction.amount), 0),
            ),
            user_id,
            filters,
            start_date=start_date,
            end_date=end_date,
            txn_type_override="expense"
            if filters["transaction_type"] == "all"
            else None,
        )
        .group_by(Transaction.category)
        .order_by(sa_func.sum(Transaction.amount).desc())
        .limit(3)
        .all()
    )
    top_cats = [(cat, round(float(amt or 0), 2)) for cat, amt in top_cats_rows]

    if txn_count == 0:
        headline = f"No matching transactions recorded for {period_label}."
    elif net >= 0:
        headline = (
            f"Net savings of {_format_value(net, currency)} "
            f"({savings_rate:.1f}% savings rate) across {txn_count} transactions."
        )
    else:
        headline = (
            f"Net deficit of {_format_value(abs(net), currency)} "
            f"across {txn_count} transactions in {period_label}."
        )

    bullets = [
        (
            f"Income totaled {_format_value(income, currency)} against "
            f"{_format_value(expense, currency)} in expenses."
        )
    ]
    if top_cats:
        top_desc = ", ".join(
            f"{cat} ({_format_value(amt, currency)})" for cat, amt in top_cats
        )
        bullets.append(f"Top categories: {top_desc}.")
        if expense > 0:
            top_share = round(top_cats[0][1] / expense * 100, 1)
            bullets.append(
                f"Largest category '{top_cats[0][0]}' represents {top_share:.1f}% of expenses."
            )
    if widget.query.prompt_focus:
        bullets.append(f"Focus applied: {widget.query.prompt_focus}.")

    return "actual", {
        "headline": headline,
        "bullets": bullets,
        "stats": {
            "total_income": round(income, 2),
            "total_expense": round(expense, 2),
            "net_savings": net,
            "savings_rate": savings_rate,
            "transaction_count": txn_count,
            "top_categories": [
                {"category": cat, "amount": amt} for cat, amt in top_cats
            ],
        },
        "source": "deterministic_summary",
    }


def render_view_config(
    db: Session, user_id: str, config: MoneyViewConfig
) -> dict[str, Any]:
    """Render every widget in a MoneyViewConfig against the user's live DB data."""
    today = financial_today(db, user_id)
    currency = _resolve_currency(db, user_id, config)
    global_start, global_end, global_label = _resolve_date_range(
        config.global_filters.date_range, today
    )

    date_range_meta: dict[str, str] = {
        "start": global_start.isoformat(),
        "end": global_end.isoformat(),
    }
    if not isinstance(config.global_filters.date_range, CustomDateRange):
        date_range_meta["preset"] = global_label

    rendered_widgets: list[dict[str, Any]] = []
    for widget in config.widgets:
        filters = _effective_filters(config, widget.query, today)
        wtype = widget.type

        if wtype == "kpi_card":
            basis, data = _render_kpi_card(db, user_id, widget, filters, currency)
        elif wtype == "bar_chart":
            basis, data = _render_bar_chart(db, user_id, config, widget, filters)
        elif wtype == "line_area_chart":
            basis, data = _render_line_area_chart(db, user_id, widget, filters, today)
        elif wtype == "donut_chart":
            basis, data = _render_donut_chart(db, user_id, config, widget, filters)
        elif wtype == "budget_progress":
            basis, data = _render_budget_progress(db, user_id, widget, filters)
        elif wtype == "goal_tracker":
            basis, data = _render_goal_tracker(db, user_id, widget)
        elif wtype == "gantt_timeline":
            basis, data = _render_gantt_timeline(db, user_id, widget, filters)
        elif wtype == "transactions_table":
            basis, data = _render_transactions_table(db, user_id, widget, filters)
        elif wtype == "ai_summary":
            basis, data = _render_ai_summary(db, user_id, widget, filters, currency)
        else:  # pragma: no cover - guarded by WidgetType Literal
            raise ValueError(f"Unsupported widget type {wtype!r}")

        rendered_widgets.append(
            {
                "id": widget.id,
                "title": widget.title,
                "subtitle": widget.subtitle,
                "type": widget.type,
                "span": widget.span,
                "basis": basis,
                "period": filters["period_label"],
                "currency": currency,
                "filter_scope": filters["filter_scope"],
                "data": data,
            }
        )

    return {
        "schema_version": config.schema_version,
        "currency": currency,
        "date_range": date_range_meta,
        "widgets": rendered_widgets,
    }
