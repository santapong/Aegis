from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import func as sa_func, or_
from datetime import date, timedelta
import csv
import io

from ..database import get_db
from ..models.transaction import Transaction, TransactionType
from ..models.tag import Tag
from ..models.trip import Trip
from ..models.user import User
from ..schemas.transaction import (
    TransactionCreate, TransactionUpdate, TransactionResponse, TransactionSummary,
    RecurringTransactionSummary,
    TagCreate, TagUpdate, TagResponse,
    ImportPreviewResponse, ImportPreviewRow, ImportConfirmRequest, ImportResultResponse,
    UpcomingOccurrence, UpcomingOccurrencesResponse,
)
from ..schemas.dashboard import AnomalyItem, AnomaliesResponse
from ..services.notification_service import evaluate_budget_thresholds
from ..services.recurrence import expand_occurrences, monthly_equivalent
from ..services.transaction_scope import claim_transaction
from ..services.finance_reads import guard_legacy_writer, guard_legacy_transaction_dto, cutover_active, report, lock_legacy_owner
from ..auth import get_current_user
from ..cache import invalidate_user_all

# Mutation handlers below call ``invalidate_user_all`` to flush every
# cached read scoped to the current user. New cached endpoints register
# their scope in ``backend/app/cache.py:_GLOBAL_USER_SCOPES`` once and
# are automatically invalidated here — no per-router scope list to
# keep in sync. Over-invalidation is cheap (TTL is 60s anyway); a
# missing scope means stale reads, so we err on the side of flushing
# everything.

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


def _validate_trip_ownership(db: Session, trip_id: str | None, user_id: str) -> None:
    """Reject trip_id values that don't belong to the caller, preventing
    cross-user trip linkage."""
    if not trip_id:
        return
    exists = (
        db.query(Trip.id)
        .filter(Trip.id == trip_id, Trip.user_id == user_id)
        .first()
    )
    if not exists:
        raise HTTPException(status_code=404, detail="Trip not found")


@router.post("/", response_model=TransactionResponse, status_code=201)
def create_transaction(txn: TransactionCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    guard_legacy_writer(db, current_user.id)
    _validate_trip_ownership(db, txn.trip_id, current_user.id)
    tag_ids = txn.tag_ids
    data = txn.model_dump(exclude={"tag_ids"})
    db_txn = Transaction(**data, user_id=current_user.id)

    if tag_ids:
        tags = db.query(Tag).filter(Tag.id.in_(tag_ids), Tag.user_id == current_user.id).all()
        db_txn.tags = tags

    db.add(db_txn)
    db.commit()
    db.refresh(db_txn)
    evaluate_budget_thresholds(db, user_id=current_user.id, transaction=db_txn)
    invalidate_user_all(current_user.id)
    return db_txn


@router.put("/{txn_id}", response_model=TransactionResponse)
def update_transaction(
    txn_id: str,
    update: TransactionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lock_legacy_owner(db, current_user.id)
    db_txn = claim_transaction(db, current_user.id, txn_id, legacy_only=True)
    if not db_txn:
        raise HTTPException(status_code=404, detail="Transaction not found")

    data = update.model_dump(exclude_unset=True)
    if "trip_id" in data:
        _validate_trip_ownership(db, data["trip_id"], current_user.id)
    tag_ids = data.pop("tag_ids", None)
    for key, val in data.items():
        setattr(db_txn, key, val)
    if tag_ids is not None:
        db_txn.tags = (
            db.query(Tag).filter(Tag.id.in_(tag_ids), Tag.user_id == current_user.id).all()
            if tag_ids else []
        )

    db.commit()
    db.refresh(db_txn)
    evaluate_budget_thresholds(db, user_id=current_user.id, transaction=db_txn)
    invalidate_user_all(current_user.id)
    return db_txn


@router.get("/", response_model=list[TransactionResponse])
def list_transactions(
    type: TransactionType | None = None,
    category: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    tags: str | None = Query(default=None, description="Comma-separated tag names"),
    q: str | None = Query(default=None, description="Free-text search over description + category"),
    limit: int = Query(default=100, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    recurring_only: bool = False,
):
    guard_legacy_transaction_dto(db, current_user.id)
    # selectinload pre-fetches the many-to-many `tags` collection in one
    # extra query instead of N (one per row at serialize time). At
    # limit=500 this drops up to 500 SQL roundtrips per page load.
    query = (
        db.query(Transaction)
        .options(selectinload(Transaction.tags))
        .filter((Transaction.user_id == current_user.id) & Transaction.workspace_id.is_(None))
    )
    if type:
        query = query.filter(Transaction.type == type)
    if category:
        query = query.filter(Transaction.category == category)
    if start_date:
        query = query.filter(Transaction.date >= start_date)
    if end_date:
        query = query.filter(Transaction.date <= end_date)
    if recurring_only:
        query = query.filter(Transaction.is_recurring.is_(True))
    if tags:
        tag_names = [t.strip() for t in tags.split(",")]
        query = query.filter(Transaction.tags.any(Tag.name.in_(tag_names)))
    if q:
        needle = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Transaction.description.ilike(needle),
                Transaction.category.ilike(needle),
            )
        )
    # Imports can create many entries on one day with identical timestamps.
    return query.order_by(
        Transaction.date.desc(), Transaction.created_at.desc(), Transaction.id.desc()
    ).offset(offset).limit(limit).all()


@router.get("/summary", response_model=TransactionSummary)
def transaction_summary(
    start_date: date | None = None,
    end_date: date | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    expense_categories_only: bool = False,
):
    if cutover_active(db, current_user.id):
        result = report(db, current_user.id, start_date, end_date)
        return TransactionSummary(total_income=int(result["income_minor"]) / 100, total_expenses=int(result["expense_minor"]) / 100,
                                  net=int(result["net_movement_minor"]) / 100,
                                  by_category={k: int(v) / 100 for k, v in result["expense_by_category_minor"].items()}, count=len(result["transactions"]))
    # SQL-side aggregation — replaces a full-window .all() + three
    # Python passes (income / expense / by-category). At 100k rows this
    # is the difference between ~80 ms with a heap fetch and ~3 ms with
    # the (user_id, date) composite index.
    base_filters = [(Transaction.user_id == current_user.id) & Transaction.workspace_id.is_(None)]
    if start_date:
        base_filters.append(Transaction.date >= start_date)
    if end_date:
        base_filters.append(Transaction.date <= end_date)

    # One query: totals per (type, category). 1 row per (type, category)
    # pair — typically 4–30 rows even for heavy users.
    rows = (
        db.query(
            Transaction.type,
            Transaction.category,
            sa_func.coalesce(sa_func.sum(Transaction.amount), 0).label("total"),
            sa_func.count(Transaction.id).label("cnt"),
        )
        .filter(*base_filters)
        .group_by(Transaction.type, Transaction.category)
        .all()
    )

    total_income = 0.0
    total_expenses = 0.0
    by_category: dict[str, float] = {}
    count = 0
    for txn_type, category, total, cnt in rows:
        total_f = float(total or 0)
        count += int(cnt or 0)
        if txn_type == TransactionType.income:
            total_income += total_f
        else:
            total_expenses += total_f
        # Retain the original combined breakdown for existing API clients.
        if not expense_categories_only or txn_type == TransactionType.expense:
            by_category[category] = by_category.get(category, 0) + total_f

    return TransactionSummary(
        total_income=total_income,
        total_expenses=total_expenses,
        net=total_income - total_expenses,
        by_category=by_category,
        count=count,
    )


@router.get("/recurring", response_model=RecurringTransactionSummary)
def get_recurring_transactions(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    recurring = (
        db.query(Transaction)
        .options(selectinload(Transaction.tags))
        .filter((Transaction.user_id == current_user.id) & Transaction.workspace_id.is_(None), Transaction.is_recurring.is_(True))
        .order_by(Transaction.next_due_date.asc())
        .all()
    )

    recurring_income = 0.0
    recurring_expenses = 0.0
    for t in recurring:
        amount = monthly_equivalent(t)
        if t.type == TransactionType.income:
            recurring_income += amount
        else:
            recurring_expenses += amount

    return RecurringTransactionSummary(
        total_monthly_recurring=round(recurring_expenses, 2),
        recurring_income=round(recurring_income, 2),
        recurring_expenses=round(recurring_expenses, 2),
        subscriptions=recurring,
    )


@router.get("/upcoming", response_model=UpcomingOccurrencesResponse)
def upcoming_occurrences(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Materialize the next `days` of recurring occurrences without writing rows."""
    recurring = (
        db.query(Transaction)
        .options(selectinload(Transaction.tags))
        .filter((Transaction.user_id == current_user.id) & Transaction.workspace_id.is_(None), Transaction.is_recurring.is_(True))
        .all()
    )
    today = date.today()
    end = today + timedelta(days=days)
    items: list[UpcomingOccurrence] = []
    for tx in recurring:
        for occ_date in expand_occurrences(tx, today, end):
            items.append(
                UpcomingOccurrence(
                    transaction_id=tx.id,
                    date=occ_date,
                    amount=float(tx.amount),
                    type=tx.type,
                    category=tx.category,
                    description=tx.description,
                )
            )
    items.sort(key=lambda x: x.date)
    return UpcomingOccurrencesResponse(occurrences=items, window_days=days)


@router.get("/anomalies", response_model=AnomaliesResponse)
def detect_anomalies(
    days: int = Query(default=90, ge=7, le=365),
    threshold: float = Query(default=2.0, ge=1.5),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    today = date.today()
    start = today - timedelta(days=days)

    # Two-step: SQL gives us per-category averages (one row per
    # category, ≤ 30 rows for a normal user), then we fetch ONLY the
    # individual rows that exceed `avg * threshold` for their category.
    # Previously this loaded every expense in the window (up to 100k
    # for a power user) and computed both passes in Python.
    base_filters = [
        (Transaction.user_id == current_user.id) & Transaction.workspace_id.is_(None),
        Transaction.type == TransactionType.expense,
        Transaction.date >= start,
    ]
    cat_rows = (
        db.query(
            Transaction.category,
            sa_func.avg(Transaction.amount).label("avg"),
        )
        .filter(*base_filters)
        .group_by(Transaction.category)
        .all()
    )
    cat_avg: dict[str, float] = {cat: float(avg or 0) for cat, avg in cat_rows}

    # Build a single OR-of-(category=X AND amount > X.avg * threshold).
    # Bounded by category count (~30 even for heavy users) so this
    # stays a single index-friendly query.
    category_clauses = [
        (Transaction.category == cat) & (Transaction.amount > avg * threshold)
        for cat, avg in cat_avg.items()
        if avg > 0
    ]
    if not category_clauses:
        return AnomaliesResponse(anomalies=[], total_count=0)

    expenses = (
        db.query(Transaction)
        .options(selectinload(Transaction.tags))
        .filter(*base_filters)
        .filter(or_(*category_clauses))
        .order_by(Transaction.date.desc())
        .all()
    )

    anomalies = []
    for t in expenses:
        avg = cat_avg.get(t.category, 0)
        if avg > 0 and float(t.amount) > avg * threshold:
            anomalies.append(
                AnomalyItem(
                    transaction_id=t.id,
                    date=t.date.isoformat(),
                    category=t.category,
                    amount=float(t.amount),
                    average_for_category=round(avg, 2),
                    deviation_ratio=round(float(t.amount) / avg, 2),
                    description=t.description,
                )
            )

    anomalies.sort(key=lambda a: a.deviation_ratio, reverse=True)

    return AnomaliesResponse(anomalies=anomalies, total_count=len(anomalies))


@router.post("/import/preview", response_model=ImportPreviewResponse)
async def import_preview(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    if not file.filename or not file.filename.endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only CSV files are supported")

    if file.content_type and file.content_type not in ("text/csv", "application/vnd.ms-excel", "application/octet-stream"):
        raise HTTPException(status_code=400, detail="Invalid type. Only CSV files are supported")

    content = await file.read()

    max_size = 5 * 1024 * 1024
    if len(content) > max_size:
        raise HTTPException(status_code=413, detail="File too large. Maximum size is 5MB")

    # stdlib csv.DictReader — was pandas.read_csv. Pandas allocates
    # 5-10× the file size in DataFrame overhead (~50 MB peak on a 5 MB
    # upload); DictReader streams row-by-row at constant memory. Also
    # drops pandas/numpy from the runtime import path on the import
    # endpoint, ~30 MB of cold-start saved. Decode is utf-8-sig so
    # Excel-exported CSVs with a BOM marker don't bleed it into the
    # first column header.
    try:
        text_stream = io.StringIO(content.decode("utf-8-sig", errors="replace"))
        reader = csv.DictReader(text_stream)
        if reader.fieldnames is None:
            raise HTTPException(status_code=400, detail="CSV has no header row")
        all_rows: list[dict[str, str]] = list(reader)
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="CSV is not valid UTF-8")
    except csv.Error:
        raise HTTPException(status_code=400, detail="Failed to parse CSV file")

    columns = list(reader.fieldnames or [])
    col_map: dict[str, str] = {}
    for col in columns:
        lower = col.lower().strip()
        if lower in ("date", "transaction date", "trans date"):
            col_map["date"] = col
        elif lower in ("description", "memo", "note", "details", "narrative"):
            col_map["description"] = col
        elif lower in ("amount", "value", "sum", "total"):
            col_map["amount"] = col
        elif lower in ("type", "transaction type", "dr/cr"):
            col_map["type"] = col
        elif lower in ("category", "tag", "label"):
            col_map["category"] = col

    if "amount" not in col_map:
        for col in columns:
            lower = col.lower().strip()
            if lower in ("debit", "withdrawal"):
                col_map["debit"] = col
            elif lower in ("credit", "deposit"):
                col_map["credit"] = col

    def _money(raw: str | None) -> float:
        """Parse a money string defensively. ``"$1,234.56"`` → 1234.56,
        empty / missing → 0.0. Bank exports vary wildly in formatting."""
        if raw is None:
            return 0.0
        cleaned = str(raw).strip().replace(",", "").replace("$", "")
        if not cleaned:
            return 0.0
        return float(cleaned)

    rows = []
    for row in all_rows:
        try:
            if "amount" in col_map:
                raw_amount = _money(row.get(col_map["amount"]))
                amount = abs(raw_amount)
                txn_type = "income" if raw_amount > 0 else "expense"
            elif "debit" in col_map or "credit" in col_map:
                debit = _money(row.get(col_map.get("debit", "")))
                credit = _money(row.get(col_map.get("credit", "")))
                amount = debit or credit
                txn_type = "income" if credit > 0 else "expense"
            else:
                continue

            if col_map.get("type"):
                type_val = str(row.get(col_map["type"], "")).lower()
                if type_val in ("credit", "cr", "income", "deposit"):
                    txn_type = "income"
                else:
                    txn_type = "expense"

            rows.append(ImportPreviewRow(
                date=str(row.get(col_map.get("date", ""), "") or date.today().isoformat()),
                description=str(row.get(col_map.get("description", ""), "") or "") or None,
                amount=round(amount, 2),
                type=txn_type,
                category=str(row.get(col_map.get("category", ""), "") or "uncategorized") or "uncategorized",
            ))
        except (ValueError, KeyError):
            continue

    return ImportPreviewResponse(
        rows=rows,
        total_rows=len(all_rows),
        valid_rows=len(rows),
    )


@router.post("/import/confirm", response_model=ImportResultResponse)
def import_confirm(request: ImportConfirmRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    guard_legacy_writer(db, current_user.id)
    imported = 0
    errors = []

    for i, row in enumerate(request.rows):
        try:
            txn = Transaction(
                amount=row.amount,
                type=TransactionType(row.type),
                category=row.category,
                date=date.fromisoformat(row.date),
                description=row.description,
                user_id=current_user.id,
            )
            db.add(txn)
            imported += 1
        except Exception as e:
            errors.append(f"Row {i + 1}: {str(e)}")

    db.commit()
    return ImportResultResponse(
        imported=imported,
        skipped=len(request.rows) - imported,
        errors=errors,
    )


@router.delete("/{txn_id}", status_code=204)
def delete_transaction(txn_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    lock_legacy_owner(db, current_user.id)
    txn = claim_transaction(db, current_user.id, txn_id, legacy_only=True)
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    db.delete(txn)
    db.commit()
    invalidate_user_all(current_user.id)


tags_router = APIRouter(prefix="/api/tags", tags=["tags"])


@tags_router.get("/", response_model=list[TagResponse])
def list_tags(
    limit: int = Query(default=200, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return (
        db.query(Tag)
        .filter(Tag.user_id == current_user.id)
        .order_by(Tag.name)
        .offset(offset)
        .limit(limit)
        .all()
    )


@tags_router.post("/", response_model=TagResponse, status_code=201)
def create_tag(tag: TagCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    existing = db.query(Tag).filter(Tag.name == tag.name, Tag.user_id == current_user.id).first()
    if existing:
        raise HTTPException(status_code=409, detail="Tag already exists")
    db_tag = Tag(**tag.model_dump(), user_id=current_user.id)
    db.add(db_tag)
    db.commit()
    db.refresh(db_tag)
    return db_tag


@tags_router.put("/{tag_id}", response_model=TagResponse)
def update_tag(tag_id: str, update: TagUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    tag = db.query(Tag).filter(Tag.id == tag_id, Tag.user_id == current_user.id).first()
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")
    for key, val in update.model_dump(exclude_unset=True).items():
        setattr(tag, key, val)
    db.commit()
    db.refresh(tag)
    return tag


@tags_router.delete("/{tag_id}", status_code=204)
def delete_tag(tag_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    tag = db.query(Tag).filter(Tag.id == tag_id, Tag.user_id == current_user.id).first()
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")
    db.delete(tag)
    db.commit()
