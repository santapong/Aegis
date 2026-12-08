import json
import re
from collections.abc import Mapping
from datetime import timedelta
from functools import lru_cache
from typing import TypedDict

import anthropic
from fastapi import HTTPException
from loguru import logger
from openai import OpenAI
from pydantic import ValidationError
from sqlalchemy import case, func as sa_func
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models.plan import Plan, PlanStatus
from ..models.transaction import Transaction, TransactionType
from ..models.ai_recommendation import AIRecommendation, ActionType
from ..models.ai_usage import AIUsage
from ..models.user_preferences import UserPreferences
from ..models.user_secret import (
    PROVIDER_SECRET_KEYS,
    SECRET_AI_PROVIDER_KEY,
    UserSecret,
)
from ..schemas.money_view import MoneyViewConfig
from .secrets import decrypt
from .finance_reads import financial_today, cutover_active, report


# SDK clients hold an httpx connection pool; constructing one per request
# costs a TLS handshake on every AI call. Cache per credential set so the
# pool is reused across requests (and across AIEngine instances).
# Groq (gsk_), Anthropic (sk-ant-), OpenAI-style (sk-proj- / sk-) and generic
# long opaque tokens. Deliberately broad: a false positive costs log
# readability, a false negative leaks a credential.
_SECRET_PATTERN = re.compile(
    r"\b(?:gsk_[A-Za-z0-9\-_]{16,}|sk-proj-[A-Za-z0-9\-_]{16,}|sk-ant-[A-Za-z0-9\-_]{16,}|sk-[A-Za-z0-9\-_]{16,})\b"
)


@lru_cache(maxsize=4)
def _cached_anthropic_client(api_key: str, timeout: float) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=api_key, timeout=timeout)


@lru_cache(maxsize=4)
def _cached_openai_client(api_key: str, base_url: str, timeout: float) -> OpenAI:
    return OpenAI(api_key=api_key, base_url=base_url, timeout=timeout)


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


def _extract_anthropic_tool_input(response, tool_name: str) -> dict | None:
    for block in response.content:
        if block.type == "tool_use" and block.name == tool_name:
            return block.input
    return None


def _env_api_key_for(provider: str, settings=None) -> str | None:
    s = settings or get_settings()
    raw = {
        "openai": s.openai_api_key,
        "anthropic": s.anthropic_api_key,
        "typhoon": s.typhoon_api_key,
        "groq": s.groq_api_key,
    }.get(provider, "")
    return raw or None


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
        "typhoon": settings.typhoon_model,
        "groq": settings.groq_model,
    }.get(provider, "")
    return provider, default_model


def _lookup_user_preferences(
    db: Session | None, user_id: str | None
) -> tuple[str | None, str | None]:
    """Read (ai_provider, ai_model) safely, degrading to (None, None) on DB error."""
    if db is None or not user_id:
        return None, None
    try:
        row = (
            db.query(UserPreferences.ai_provider, UserPreferences.ai_model)
            .filter(UserPreferences.user_id == user_id)
            .first()
        )
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("preferences lookup failed, using env config: {}", e)
        return None, None
    if row is None:
        return None, None
    return (row[0] or None), (row[1] or None)


def _lookup_stored_secret(
    db: Session | None, user_id: str | None, provider: str
) -> str | None:
    """Resolve stored API key for `provider`, falling back to legacy key slot."""
    if db is None or not user_id:
        return None
    provider_key_name = PROVIDER_SECRET_KEYS.get(provider)
    key_names = (
        [provider_key_name, SECRET_AI_PROVIDER_KEY]
        if provider_key_name
        else [SECRET_AI_PROVIDER_KEY]
    )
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


def resolve_user_ai_config(
    db: Session | None, user_id: str | None
) -> tuple[str, str, str | None]:
    """Return `(provider, model, api_key)` for `user_id`, degrading safely."""
    settings = get_settings()
    pref_provider, pref_model = _lookup_user_preferences(db, user_id)
    provider, default_model = configured_provider_and_model(pref_provider)
    model = pref_model or default_model
    api_key = _lookup_stored_secret(db, user_id, provider) or _env_api_key_for(
        provider, settings
    )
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
)


def _normalise_openai_model(m, provider: str | None = None) -> ProviderModel:
    """Map an OpenAI-compatible model object to our shape.

    Groq returns considerably more than the OpenAI spec requires —
    `supported_features` and a per-token `pricing` block. Typhoon and OpenAI
    may return neither. Everything here is therefore optional-with-fallback
    rather than assumed present, and OpenAI non-chat/non-tool model families
    are explicitly disqualified by ID.
    """
    if hasattr(m, "model_dump"):
        raw = m.model_dump()
    elif isinstance(m, Mapping):
        raw = dict(m)
    else:
        raw = vars(m)

    model_id = raw.get("id", "")
    features = raw.get("supported_features")
    supports_tools = "tools" in features if isinstance(features, list) else None

    # Modality is a *separate* signal from features, and both are needed.
    # Groq's speech models (whisper: audio->transcription, orpheus:
    # text->speech) publish no `supported_features` at all, so a
    # features-only filter lets them through; conversely groq/compound is
    # text->text but lists no `tools`, so a modality-only filter lets *it*
    # through. Verified against the live catalog.
    ins, outs = raw.get("input_modalities"), raw.get("output_modalities")
    if isinstance(ins, list) and isinstance(outs, list):
        is_text_to_text = "text" in ins and "text" in outs
    else:
        is_text_to_text = None

    if provider == "openai":
        model_id_lower = model_id.lower()
        if any(tok in model_id_lower for tok in _OPENAI_NON_CHAT_TOKENS):
            is_text_to_text = False
            supports_tools = False
        elif model_id_lower.startswith(
            ("gpt-4", "gpt-5", "o3", "o4", "o1", "gpt-3.5", "chatgpt-4o")
        ):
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
) -> list[ProviderModel]:
    """Models the effective provider currently offers, with capability and
    pricing metadata where the provider publishes it.

    All four providers expose a model-list endpoint — Anthropic natively,
    OpenAI, Typhoon and Groq through the OpenAI-compatible route.
    Fetching rather than hard-coding is the point: a retired model disappears
    from the picker instead of 404-ing at request time, which is the failure
    mode that put a dated snapshot in `config.py` in the first place.

    Raises on transport/auth failure. The caller decides how to degrade —
    see `GET /api/ai/models`.
    """
    settings = get_settings()
    eff_provider = provider or settings.ai_provider
    timeout_s = 10.0  # a dropdown must not hang the settings page

    if eff_provider == "anthropic":
        key = api_key if api_key is not None else settings.anthropic_api_key
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        client = _cached_anthropic_client(key, timeout_s)
        # Every Claude model on the Messages API supports tool use, and the
        # models endpoint publishes no pricing.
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

    if eff_provider == "openai":
        key = api_key if api_key is not None else settings.openai_api_key
        base = settings.openai_base_url
        env_var = "OPENAI_API_KEY"
    elif eff_provider == "typhoon":
        key = api_key if api_key is not None else settings.typhoon_api_key
        base = settings.typhoon_base_url
        env_var = "TYPHOON_API_KEY"
    elif eff_provider == "groq":
        key = api_key if api_key is not None else settings.groq_api_key
        base = settings.groq_base_url
        env_var = "GROQ_API_KEY"
    else:
        raise RuntimeError(f"Unknown AI_PROVIDER {eff_provider!r}")

    if not key:
        raise RuntimeError(f"{env_var} is not set")
    client = _cached_openai_client(key, base, timeout_s)
    return [
        _normalise_openai_model(m, provider=eff_provider)
        for m in client.models.list().data
    ]


def usable_models(models: list[ProviderModel]) -> list[ProviderModel]:
    """Drop models that cannot serve /api/ai/*.

    Two independent disqualifiers, because neither alone is sufficient
    (verified against Groq's live catalog):

    * **Not text-to-text.** `whisper-*` is audio->transcription and
      `orpheus-*` is text->speech. Neither publishes `supported_features`, so
      a features-only filter would let both through.
    * **No tool support.** `groq/compound` and `allam-2-7b` are text-to-text
      but list only `json_mode`. Aegis pins `tool_choice` to a single tool, so
      these fail silently into the placeholder recommendation.

    Each check is tri-state and only an explicit False disqualifies: a
    provider that publishes no metadata at all (Typhoon) keeps its whole
    catalog. Hiding a usable model is the worse failure.
    """
    return [
        m
        for m in models
        if m["supports_tools"] is not False and m["is_text_to_text"] is not False
    ]


class AIEngine:
    """Provider-agnostic AI engine.

    Selects between `openai`, `anthropic`, `typhoon`, and `groq` via user
    preferences with fallback to settings.ai_provider. OpenAI, Typhoon, and
    Groq use the OpenAI-compatible chat-completions API; only the base_url,
    api key, token-limit param, and default model differ.
    """

    def __init__(self, db: Session, user_id: str | None = None):
        settings = get_settings()
        self.db = db
        self.user_id = user_id
        self.provider = self._stored_provider_override() or settings.ai_provider

        # 30 s is plenty for a single completion under normal load; the
        # SDK default (10 min) lets a hung upstream pin a uvicorn worker
        # for the whole request lifetime.
        ai_timeout_s = 30.0

        # Resolution order is stored secret -> env. An operator who never
        # opens Settings keeps their .env behaviour untouched, and clearing
        # the stored key falls straight back to it.
        stored_key = self._stored_provider_key()

        if self.provider == "openai":
            api_key = stored_key or settings.openai_api_key
            if not api_key:
                self._raise_unconfigured("OPENAI_API_KEY")
            self._anthropic = None
            self._openai = _cached_openai_client(
                api_key, settings.openai_base_url, ai_timeout_s
            )
            self.model = settings.openai_model
        elif self.provider == "anthropic":
            api_key = stored_key or settings.anthropic_api_key
            if not api_key:
                self._raise_unconfigured("ANTHROPIC_API_KEY")
            self._anthropic = _cached_anthropic_client(api_key, ai_timeout_s)
            self._openai = None
            self.model = settings.ai_model
        elif self.provider == "typhoon":
            api_key = stored_key or settings.typhoon_api_key
            if not api_key:
                self._raise_unconfigured("TYPHOON_API_KEY")
            self._anthropic = None
            self._openai = _cached_openai_client(
                api_key, settings.typhoon_base_url, ai_timeout_s
            )
            self.model = settings.typhoon_model
        elif self.provider == "groq":
            api_key = stored_key or settings.groq_api_key
            if not api_key:
                self._raise_unconfigured("GROQ_API_KEY")
            self._anthropic = None
            self._openai = _cached_openai_client(
                api_key, settings.groq_base_url, ai_timeout_s
            )
            self.model = settings.groq_model
        else:
            raise HTTPException(
                status_code=500,
                detail={
                    "error": "ai_provider_invalid",
                    "message": f"Unknown AI_PROVIDER {self.provider!r}.",
                },
            )

        # A stored preference overrides the env default. Resolved here, after
        # the per-provider branch has set the env-derived fallback, so an
        # unset preference leaves `self.model` exactly as it was before the
        # picker existed.
        #
        # Note this reads the DB on every AIEngine construction — one indexed
        # lookup on a one-row-per-user table, against an AI call that takes
        # seconds. Caching it would need invalidation on every preferences
        # PUT for no measurable gain.
        override = self._stored_model_override()
        if override:
            self.model = override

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
    ) -> dict | None:
        """Force a single tool call and return its parsed input dict, or None on failure.

        Also meters the call. `operation` names the entry point so usage can be
        attributed; it is metadata only and never reaches the provider.
        """
        if self.provider == "anthropic":
            try:
                response = self._anthropic.messages.create(
                    model=self.model,
                    max_tokens=1024,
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
                logger.warning("anthropic tool call failed: {}", _redact(str(e)))
                return None

        # OpenAI & OpenAI-compatible (openai, typhoon, groq) — function calling
        openai_tool = {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "parameters": tool["input_schema"],
            },
        }
        token_limit_kwarg = (
            {"max_completion_tokens": 1024}
            if self.provider == "openai"
            else {"max_tokens": 1024}
        )
        try:
            response = self._openai.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_message},
                ],
                tools=[openai_tool],
                tool_choice={"type": "function", "function": {"name": tool["name"]}},
                **token_limit_kwarg,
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
                    return json.loads(tc.function.arguments)
            return None
        except Exception as e:
            logger.warning("{} tool call failed: {}", self.provider, _redact(str(e)))
            return None

    def _gather_context(self, days: int = 90) -> dict:
        cutoff = financial_today(self.db, self.user_id) - timedelta(days=days)

        if self.user_id and cutover_active(self.db, self.user_id):
            exact = report(
                self.db, self.user_id, cutoff, financial_today(self.db, self.user_id)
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
                        "category": p.category.value,
                        "status": p.status.value,
                        "progress": p.progress,
                    }
                    for p in plans
                ],
                "transaction_count": len(exact["transactions"]),
                "unverified_legacy_history_excluded": exact["unverified_legacy_count"],
            }

        txn_filters = [Transaction.date >= cutoff]
        plans_q = self.db.query(Plan).filter(
            Plan.status.in_([PlanStatus.planned, PlanStatus.in_progress])
        )
        if self.user_id:
            txn_filters.append(
                (Transaction.user_id == self.user_id)
                & Transaction.workspace_id.is_(None)
            )
            plans_q = plans_q.filter(Plan.user_id == self.user_id)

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
        return forecast

    def generate_view_config(self, prompt: str) -> dict:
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

        user_message = (
            "Create a MoneyView dashboard configuration for this request:\n\n"
            f"{prompt.strip()}"
        )
        result = self._call_tool(
            system_prompt, user_message, VIEW_CONFIG_TOOL, operation="generate_view"
        )
        if not isinstance(result, dict):
            raise HTTPException(
                status_code=502,
                detail={
                    "error": "ai_generation_failed",
                    "message": "AI provider did not return a valid view configuration.",
                },
            )

        raw_config = result.get("config") if isinstance(result.get("config"), dict) else result
        try:
            validated = MoneyViewConfig.model_validate(raw_config)
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": "invalid_generated_view",
                    "message": f"Generated view configuration failed validation: {exc}",
                },
            ) from exc

        title = str(result.get("title") or "").strip()[:120] or prompt.strip()[:120] or "Custom Money View"
        raw_desc = result.get("description")
        description = str(raw_desc).strip() if raw_desc is not None else None
        if description == "":
            description = None

        return {
            "title": title,
            "description": description,
            "config": validated,
        }
