"""Strict, all-or-nothing statement import for the offline personal ledger."""
import csv
from datetime import date
from decimal import Decimal
import io
import re

from fastapi import Depends, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import User, UserPreferences, Transaction
from app.schemas.transaction import ImportConfirmRequest, ImportPreviewResponse, ImportPreviewRow
from app.services.finance_reads import guard_legacy_writer

MAX_ROWS = 2000
TYPES = {"income": "income", "credit": "income", "cr": "income", "deposit": "income",
         "expense": "expense", "debit": "expense", "dr": "expense", "withdrawal": "expense"}


def invalid(index, message):
    raise HTTPException(422, f"CSV row {index}: {message}. Nothing imported.")


def amount_for(raw, index):
    text = raw.strip()
    if not re.fullmatch(r"[+-]?(?:\d{1,10}|\d{1,3}(?:,\d{3}){1,3})(?:\.\d{1,2})?", text):
        invalid(index, "use a number with up to two decimal places")
    number = Decimal(text.replace(",", ""))
    if abs(number) >= 10**10:
        invalid(index, "amount is too large")
    return number


def validate(row, index):
    try:
        if date.fromisoformat(row.date).isoformat() != row.date:
            raise ValueError()
    except ValueError:
        invalid(index, "enter a real date as YYYY-MM-DD")
    if row.type not in {"income", "expense"}:
        invalid(index, "type must be income or expense")
    if amount_for(str(row.amount), index) <= 0:
        invalid(index, "amount must be greater than zero")
    if not row.category.strip() or len(row.category) > 100:
        invalid(index, "enter a category up to 100 characters")
    if "\0" in (row.description or "") + row.category:
        invalid(index, "unexpected control character")


def parse(content, currency):
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
        names = [s.lower().strip() for s in reader.fieldnames or ()]
        if len(names) != len(set(names)) or "" in names:
            raise HTTPException(422, "Check for empty or duplicate column names.")
        reader.fieldnames = names
        if "date" not in names or not ({"amount", "debit", "credit"} & set(names)):
            raise HTTPException(422, "Include date and amount columns, or date with debit and credit.")
        if "amount" in names and ("credit" in names or "debit" in names):
            raise HTTPException(422, "Use either amount or debit/credit columns in one file.")
        rows = []
        for i, raw in enumerate(reader, 2):
            if len(rows) >= MAX_ROWS:
                invalid(i, f"split files into batches of at most {MAX_ROWS} rows")
            if None in raw or None in raw.values():
                invalid(i, "the number of fields does not match the header")
            if raw.get("currency", currency).strip().upper() != currency:
                invalid(i, f"only {currency} entries belong in this vault")
            if "amount" in raw:
                number = amount_for(raw["amount"], i)
                kind = "income" if number > 0 else "expense"
                if "type" in raw:
                    kind = TYPES.get(raw["type"].strip().lower())
                    if not kind or (number < 0 and kind == "income"):
                        invalid(i, "check the income or expense type and amount sign")
            else:
                debit = amount_for(raw.get("debit") or "0", i)
                credit = amount_for(raw.get("credit") or "0", i)
                if debit < 0 or credit < 0 or bool(debit) == bool(credit):
                    invalid(i, "enter a positive debit or credit in one column only")
                number, kind = (credit, "income") if credit else (debit, "expense")
                if "type" in raw and TYPES.get(raw["type"].strip().lower()) != kind:
                    invalid(i, "the type disagrees with the debit or credit")
            row = ImportPreviewRow(amount=float(abs(number)), type=kind, date=raw["date"].strip(),
                                   category=raw.get("category", "").strip() or "uncategorized",
                                   description=raw.get("description") or None)
            validate(row, i)
            rows.append(row)
        if not rows:
            raise HTTPException(422, "The CSV has no transactions.")
        return ImportPreviewResponse(rows=rows, total_rows=len(rows), valid_rows=len(rows))
    except (UnicodeDecodeError, csv.Error) as exc:
        raise HTTPException(422, "Use a valid UTF-8 CSV file. Nothing imported.") from exc


async def preview(file: UploadFile, db: Session = Depends(get_db), owner: User = Depends(get_current_user)):
    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(422, "Select a CSV file.")
    currency = db.query(UserPreferences.currency).filter_by(user_id=owner.id).scalar()
    return parse(await file.read(), currency)


def confirm(request: ImportConfirmRequest, db: Session = Depends(get_db), owner: User = Depends(get_current_user)):
    guard_legacy_writer(db, owner.id)
    if not 0 < len(request.rows) <= MAX_ROWS:
        raise HTTPException(422, "Check the number of transactions.")
    for index, row in enumerate(request.rows, 2):
        validate(row, index)
    db.add_all([Transaction(user_id=owner.id, date=date.fromisoformat(row.date),
                            **row.model_dump(exclude={"date"})) for row in request.rows])
    db.commit()
    return {"imported": len(request.rows), "skipped": 0, "errors": []}
