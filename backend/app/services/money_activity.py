"""Owner-scoped financial effects shared by money views and the agent.

Read the same verified postings as reports once an owner has opened the
ledger. Credits against spending remain negative expenses. Opening balances
and internal transfers do not become income or expenses.
"""

from __future__ import annotations

from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session, selectinload

from ..models.budget import Budget
from ..models.plan import Plan, PlanCategory, Recurrence
from ..models.transaction import Transaction
from ..models.user_preferences import DEFAULT_CURRENCY, UserPreferences
from .finance_reads import (
    currency_confirmed,
    cutover_active,
    exact_minor,
    financial_today,
    report,
)


@dataclass(frozen=True, slots=True)
class Movement:
    id: str
    date: date
    type: str
    minor: int
    category: str
    description: str | None
    trip_id: str | None
    tags: tuple[str, ...]
    operation: str

    @property
    def amount(self):
        return self.minor / 100

    def as_dict(self):
        return {
            "id": self.id,
            "date": self.date.isoformat(),
            "type": self.type,
            "amount": self.amount,
            "category": self.category,
            "description": self.description,
            "operation": self.operation,
        }


def order_movements(rows: list[Movement], order: str) -> None:
    """Rows arrive in date, creation time, and ID order from both backends."""
    if order in ("amount_desc", "amount_asc", "total_desc", "total_asc"):
        rows.sort(key=lambda row: row.minor, reverse=order.endswith("_desc"))
    elif order != "date_asc":
        rows.reverse()


class UnreviewedLimits(ValueError):
    """A numeric comparison would silently assume the units of a limit."""


class Activity:
    """One read operation. Its cache never outlives the request or changes owners."""

    def __init__(self, db: Session, owner: str):
        self.db = db
        self.owner = owner
        self.tracked = cutover_active(db, owner)
        self.today = financial_today(db, owner)
        currency = db.query(UserPreferences.currency).filter_by(user_id=owner).scalar()
        self.currency = (
            "THB" if self.tracked else (currency or DEFAULT_CURRENCY).upper()
        )
        self._windows: dict[tuple[date, date], list[Movement]] = {}

    def _load(self, start: date, end: date) -> list[Movement]:
        if self.tracked:
            rows = report(self.db, self.owner, start, end, effects_only=True)[
                "transactions"
            ]
            result = []
            for row in rows:
                for kind in ("income", "expense"):
                    amount = int(row[kind + "_effect_minor"])
                    if amount:
                        result.append(
                            Movement(
                                row["id"],
                                date.fromisoformat(row["occurred_on"]),
                                kind,
                                amount,
                                row["category"] or "uncategorized",
                                row["description"],
                                row["trip_id"],
                                tuple(row.get("tags") or ()),
                                row["operation_kind"],
                            )
                        )
            # The report appends confirmed, non-posting history to the journal.
            # Sort stably, keeping the journal's within-day posting order.
            return sorted(result, key=lambda row: row.date)
        txns = (
            self.db.query(Transaction)
            .filter(
                Transaction.user_id == self.owner,
                Transaction.workspace_id.is_(None),
                Transaction.date >= start,
                Transaction.date <= end,
            )
            .options(selectinload(Transaction.tags))
            .order_by(Transaction.date, Transaction.created_at, Transaction.id)
            .yield_per(500)
        )
        return [
            Movement(
                t.id,
                t.date,
                t.type.value,
                exact_minor(Decimal(str(t.amount))),
                t.category,
                t.description,
                t.trip_id,
                tuple(tag.name for tag in t.tags),
                t.type.value,
            )
            for t in txns
        ]

    def rows(
        self,
        start=None,
        end=None,
        *,
        kind="all",
        categories=None,
        excluded=(),
        tags=(),
        trip_id=None,
    ):
        start, end = start or date.min, min(end or self.today, self.today)
        if start > end:
            return []
        source = next(
            (rows for (a, b), rows in self._windows.items() if a <= start and end <= b),
            None,
        )
        if source is None:
            source = self._load(start, end)
            self._windows[start, end] = source
        wanted = {t.casefold() for t in tags}
        return [
            row
            for row in source
            if start <= row.date <= end
            and (kind == "all" or row.type == kind)
            and (categories is None or row.category.lower() in categories)
            and row.category.lower() not in excluded
            and (not trip_id or row.trip_id == trip_id)
            and (not wanted or any(t.casefold() in wanted for t in row.tags))
        ]

    def spending(self, limits: list[Budget], expenses: list[Movement]):
        """An entry may consume several limits, but is counted once overall."""
        by_category = defaultdict(list)
        for limit in limits:
            if self.tracked and not currency_confirmed(
                self.db, self.owner, "budget", limit
            ):
                raise UnreviewedLimits(
                    "Review the currency of each budget before comparing limits."
                )
            by_category[limit.category].append(limit)
        totals = defaultdict(int)
        covered = 0
        for entry in expenses:
            matched = False
            for limit in by_category[entry.category]:
                if limit.period_start <= entry.date <= limit.period_end and (
                    limit.trip_id is None or limit.trip_id == entry.trip_id
                ):
                    totals[limit.id] += entry.minor
                    matched = True
            if matched:
                covered += entry.minor
        return totals, covered


def occurrences(plan: Plan, month: date) -> int:
    """Count only scheduled days in an inclusive calendar month and plan window."""
    first = month.replace(day=1)
    last = first.replace(day=monthrange(first.year, first.month)[1])
    begin = max(first, plan.start_date)
    end = min(last, plan.end_date or last)
    if begin > end:
        return 0
    if plan.recurrence == Recurrence.once:
        return int(begin <= plan.start_date <= end)
    if plan.recurrence == Recurrence.daily:
        return (end - begin).days + 1
    if plan.recurrence == Recurrence.weekly:
        next_day = begin + timedelta(days=(plan.start_date - begin).days % 7)
        return 0 if next_day > end else (end - next_day).days // 7 + 1
    if plan.recurrence == Recurrence.yearly and first.month != plan.start_date.month:
        return 0
    scheduled = first.replace(day=min(plan.start_date.day, last.day))
    return int(begin <= scheduled <= end)


def month_plan_totals(plans: list[Plan], month: date, currency: str):
    amounts = defaultdict(int)
    for plan in plans:
        if plan.currency.upper() != currency:
            continue  # No FX conversion or implicit currency relabeling.
        times = occurrences(plan, month)
        amounts[plan.category] += times * exact_minor(Decimal(str(plan.amount)))
    return amounts[PlanCategory.income] / 100, amounts[PlanCategory.expense] / 100
