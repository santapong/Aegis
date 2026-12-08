"""Runtime capabilities discovery router."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..config import get_settings
from ..database import get_db
from ..models.user import User
from ..models.user_preferences import UserPreferences
from ..models.user_secret import (
    PROVIDER_SECRET_KEYS,
    SECRET_AI_PROVIDER_KEY,
    SECRET_OPENAI_API_KEY,
    UserSecret,
)
from ..schemas.money_view import CapabilitiesResponse
from ..services.secrets import decrypt

router = APIRouter(prefix="/api/capabilities", tags=["capabilities"])

SUPPORTED_AI_PROVIDERS = ["openai", "anthropic", "groq", "typhoon"]


def _env_key_configured(settings, provider: str) -> bool:
    attr_map = {
        "openai": "openai_api_key",
        "anthropic": "anthropic_api_key",
        "groq": "groq_api_key",
        "typhoon": "typhoon_api_key",
    }
    attr = attr_map.get(provider)
    if not attr:
        return False
    return bool(str(getattr(settings, attr, "") or "").strip())


def _user_secret_flags(db: Session, user_id: str) -> dict[str, bool]:
    flags: dict[str, bool] = {}
    rows = db.query(UserSecret).filter(UserSecret.user_id == user_id).all()
    for row in rows:
        plaintext = decrypt(row.encrypted_value)
        flags[row.key_name] = bool(plaintext and plaintext.strip())
    return flags


@router.get("", response_model=CapabilitiesResponse)
def get_capabilities(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    settings = get_settings()
    prefs = (
        db.query(UserPreferences)
        .filter(UserPreferences.user_id == current_user.id)
        .first()
    )
    pref_provider = getattr(prefs, "ai_provider", None) if prefs is not None else None
    effective_provider = (
        str(pref_provider or settings.ai_provider or "openai").strip().lower()
    )

    secret_flags = _user_secret_flags(db, current_user.id)
    has_generic_ai_secret = secret_flags.get(SECRET_AI_PROVIDER_KEY, False)
    active_provider_secret_key = PROVIDER_SECRET_KEYS.get(effective_provider)
    has_active_provider_secret = (
        secret_flags.get(active_provider_secret_key, False)
        if active_provider_secret_key
        else False
    )

    openai_configured = bool(
        _env_key_configured(settings, "openai")
        or secret_flags.get(SECRET_OPENAI_API_KEY, False)
        or (effective_provider == "openai" and has_generic_ai_secret)
    )

    ai_configured = bool(
        _env_key_configured(settings, effective_provider)
        or has_active_provider_secret
        or has_generic_ai_secret
    )

    return CapabilitiesResponse(
        cashflow_workspaces=bool(settings.cashflow_workspaces_enabled),
        finance_ledger=bool(settings.finance_ledger_enabled),
        ai_provider=effective_provider,
        ai_configured=ai_configured,
        openai_configured=openai_configured,
        supported_ai_providers=list(SUPPORTED_AI_PROVIDERS),
    )
