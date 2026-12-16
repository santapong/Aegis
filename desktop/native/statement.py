"""The desktop PDF and spending chart share one uncapped summary."""
from datetime import date
from pathlib import Path

from fastapi import Depends, HTTPException, Response
from jinja2 import Environment, FileSystemLoader
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import User, UserPreferences, Transaction
from app.routers.reports import export_csv
from app.routers.transactions import transaction_summary


def csv_file(start_date: date | None = None, end_date: date | None = None,
             db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    # The shared exporter applies a row limit. Fail clearly before offering a
    # truncated statement as a complete one.
    if start_date and end_date and end_date < start_date:
        raise HTTPException(status_code=422, detail="The end date precedes the start date.")
    query = db.query(Transaction.id).filter(Transaction.user_id == current_user.id,
                                            Transaction.workspace_id.is_(None))
    if start_date:
        query = query.filter(Transaction.date >= start_date)
    if end_date:
        query = query.filter(Transaction.date <= end_date)
    if query.offset(50000).first() is not None:
        raise HTTPException(status_code=413, detail="Select a shorter period for this CSV export.")
    return export_csv(start_date, end_date, 50000, db, current_user)


def pdf(start_date: date | None = None, end_date: date | None = None,
        db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from weasyprint import HTML

    end = end_date or date.today()
    start = start_date or end.replace(day=1)
    if end < start:
        raise HTTPException(status_code=422, detail="The end date precedes the start date.")
    totals = transaction_summary(start, end, db, current_user, expense_categories_only=True)
    currency = db.query(UserPreferences.currency).filter_by(user_id=current_user.id).scalar()
    template = Environment(loader=FileSystemLoader(str(Path(__file__).parent)),
                           autoescape=True).get_template("statement.html")
    html = template.render(totals=totals, currency=currency, start=start, end=end,
                           rows=sorted(totals.by_category.items(), key=lambda pair: -pair[1]))
    return Response(HTML(string=html).write_pdf(), media_type="application/pdf")
