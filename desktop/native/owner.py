"""Packaged as app.auth only in Aegis Desktop. No HTTP login or token API."""
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .database import get_db
from .models.user import User


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    # Only the internal application created after startup has a vault. Resolve
    # its owner on the very same connection used by the requested operation.
    vault = getattr(request.app.state, "desktop_vault", None)
    if (vault is None or not vault.user or vault.conn is None or
            vault.engine is None or db.get_bind() is not vault.engine):
        raise HTTPException(401, "Unlock this vault first.")
    owner = db.get(User, vault.user["id"])
    if owner is None or not owner.is_active:
        raise HTTPException(401, "The vault owner is unavailable.")
    return owner
