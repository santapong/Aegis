import copy
import json
import re
from collections.abc import Mapping
from datetime import timedelta
from functools import lru_cache
from typing import TypedDict

import anthropic
import httpx
from fastapi import HTTPException
from loguru import logger
from openai import OpenAI
from pydantic import ValidationError
from sqlalchemy import case
from sqlalchemy import func as sa_func
from sqlalchemy.orm import Session

from ..config import SUPPORTED_AI_PROVIDERS, get_settings
from ..models.ai_recommendation import ActionType, AIRecommendation
from ..models.ai_usage import AIUsage
from ..models.budget import Budget
from ..models.debt import Debt
from ..models.plan import Plan, PlanStatus
from ..models.savings_goal import SavingsGoal
from ..models.transaction import Transaction, TransactionType
from ..models.user_preferences import DEFAULT_CURRENCY, UserPreferences
from ..models.user_secret import (
    PROVIDER_SECRET_KEYS,
    SECRET_AI_PROVIDER_KEY,
    UserSecret,
)
from ..schemas.money_view import MoneyViewConfig
from .ai_endpoints import CUSTOMIZABLE, default_endpoint, select_endpoint
from .finance_reads import cutover_active, financial_today, report
from .secrets import decrypt

# SDK clients hold an httpx connection pool; constructing one per request
# costs a TLS handshake on every AI call. Cache per credential set so the
# pool is reused across requests (and across AIEngine instances).
# Groq (gsk_), OpenRouter (sk-or-v1-), OpenAI-style (sk-proj- / sk-),
# Anthropic (sk-ant-), and Gemini (AIza...) keys. Deliberately broad: a false
# positive costs log readability, a false negative leaks a credential.
_SECRET_PATTERN = re.compile(
    r"\b(?:"
    r"gsk_[A-Za-z0-9\-_]{16,}|"
    r"sk-or-v1-[A-Za-z0-9\-_]{16,}|"
    r"sk-proj-[A-Za-z0-9\-_]{16,}|"
    r"sk-ant-[A-Za-z0-9\-_]{16,}|"
    r"sk-[A-Za-z0-9\-_]{16,}|"
    r"AIza[A-Za-z0-9\-_]{20,}"
    r")\b"
)


@lru_cache(maxsize=4)
def _cached_anthropic_client(api_key: str, timeout: float) -> anthropic.Anthropic:
    return anthropic.Anthropic(
        api_key=api_key, timeout=timeout, http_client=httpx.Client(follow_redirects=False)
    )


@lru_cache(maxsize=16)
def _cached_openai_client(api_key: str, base_url: str, timeout: float) -> OpenAI:
    return OpenAI(
        api_key=api_key, base_url=base_url, timeout=timeout,
        http_client=httpx.Client(follow_redirects=False),
    )


# Tool definitions — JSON Schema is identical across Anthropic and OpenAI.
# Each provider wraps the schema differently, but `_call_tool` handles that.

ANALYZE_TOOL = {
    "name": "provide_recommendations",
    "description": "Provide structured financial recommendations based on the user's data",
    "input_schema": {
        "type": "object",
        "properties": {
            "recommendations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "recommendation": {
                            "type": "string",
                            "description": "Clear, actionable financial advice",
                        },
                        "confidence": {
                            "type": "number",
                            "minimum": 0,
                            "maximum": 1,
                            "description": "Confidence level from 0 to 1",
                        },
                        "category": {
                            "type": "string",
                            "description": "Spending category or 'general'",
                        },
                        "action_type": {
                            "type": "string",
                            "enum": ["reduce", "increase", "reallocate", "alert"],
                            "description": "Type of recommended action",
                        },
                    },
                    "required": [
                        "recommendation",
                        "confidence",
                        "category",
                        "action_type",
                    ],
                },
                "minItems": 3,
                "maxItems": 5,
                "description": "List of 3-5 financial recommendations",
            }
        },
        "required": ["recommendations"],
    },
}

FORECAST_TOOL = {
    "name": "provide_forecast",
    "description": "Provide a structured financial forecast based on historical data",
    "input_schema": {
        "type": "object",
        "properties": {
            "projected_balance": {
                "type": "number",
                "description": "Estimated balance after the forecast period",
            },
            "projected_income": {
                "type": "number",
                "description": "Estimated total income over the forecast period",
            },
            "projected_expenses": {
                "type": "number",
                "description": "Estimated total expenses over the forecast period",
            },
            "insights": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 3,
                "maxItems": 5,
                "description": "3-5 key insights about the financial forecast",
            },
        },
        "required": [
            "projected_balance",
            "projected_income",
            "projected_expenses",
            "insights",
        ],
    },
}

VIEW_CONFIG_TOOL = {
    "name": "create_money_view",
    "description": "Create a validated MoneyView dashboard configuration matching the user's request",
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {
                "type": "string",
                "description": "Concise view title (1-120 characters)",
            },
            "description": {
                "type": "string",
                "description": "Brief summary of what this view visualizes",
            },
            "config": {
                "type": "object",
                "properties": {
                    "schema_version": {"type": "integer", "enum": [1]},
                    "global_filters": {
                        "type": "object",
                        "properties": {
                            "date_range": {
                                "description": "Preset ('7d', '30d', '90d', '6m', '12m', 'ytd') or {start, end} YYYY-MM-DD",
                            },
                            "currency": {"type": "string"},
                            "categories": {"type": "array", "items": {"type": "string"}},
                            "exclude_categories": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "tags": {"type": "array", "items": {"type": "string"}},
                            "trip_id": {"type": "string"},
                            "transaction_type": {
                                "type": "string",
                                "enum": ["all", "income", "expense"],
                            },
                        },
                    },
                    "category_groups": {
                        "type": "object",
                        "additionalProperties": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "layout": {
                        "type": "object",
                        "properties": {
                            "columns": {"type": "integer", "enum": [12]},
                        },
                        "required": ["columns"],
                    },
                    "widgets": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 12,
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {
                                    "type": "string",
                                    "description": "Unique widget id matching ^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$",
                                },
                                "title": {"type": "string"},
                                "subtitle": {"type": "string"},
                                "type": {
                                    "type": "string",
                                    "enum": [
                                        "kpi_card",
                                        "bar_chart",
                                        "line_area_chart",
                                        "donut_chart",
                                        "budget_progress",
                                        "goal_tracker",
                                        "gantt_timeline",
                                        "transactions_table",
                                        "ai_summary",
                                    ],
                                },
                                "span": {"type": "integer", "enum": [4, 6, 8, 12]},
                                "query": {
                                    "type": "object",
                                    "properties": {
                                        "metric": {
                                            "type": "string",
                                            "enum": [
                                                "total_income",
                                                "total_expense",
                                                "net_savings",
                                                "savings_rate",
                                                "burn_rate",
                                                "budget_remaining",
                                                "debt_total",
                                                "savings_total",
                                            ],
                                        },
                                        "compare_previous": {"type": "boolean"},
                                        "group_by": {
                                            "type": "string",
                                            "enum": [
                                                "category",
                                                "category_group",
                                                "month",
                                                "week",
                                                "tag",
                                                "trip",
                                                "budget_vs_actual",
                                                "debt",
                                                "investment",
                                            ],
                                        },
                                        "series": {
                                            "type": "string",
                                            "enum": [
                                                "income_vs_expense",
                                                "net_cashflow",
                                                "cumulative_balance",
                                                "forecast_projection",
                                            ],
                                        },
                                        "granularity": {
                                            "type": "string",
                                            "enum": ["day", "week", "month"],
                                        },
                                        "transaction_type": {
                                            "type": "string",
                                            "enum": ["all", "income", "expense"],
                                        },
                                        "date_range": {
                                            "description": "Preset ('7d', '30d', '90d', '6m', '12m', 'ytd') or {start, end} YYYY-MM-DD",
                                        },
                                        "categories": {
                                            "type": "array",
                                            "items": {"type": "string"},
                                        },
                                        "limit": {
                                            "type": "integer",
                                            "minimum": 1,
                                            "maximum": 100,
                                        },
                                        "sort_by": {
                                            "type": "string",
                                            "enum": [
                                                "date_desc",
                                                "date_asc",
                                                "amount_desc",
                                                "amount_asc",
                                            ],
                                        },
                                        "forecast_months": {
                                            "type": "integer",
                                            "minimum": 1,
                                            "maximum": 24,
                                        },
                                        "prompt_focus": {"type": "string"},
                                    },
                                },
                            },
                            "required": ["id", "title", "type", "span", "query"],
                        },
                    },
                },
                "required": ["schema_version", "layout", "widgets"],
            },
        },
        "required": ["title", "config"],
    },
}


def _redact(text: str) -> str:
    """Strip anything that looks like a provider credential from a string.

    Provider SDKs put the failing request — headers included — into exception
    messages, and `_call_tool` logs those verbatim. Once a key can come from
    the database rather than only from .env, an un-redacted log line is a
    durable copy of a secret in a place nobody thinks to scrub.
    """
    return _SECRET_PATTERN.sub(lambda m: f"{m.group(0)[:6]}…REDACTED", text)


def provider_failure_message(exc: Exception) -> str:
    """Return only known diagnostics. SDK errors can echo prompts or opaque keys."""
    if "connection refused" in str(exc).lower():
        return "Provider connection refused. Check the configured endpoint."
    if getattr(exc, "status_code", None) == 429:
        return "Provider request limit reached. Check your quota or try again later."
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return "The provider did not respond in time. Try again later."
    return "Provider request failed. Check the endpoint and credentials. Details REDACTED."


def _extract_anthropic_tool_input(response, tool_name: str) -> dict | None:
    for block in response.content:
        if block.type == "tool_use" and block.name == tool_name:
            return block.input
    return None


def _clean_opt(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned or None


def _env_api_key_for(provider: str, settings=None) -> str | None:
    s = settings or get_settings()
    raw = {
        "openai": s.openai_api_key,
        "anthropic": s.anthropic_api_key,
        "gemini": s.gemini_api_key,
        "openrouter": s.openrouter_api_key,
        "groq": s.groq_api_key,
        "typhoon": s.typhoon_api_key,
        "ollama": s.ollama_api_key,
        "custom": s.custom_ai_api_key,
    }.get(provider, "")
    return raw or None


def _default_base_url_for(provider: str, settings=None) -> str | None:
    return default_endpoint(provider, settings)


def configured_provider_and_model(
    provider_override: str | None = None,
) -> tuple[str, str]:
    """(provider, env-default model) for the current configuration.

    Read by the settings surface so it can show what a deploy falls back to
    when no model override is stored.
    """
    settings = get_settings()
    provider = provider_override or settings.ai_provider
    default_model = {
        "openai": settings.openai_model,
        "anthropic": settings.ai_model,
        "gemini": settings.gemini_model,
        "openrouter": settings.openrouter_model,
        "groq": settings.groq_model,
        "typhoon": settings.typhoon_model,
        "ollama": settings.ollama_model,
        "custom": settings.custom_ai_model,
    }.get(provider, "")
    return provider, default_model


def _lookup_user_ai_prefs(
    db: Session | None, user_id: str | None
) -> tuple[str | None, str | None, str | None]:
    """Read (ai_provider, ai_model, ai_base_url) safely, degrading to (None, None, None)."""
    if db is None or not user_id:
        return None, None, None
    try:
        row = (
            db.query(
                UserPreferences.ai_provider,
                UserPreferences.ai_model,
                UserPreferences.ai_base_url,
            )
            .filter(UserPreferences.user_id == user_id)
            .first()
        )
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("preferences lookup failed, using env config: {}", e)
        return None, None, None
    if row is None:
        return None, None, None
    return (
        _clean_opt(row[0]),
        _clean_opt(row[1]),
        _clean_opt(row[2]),
    )


def _lookup_user_preferences(
    db: Session | None, user_id: str | None
) -> tuple[str | None, str | None]:
    """Read (ai_provider, ai_model) safely, degrading to (None, None) on DB error."""
    provider, model, _ = _lookup_user_ai_prefs(db, user_id)
    return provider, model


def _lookup_stored_secret(
    db: Session | None, user_id: str | None, provider: str
) -> str | None:
    """Resolve stored API key for `provider`, falling back to legacy key slot."""
    if db is None or not user_id:
        return None
    provider_key_name = PROVIDER_SECRET_KEYS.get(provider)
    key_names = [provider_key_name] if provider_key_name else []
    # A generic legacy key is never an endpoint-specific credential.
    if provider not in CUSTOMIZABLE:
        preferred, _ = _lookup_user_preferences(db, user_id)
        if provider == (preferred or get_settings().ai_provider):
            key_names.append(SECRET_AI_PROVIDER_KEY)
    if not key_names:
        return None
    try:
        rows = (
            db.query(UserSecret.key_name, UserSecret.encrypted_value)
            .filter(
                UserSecret.user_id == user_id,
                UserSecret.key_name.in_(key_names),
            )
            .all()
        )
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("secret lookup failed, using env credential: {}", e)
        return None
    by_name = {name: enc for name, enc in rows}
    for name in key_names:
        enc = by_name.get(name)
        if enc:
            decrypted = decrypt(enc)
            if decrypted:
                return decrypted
    return None


def resolve_user_ai_runtime(
    db: Session | None,
    user_id: str | None,
    provider_override: str | None = None,
    model_override: str | None = None,
    base_url_override: str | None = None,
) -> tuple[str, str, str | None, str | None]:
    """Return `(provider, model, api_key, base_url)` for `user_id`, degrading safely."""
    settings = get_settings()
    pref_provider, pref_model, pref_base_url = _lookup_user_ai_prefs(db, user_id)

    clean_provider = _clean_opt(provider_override)
    if clean_provider is not None:
        clean_provider = clean_provider.lower()
    clean_model = _clean_opt(model_override)
    clean_base_url = _clean_opt(base_url_override)

    provider = clean_provider or pref_provider or settings.ai_provider
    _, default_model = configured_provider_and_model(provider)
    same_as_pref = clean_provider is None or clean_provider == pref_provider

    model = clean_model or (pref_model if same_as_pref else None) or default_model
    requested = clean_base_url
    if requested is None and provider in CUSTOMIZABLE and same_as_pref:
        requested = pref_base_url
    try:
        base_url, keyed = select_endpoint(provider, requested)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    api_key = None
    if keyed:
        api_key = _lookup_stored_secret(db, user_id, provider) or _env_api_key_for(
            provider, settings
        )
    return provider, model, api_key, base_url


def resolve_user_ai_config(
    db: Session | None, user_id: str | None
) -> tuple[str, str, str | None]:
    """Return `(provider, model, api_key)` for `user_id`, degrading safely."""
    provider, model, api_key, _ = resolve_user_ai_runtime(db, user_id)
    return provider, model, api_key


class ProviderModel(TypedDict):
    """One entry from a provider's model list, normalised across providers.

    `supports_tools` is tri-state on purpose: True/False when the provider
    tells us, None when it doesn't. Only an explicit False is filtered out —
    absence of metadata must not silently hide usable models.

    `prompt_price` / `completion_price` are USD per *token* (not per million)
    when the provider publishes them, else None.
    """

    id: str
    supports_tools: bool | None
    is_text_to_text: bool | None
    prompt_price: float | None
    completion_price: float | None


def _to_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


_OPENAI_NON_CHAT_TOKENS = (
    "whisper",
    "tts",
    "dall-e",
    "embedding",
    "moderation",
    "realtime",
    "audio",
    "transcribe",
    "sora",
    "babbage",
    "davinci",
    "gpt-image",
    "chatgpt-image",
    "imagen",
    "veo",
)


def _normalise_openai_model(m, provider: str | None = None) -> ProviderModel:
    """Map an OpenAI-compatible model object to our shape.

    Groq returns considerably more than the OpenAI spec requires —
    `supported_features` and a per-token `pricing` block. OpenRouter may
    expose `supported_parameters` / `architecture` / `pricing`. Typhoon, Ollama,
    and OpenAI may return neither. Everything here is therefore
    optional-with-fallback rather than assumed present, and OpenAI / Gemini
    non-chat/non-tool model families are explicitly disqualified by ID.
    """
    if hasattr(m, "model_dump"):
        raw = m.model_dump()
    elif isinstance(m, Mapping):
        raw = dict(m)
    else:
        raw = vars(m)

    model_id = raw.get("id", "")
    features = raw.get("supported_features")
    if isinstance(features, list):
        supports_tools: bool | None = "tools" in features
    elif isinstance(raw.get("supported_parameters"), list):
        supports_tools = "tools" in raw["supported_parameters"]
    else:
        supports_tools = None

    arch = raw.get("architecture") if isinstance(raw.get("architecture"), Mapping) else {}
    ins = raw.get("input_modalities") or arch.get("input_modalities")
    outs = raw.get("output_modalities") or arch.get("output_modalities")
    if isinstance(ins, list) and isinstance(outs, list):
        is_text_to_text: bool | None = "text" in ins and "text" in outs
    else:
        is_text_to_text = None

    if provider in ("openai", "gemini"):
        model_id_lower = model_id.lower()
        if any(tok in model_id_lower for tok in _OPENAI_NON_CHAT_TOKENS):
            is_text_to_text = False
            supports_tools = False
        elif provider == "openai" and model_id_lower.startswith(
            ("gpt-4", "gpt-5", "o3", "o4", "o1", "gpt-3.5", "chatgpt-4o")
        ):
            if is_text_to_text is None:
                is_text_to_text = True
            if supports_tools is None:
                supports_tools = True
        elif provider == "gemini" and "gemini" in model_id_lower:
            if is_text_to_text is None:
                is_text_to_text = True
            if supports_tools is None:
                supports_tools = True

    pricing = raw.get("pricing")
    prompt_price = completion_price = None
    if isinstance(pricing, dict):
        prompt_price = _to_float(pricing.get("prompt"))
        completion_price = _to_float(pricing.get("completion"))

    return ProviderModel(
        id=model_id,
        supports_tools=supports_tools,
        is_text_to_text=is_text_to_text,
        prompt_price=prompt_price,
        completion_price=completion_price,
    )


def list_provider_models(
    provider: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
) -> list[ProviderModel]:
    """Models the effective provider currently offers, with capability and
    pricing metadata where the provider publishes it.

    Raises on transport/auth failure. The caller decides how to degrade —
    see `GET /api/ai/models`.
    """
    settings = get_settings()
    eff_provider = (provider or settings.ai_provider).strip().lower()
    timeout_s = 10.0  # a dropdown must not hang the settings page
    base_url, keyed = select_endpoint(eff_provider, base_url)
    if not keyed:
        # Use an explicit empty value to disable the environment fallback below.
        api_key = ""

    if eff_provider == "anthropic":
        key = api_key if api_key is not None else settings.anthropic_api_key
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        client = _cached_anthropic_client(key, timeout_s)
        return [
            ProviderModel(
                id=m.id,
                supports_tools=True,
                is_text_to_text=True,
                prompt_price=None,
                completion_price=None,
            )
            for m in client.models.list(limit=100).data
        ]

    if eff_provider == "ollama":
        base = _clean_opt(base_url) or settings.ollama_base_url
        key = (api_key if api_key is not None else settings.ollama_api_key) or "ollama"
        client = _cached_openai_client(key, base, timeout_s)
        return [
            _normalise_openai_model(m, provider=eff_provider)
            for m in client.models.list().data
        ]

    if eff_provider == "custom":
        base = _clean_opt(base_url) or _clean_opt(settings.custom_ai_base_url)
        if not base:
            raise RuntimeError("Custom AI base URL is not set")
        key = (api_key if api_key is not None else settings.custom_ai_api_key) or "no-key"
        client = _cached_openai_client(key, base, timeout_s)
        return [
            _normalise_openai_model(m, provider=eff_provider)
            for m in client.models.list().data
        ]

    provider_config = {
        "openai": (settings.openai_api_key, settings.openai_base_url, "OPENAI_API_KEY"),
        "gemini": (settings.gemini_api_key, settings.gemini_base_url, "GEMINI_API_KEY"),
        "openrouter": (
            settings.openrouter_api_key,
            settings.openrouter_base_url,
            "OPENROUTER_API_KEY",
        ),
        "typhoon": (
            settings.typhoon_api_key,
            settings.typhoon_base_url,
            "TYPHOON_API_KEY",
        ),
        "groq": (settings.groq_api_key, settings.groq_base_url, "GROQ_API_KEY"),
    }.get(eff_provider)

    if provider_config is None:
        raise RuntimeError(f"Unknown AI_PROVIDER {eff_provider!r}")

    env_key, default_base, env_var = provider_config
    key = api_key if api_key is not None else env_key
    if not key:
        raise RuntimeError(f"{env_var} is not set")
    base = _clean_opt(base_url) or default_base
    client = _cached_openai_client(key, base, timeout_s)
    return [
        _normalise_openai_model(m, provider=eff_provider)
        for m in client.models.list().data
    ]


def usable_models(models: list[ProviderModel]) -> list[ProviderModel]:
    """Drop models that cannot serve /api/ai/*.

    Each check is tri-state and only an explicit False disqualifies: a
    provider that publishes no metadata at all (Typhoon, Ollama, Custom) keeps
    its whole catalog. Hiding a usable model is the worse failure.
    """
    return [
        m
        for m in models
        if m["supports_tools"] is not False and m["is_text_to_text"] is not False
    ]


def _token_limit_kwarg(provider: str, max_tokens: int) -> dict[str, int]:
    return (
        {"max_completion_tokens": max_tokens}
        if provider == "openai"
        else {"max_tokens": max_tokens}
    )


def _swapped_token_kwarg(
    exc: Exception, current_kwarg: dict[str, int], max_tokens: int
) -> dict[str, int] | None:
    msg = str(exc).lower()
    if "max_completion_tokens" not in msg and "max_tokens" not in msg:
        return None
    if "max_completion_tokens" in current_kwarg:
        return {"max_tokens": max_tokens}
    return {"max_completion_tokens": max_tokens}


class AIEngine:
    """Provider-agnostic AI engine.

    Selects across all supported providers (`openai`, `anthropic`, `gemini`,
    `openrouter`, `groq`, `typhoon`, `ollama`, `custom`) via per-call overrides,
    user preferences, and `.env` settings.
    """

    def __init__(
        self,
        db: Session,
        user_id: str | None = None,
        provider_override: str | None = None,
        model_override: str | None = None,
        base_url_override: str | None = None,
    ):
        settings = get_settings()
        self.db = db
        self.user_id = user_id

        provider, model, api_key, base_url = resolve_user_ai_runtime(
            db,
            user_id,
            provider_override=provider_override,
            model_override=model_override,
            base_url_override=base_url_override,
        )
        self.provider = provider
        self.model = model
        self.base_url = base_url

        if self.provider not in SUPPORTED_AI_PROVIDERS:
            raise HTTPException(
                status_code=500,
                detail={
                    "error": "ai_provider_invalid",
                    "message": f"Unknown AI_PROVIDER {self.provider!r}.",
                },
            )

        # 30 s is plenty for a single completion under normal load; the
        # SDK default (10 min) lets a hung upstream pin a uvicorn worker
        # for the whole request lifetime.
        ai_timeout_s = 30.0

        if self.provider == "anthropic":
            if not api_key:
                self._raise_unconfigured("ANTHROPIC_API_KEY")
            self._anthropic = _cached_anthropic_client(api_key, ai_timeout_s)
            self._openai = None
        elif self.provider == "ollama":
            effective_base = self.base_url or settings.ollama_base_url
            self.base_url = effective_base
            self._anthropic = None
            self._openai = _cached_openai_client(
                api_key or "ollama", effective_base, ai_timeout_s
            )
        elif self.provider == "custom":
            if not self.base_url:
                self._raise_unconfigured("CUSTOM_AI_BASE_URL")
            self._anthropic = None
            self._openai = _cached_openai_client(
                api_key or "no-key", self.base_url, ai_timeout_s
            )
        else:
            env_var = {
                "openai": "OPENAI_API_KEY",
                "gemini": "GEMINI_API_KEY",
                "openrouter": "OPENROUTER_API_KEY",
                "typhoon": "TYPHOON_API_KEY",
                "groq": "GROQ_API_KEY",
            }[self.provider]
            if not api_key:
                self._raise_unconfigured(env_var)
            effective_base = self.base_url or _default_base_url_for(
                self.provider, settings
            )
            self.base_url = effective_base
            self._anthropic = None
            self._openai = _cached_openai_client(
                api_key, effective_base, ai_timeout_s
            )

    def _stored_provider_override(self) -> str | None:
        """The user's chosen provider, or None to follow the env default."""
        provider, _ = _lookup_user_preferences(self.db, self.user_id)
        return provider

    def _stored_provider_key(self) -> str | None:
        """The operator's stored provider key, or None to use the env value.

        Never raises: a broken secrets read must degrade to the env credential
        rather than take down every AI route. Same contract as `_call_tool`.
        """
        return _lookup_stored_secret(self.db, self.user_id, self.provider)

    def _stored_model_override(self) -> str | None:
        """The user's chosen model, or None to follow the env default.

        Never raises: a preferences lookup failure must not take down the AI
        feature, so a broken read degrades to the env default rather than a
        500. Same contract as `_call_tool`'s exception handling.
        """
        if not self.user_id:
            return None
        try:
            model = (
                self.db.query(UserPreferences.ai_model)
                .filter(UserPreferences.user_id == self.user_id)
                .scalar()
            )
        except Exception as e:  # pragma: no cover - defensive
            logger.warning("preferences lookup failed, using env model: {}", e)
            return None
        return model or None

    @staticmethod
    def _raise_unconfigured(env_var: str) -> None:
        raise HTTPException(
            status_code=503,
            detail={
                "error": "ai_not_configured",
                "message": f"{env_var} is not set. Add it to .env to enable AI routes.",
            },
        )

    def _record_usage(
        self, operation: str, input_tokens: int, output_tokens: int
    ) -> None:
        """Persist one AIUsage row. Never raises.

        Metering exists to observe the AI feature, so it must not be able to
        break it: a failed write is logged and dropped. A missing row is a far
        better outcome than a 500 on a call the provider already answered (and
        already billed).

        Rolls back on failure so a poisoned session can't take the caller's
        own commit down with it — `analyze()` commits recommendations on the
        same Session immediately after this runs.
        """
        try:
            self.db.add(
                AIUsage(
                    user_id=self.user_id,
                    provider=self.provider,
                    model=self.model,
                    operation=operation,
                    input_tokens=int(input_tokens or 0),
                    output_tokens=int(output_tokens or 0),
                )
            )
            self.db.commit()
        except Exception as e:
            logger.warning("ai usage metering failed: {}", e)
            try:
                self.db.rollback()
            except Exception:  # pragma: no cover - defensive
                pass

    def _call_tool(
        self,
        system_prompt: str,
        user_message: str,
        tool: dict,
        operation: str = "unknown",
        max_tokens: int = 1024,
    ) -> dict | None:
        """Force a single tool call and return its parsed input dict, or None on failure.

        Also meters the call. `operation` names the entry point so usage can be
        attributed; it is metadata only and never reaches the provider.
        """
        if self.provider == "anthropic":
            try:
                response = self._anthropic.messages.create(
                    model=self.model,
                    max_tokens=max_tokens,
                    system=system_prompt,
                    messages=[{"role": "user", "content": user_message}],
                    tools=[tool],
                    tool_choice={"type": "tool", "name": tool["name"]},
                )
                usage = getattr(response, "usage", None)
                self._record_usage(
                    operation,
                    getattr(usage, "input_tokens", 0),
                    getattr(usage, "output_tokens", 0),
                )
                return _extract_anthropic_tool_input(response, tool["name"])
            except Exception as e:
                logger.warning("anthropic tool call failed: {}", provider_failure_message(e))
                return None

        # OpenAI & OpenAI-compatible providers — function calling
        openai_tool = {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "parameters": tool["input_schema"],
            },
        }
        token_limit_kwarg = _token_limit_kwarg(self.provider, max_tokens)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ]
        try:
            try:
                response = self._openai.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    tools=[openai_tool],
                    tool_choice={"type": "function", "function": {"name": tool["name"]}},
                    **token_limit_kwarg,
                )
            except Exception as first_exc:
                swapped = _swapped_token_kwarg(first_exc, token_limit_kwarg, max_tokens)
                if swapped is None:
                    raise
                response = self._openai.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    tools=[openai_tool],
                    tool_choice={"type": "function", "function": {"name": tool["name"]}},
                    **swapped,
                )
            usage = getattr(response, "usage", None)
            self._record_usage(
                operation,
                getattr(usage, "prompt_tokens", 0),
                getattr(usage, "completion_tokens", 0),
            )
            choice = response.choices[0]
            tool_calls = getattr(choice.message, "tool_calls", None) or []
            for tc in tool_calls:
                if tc.function.name == tool["name"]:
                    args = tc.function.arguments
                    return args if isinstance(args, dict) else json.loads(args)
            return None
        except Exception as e:
            logger.warning("{} tool call failed: {}", self.provider, provider_failure_message(e))
            return None

    def _gather_context(self, days: int = 90) -> dict:
        if not self.user_id:
            raise HTTPException(401, "Sign in before requesting a financial summary.")
        today = financial_today(self.db, self.user_id)
        cutoff = today - timedelta(days=max(days - 1, 0))

        if self.user_id and cutover_active(self.db, self.user_id):
            exact = report(
                self.db, self.user_id, cutoff, today, effects_only=True
            )
            plans = (
                self.db.query(Plan)
                .filter(
                    Plan.user_id == self.user_id,
                    Plan.status.in_([PlanStatus.planned, PlanStatus.in_progress]),
                )
                .all()
            )
            income, expense = int(exact["income_minor"]), int(exact["expense_minor"])
            return {
                "period_days": days,
                "currency": "THB",
                "total_income": income / 100,
                "total_expenses": expense / 100,
                "net_savings": (income - expense) / 100,
                "savings_rate": round((income - expense) / income * 100, 1)
                if income > 0
                else 0,
                "spending_by_category": {
                    k: int(v) / 100
                    for k, v in exact["expense_by_category_minor"].items()
                },
                "active_plans": [
                    {
                        "title": p.title,
                        "amount": float(p.amount),
                        "currency": p.currency,
                        "category": p.category.value,
                        "status": p.status.value,
                        "progress": p.progress,
                    }
                    for p in plans
                ],
                "transaction_count": len(exact["transactions"]),
                "unverified_legacy_history_excluded": exact["unverified_legacy_count"],
            }

        txn_filters = [
            Transaction.date >= cutoff,
            Transaction.date <= today,
            Transaction.user_id == self.user_id,
            Transaction.workspace_id.is_(None),
        ]
        plans_q = self.db.query(Plan).filter(
            Plan.user_id == self.user_id,
            Plan.status.in_([PlanStatus.planned, PlanStatus.in_progress])
        )

        total_income, total_expenses, txn_count = (
            self.db.query(
                sa_func.coalesce(
                    sa_func.sum(
                        case(
                            (
                                Transaction.type == TransactionType.income,
                                Transaction.amount,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                sa_func.coalesce(
                    sa_func.sum(
                        case(
                            (
                                Transaction.type == TransactionType.expense,
                                Transaction.amount,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                sa_func.count(Transaction.id),
            )
            .filter(*txn_filters)
            .one()
        )
        total_income = float(total_income)
        total_expenses = float(total_expenses)

        category_spending = {
            category: float(total)
            for category, total in self.db.query(
                Transaction.category, sa_func.sum(Transaction.amount)
            )
            .filter(*txn_filters, Transaction.type == TransactionType.expense)
            .group_by(Transaction.category)
            .all()
        }

        return {
            "period_days": days,
            "currency": (
                self.db.query(UserPreferences.currency).filter_by(user_id=self.user_id).scalar()
                or DEFAULT_CURRENCY
            ).upper(),
            "total_income": total_income,
            "total_expenses": total_expenses,
            "net_savings": total_income - total_expenses,
            "savings_rate": round(
                (total_income - total_expenses) / total_income * 100, 1
            )
            if total_income > 0
            else 0,
            "spending_by_category": category_spending,
            "active_plans": [
                {
                    "title": p.title,
                    "amount": float(p.amount),
                    "currency": p.currency,
                    "category": p.category.value,
                    "status": p.status.value,
                    "progress": p.progress,
                }
                for p in plans_q.all()
            ],
            "transaction_count": int(txn_count),
        }

    def analyze(self, question: str | None = None, days: int = 90) -> list[dict]:
        context = self._gather_context(days)

        system_prompt = """You are a financial advisor AI. Analyze the user's financial data and provide actionable recommendations.
Be specific with numbers and percentages. Provide 3-5 recommendations."""

        user_message = f"""Here is my financial data for the last {days} days:

{json.dumps(context, indent=2)}

{"Question: " + question if question else "Please analyze my finances and give recommendations."}"""

        result = self._call_tool(
            system_prompt, user_message, ANALYZE_TOOL, operation="analyze"
        )
        recommendations = (result or {}).get("recommendations") or [
            {
                "recommendation": "Unable to generate AI recommendations at this time.",
                "confidence": 0.5,
                "category": "general",
                "action_type": "alert",
            }
        ]

        # Store recommendations
        stored = []
        for rec in recommendations:
            action_type = rec.get("action_type", "alert")
            if action_type not in [e.value for e in ActionType]:
                action_type = "alert"

            db_rec = AIRecommendation(
                recommendation=rec["recommendation"],
                confidence=rec.get("confidence", 0.5),
                category=rec.get("category", "general"),
                action_type=ActionType(action_type),
                user_id=self.user_id,
            )
            self.db.add(db_rec)
            stored.append(db_rec)

        self.db.commit()
        for r in stored:
            self.db.refresh(r)

        return stored

    def forecast(self, months_ahead: int = 3) -> dict:
        context = self._gather_context(days=180)

        monthly_income = (
            context["total_income"] / (context["period_days"] / 30)
            if context["period_days"] > 0
            else 0
        )
        monthly_expenses = (
            context["total_expenses"] / (context["period_days"] / 30)
            if context["period_days"] > 0
            else 0
        )

        system_prompt = """You are a financial forecasting AI. Based on the user's financial history, provide a forecast."""

        user_message = f"""Financial data (last {context["period_days"]} days):
{json.dumps(context, indent=2)}

Monthly averages: income={monthly_income:.2f}, expenses={monthly_expenses:.2f}
Please forecast my finances for the next {months_ahead} months."""

        forecast = self._call_tool(
            system_prompt, user_message, FORECAST_TOOL, operation="forecast"
        )
        if not forecast:
            forecast = {
                "projected_balance": (monthly_income - monthly_expenses) * months_ahead,
                "projected_income": monthly_income * months_ahead,
                "projected_expenses": monthly_expenses * months_ahead,
                "insights": [
                    "Unable to generate AI insights. Using simple projection."
                ],
            }

        forecast["months_ahead"] = months_ahead
        forecast["provider"] = self.provider
        forecast["model"] = self.model
        return forecast

    def _gather_view_workspace_context(self) -> dict:
        """Compact workspace context to inform generated MoneyView configs."""
        ctx: dict = {
            "currency": DEFAULT_CURRENCY,
            "recent_expense_categories": [],
            "budget_count": 0,
            "goal_count": 0,
            "debt_count": 0,
            "plan_count": 0,
        }
        try:
            if self.user_id:
                from .money_activity import Activity

                activity = Activity(self.db, self.user_id)
                ctx["currency"] = activity.currency
                latest = sorted(activity.rows(kind="expense"), key=lambda r: r.date, reverse=True)
                ctx["recent_expense_categories"] = list(dict.fromkeys(r.category for r in latest))[:12]
                ctx["budget_count"] = int(
                    self.db.query(sa_func.count(Budget.id))
                    .filter(Budget.user_id == self.user_id)
                    .scalar()
                    or 0
                )
                ctx["goal_count"] = int(
                    self.db.query(sa_func.count(SavingsGoal.id))
                    .filter(SavingsGoal.user_id == self.user_id)
                    .scalar()
                    or 0
                )
                ctx["debt_count"] = int(
                    self.db.query(sa_func.count(Debt.id))
                    .filter(Debt.user_id == self.user_id)
                    .scalar()
                    or 0
                )
                ctx["plan_count"] = int(
                    self.db.query(sa_func.count(Plan.id))
                    .filter(Plan.user_id == self.user_id)
                    .scalar()
                    or 0
                )
        except Exception as e:  # pragma: no cover - defensive
            logger.warning("workspace context lookup failed: {}", e)
        return ctx

    def _generate_view_json_fallback(
        self, system_prompt: str, user_message: str, max_tokens: int = 2048
    ) -> dict | None:
        """Single JSON-mode completion fallback for endpoints without forced tool_choice."""
        if self._openai is None:
            return None
        json_system = (
            system_prompt
            + "\n\nRespond ONLY with a valid JSON object matching "
            '{"title": string, "description": string, "config": {...}}.'
        )
        messages = [
            {"role": "system", "content": json_system},
            {"role": "user", "content": user_message},
        ]
        token_limit_kwarg = _token_limit_kwarg(self.provider, max_tokens)
        try:
            try:
                response = self._openai.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    response_format={"type": "json_object"},
                    **token_limit_kwarg,
                )
            except Exception as exc:
                msg = str(exc).lower()
                swapped = _swapped_token_kwarg(exc, token_limit_kwarg, max_tokens)
                if swapped is not None:
                    token_limit_kwarg = swapped
                    response = self._openai.chat.completions.create(
                        model=self.model,
                        messages=messages,
                        response_format={"type": "json_object"},
                        **token_limit_kwarg,
                    )
                elif "response_format" in msg or "json_object" in msg:
                    response = self._openai.chat.completions.create(
                        model=self.model,
                        messages=messages,
                        **token_limit_kwarg,
                    )
                else:
                    raise

            usage = getattr(response, "usage", None)
            self._record_usage(
                "generate_view",
                getattr(usage, "prompt_tokens", 0),
                getattr(usage, "completion_tokens", 0),
            )
            choice = response.choices[0]
            content = getattr(choice.message, "content", None)
            return _extract_json_object(content)
        except Exception as e:
            logger.warning("{} json view fallback failed: {}", self.provider, provider_failure_message(e))
            return None

    def generate_view_config(
        self,
        prompt: str,
        current_config: dict | None = None,
        current_title: str | None = None,
    ) -> dict:
        """Generate and validate a MoneyViewConfig from a natural-language prompt."""
        system_prompt = """You design MoneyView dashboard configurations for Aegis personal finance.
Call the `create_money_view` tool with `title`, optional `description`, and `config` strictly matching this schema:

- `schema_version`: 1
- `global_filters`:
  - `date_range`: one of "7d", "30d", "90d", "6m", "12m", "ytd", or {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}
  - `currency`: optional ISO currency code (max 8 chars)
  - `categories`: array of category strings
  - `exclude_categories`: array of category strings
  - `tags`: array of tag strings
  - `trip_id`: optional string
  - `transaction_type`: "all" | "income" | "expense"
- `category_groups`: optional mapping of group name to list of category names
- `layout`: {"columns": 12}
- `widgets`: 1 to 12 items, each with unique `id` matching `^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$`, `title`, optional `subtitle`, `span` in [4, 6, 8, 12] (rows sum cleanly to 12), `type` in:
  "kpi_card", "bar_chart", "line_area_chart", "donut_chart", "budget_progress", "goal_tracker", "gantt_timeline", "transactions_table", "ai_summary"
  and `query` using:
  - `metric`: "total_income" | "total_expense" | "net_savings" | "savings_rate" | "burn_rate" | "budget_remaining" | "debt_total" | "savings_total"
  - `compare_previous`: boolean
  - `group_by`: "category" | "category_group" | "month" | "week" | "tag" | "trip" | "budget_vs_actual" | "debt" | "investment"
  - `series`: "income_vs_expense" | "net_cashflow" | "cumulative_balance" | "forecast_projection"
  - `granularity`: "day" | "week" | "month"
  - `transaction_type`: "all" | "income" | "expense"
  - `date_range`: optional override preset or {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}
  - `categories`: array of strings
  - `limit`: integer 1..100
  - `sort_by`: "date_desc" | "date_asc" | "amount_desc" | "amount_asc"
  - `forecast_months`: integer 1..24
  - `prompt_focus`: optional string for ai_summary widgets

Omit unused optional fields instead of passing null for arrays or objects."""

        workspace_ctx = self._gather_view_workspace_context()
        ctx_block = json.dumps(workspace_ctx, ensure_ascii=False)

        if isinstance(current_config, dict):
            existing_block = json.dumps(current_config, ensure_ascii=False)
            title_line = (
                f"Current view title: {current_title.strip()}\n"
                if current_title and current_title.strip()
                else ""
            )
            user_message = (
                f"Workspace context:\n{ctx_block}\n\n"
                f"{title_line}"
                f"Current MoneyView config JSON:\n{existing_block}\n\n"
                "Refine and extend this existing MoneyView configuration in place "
                "according to the request below, preserving existing widgets and "
                "filters unless the user asks to remove or replace them:\n\n"
                f"{prompt.strip()}"
            )
        else:
            user_message = (
                f"Workspace context:\n{ctx_block}\n\n"
                "Create a MoneyView dashboard configuration for this request:\n\n"
                f"{prompt.strip()}"
            )

        result = self._call_tool(
            system_prompt,
            user_message,
            VIEW_CONFIG_TOOL,
            operation="generate_view",
            max_tokens=2048,
        )
        if result is None and self.provider in (
            "ollama",
            "custom",
            "openrouter",
            "gemini",
        ):
            result = self._generate_view_json_fallback(
                system_prompt, user_message, max_tokens=2048
            )

        if not isinstance(result, dict):
            raise HTTPException(
                status_code=502,
                detail={
                    "error": "ai_generation_failed",
                    "message": "AI provider did not return a valid view configuration.",
                },
            )

        raw_config = (
            result.get("config") if isinstance(result.get("config"), dict) else result
        )
        normalized_config = _normalize_generated_view_config(raw_config)
        try:
            validated = MoneyViewConfig.model_validate(normalized_config)
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": "invalid_generated_view",
                    "message": f"Generated view configuration failed validation: {exc}",
                },
            ) from exc

        title = (
            str(result.get("title") or "").strip()[:120]
            or (current_title.strip()[:120] if current_title else "")
            or prompt.strip()[:120]
            or "Custom Money View"
        )
        raw_desc = result.get("description")
        description = str(raw_desc).strip() if raw_desc is not None else None
        if description == "":
            description = None

        return {
            "title": title,
            "description": description,
            "config": validated,
            "provider": self.provider,
            "model": self.model,
        }


_VALID_WIDGET_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
_ALLOWED_SPANS = (4, 6, 8, 12)


def _extract_json_object(text: str | None) -> dict | None:
    if not isinstance(text, str) or not text.strip():
        return None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
        cleaned = cleaned.strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return None
    return None


def _normalize_widget_id(raw_id: object, idx: int, seen: set[str]) -> str:
    text = str(raw_id or "").strip()
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", text)
    cleaned = re.sub(r"^[^a-zA-Z0-9]+", "", cleaned)
    if not cleaned:
        cleaned = f"widget_{idx + 1}"
    base = cleaned[:64]
    candidate = base
    suffix = 2
    while candidate in seen or not _VALID_WIDGET_ID_RE.match(candidate):
        tail = f"_{suffix}"
        candidate = f"{base[: 64 - len(tail)]}{tail}"
        suffix += 1
    seen.add(candidate)
    return candidate


def _clean_str_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if v is not None and str(v).strip()]


def _normalize_generated_view_config(raw_config: dict) -> dict:
    if not isinstance(raw_config, dict):
        return raw_config
    cfg = copy.deepcopy(raw_config)

    if cfg.get("schema_version") is None:
        cfg["schema_version"] = 1

    layout = cfg.get("layout")
    if not isinstance(layout, dict) or layout.get("columns") is None:
        cfg["layout"] = {"columns": 12}

    gf = cfg.get("global_filters")
    if gf is None:
        cfg.pop("global_filters", None)
    elif isinstance(gf, dict):
        for list_key in ("categories", "exclude_categories", "tags"):
            if list_key in gf:
                if gf[list_key] is None:
                    gf.pop(list_key)
                else:
                    gf[list_key] = _clean_str_list(gf[list_key])
        for opt_key in ("date_range", "transaction_type", "currency", "trip_id"):
            if opt_key in gf and gf[opt_key] is None:
                gf.pop(opt_key)

    cg = cfg.get("category_groups")
    if cg is None:
        cfg.pop("category_groups", None)
    elif isinstance(cg, dict):
        cfg["category_groups"] = {
            str(k): _clean_str_list(v)
            for k, v in cg.items()
            if k is not None and v is not None
        }

    widgets = cfg.get("widgets")
    if isinstance(widgets, list):
        seen_ids: set[str] = set()
        for idx, w in enumerate(widgets):
            if not isinstance(w, dict):
                continue
            w["id"] = _normalize_widget_id(w.get("id"), idx, seen_ids)
            span = w.get("span")
            if span is None:
                w["span"] = 6
            elif isinstance(span, int) and not isinstance(span, bool):
                if span not in _ALLOWED_SPANS:
                    w["span"] = min(_ALLOWED_SPANS, key=lambda s: (abs(s - span), s))
            query = w.get("query")
            if query is None:
                w["query"] = {}
            elif isinstance(query, dict):
                if "categories" in query:
                    if query["categories"] is None:
                        query.pop("categories")
                    else:
                        query["categories"] = _clean_str_list(query["categories"])
                for k in list(query.keys()):
                    if query[k] is None:
                        query.pop(k)

    return cfg
