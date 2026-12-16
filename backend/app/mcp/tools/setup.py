"""MCP tools for preferences and atomic workspace bootstrapping."""
from __future__ import annotations

import json
import re
from typing import Any

from mcp import types
from sqlalchemy.orm import Session

from ...cache import invalidate_user_all
from ...config import SUPPORTED_AI_PROVIDERS
from ...models.budget import Budget
from ...models.debt import Debt
from ...models.money_view import MoneyView
from ...models.plan import Plan
from ...models.savings_goal import SavingsGoal
from ...models.trip import Trip
from ...models.user_preferences import UserPreferences
from ...schemas.budget import BudgetCreate
from ...schemas.debt import DebtCreate
from ...schemas.money_view import MoneyViewConfig
from ...schemas.plan import PlanCreate
from ...schemas.savings_goal import SavingsGoalCreate
from ...schemas.user_preferences import UserPreferencesUpdate
from ...services.ai_endpoints import validate_preference_change
from ...services.view_engine import parse_view_config_text
from ..schemas import pydantic_to_mcp_schema
from ..session import resolve_user_id, session_scope

_PREF_FIELDS = frozenset(
    {
        "currency",
        "default_date_range_days",
        "items_per_page",
        "ai_auto_suggestions",
        "ai_provider",
        "ai_model",
        "ai_base_url",
    }
)
_NON_NULLABLE_PREF_FIELDS = frozenset(
    {"currency", "default_date_range_days", "items_per_page", "ai_auto_suggestions"}
)
_VALID_AI_PROVIDERS = ("", *SUPPORTED_AI_PROVIDERS)
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _serialize_preferences(prefs: UserPreferences) -> dict[str, Any]:
    return {
        "currency": prefs.currency,
        "default_date_range_days": prefs.default_date_range_days,
        "items_per_page": prefs.items_per_page,
        "ai_auto_suggestions": prefs.ai_auto_suggestions,
        "ai_provider": getattr(prefs, "ai_provider", None),
        "ai_model": prefs.ai_model,
        "ai_base_url": getattr(prefs, "ai_base_url", None),
    }


def _validate_preferences_payload(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("preferences must be a JSON object")

    unknown = set(raw.keys()) - _PREF_FIELDS
    if unknown:
        raise ValueError(f"Unknown preference field(s): {sorted(unknown)}")

    base_payload = {k: v for k, v in raw.items() if k != "ai_provider"}
    parsed = UserPreferencesUpdate.model_validate(base_payload)
    data = parsed.model_dump(exclude_unset=True)

    for key in _NON_NULLABLE_PREF_FIELDS:
        if key in data and data[key] is None:
            raise ValueError(f"{key} cannot be null")
    if "currency" in data:
        stripped = data["currency"].strip()
        if not stripped:
            raise ValueError("currency cannot be empty")
        data["currency"] = stripped
    if data.get("ai_model") == "":
        data["ai_model"] = None
    if data.get("ai_base_url") == "":
        data["ai_base_url"] = None

    if "ai_provider" in raw:
        prov = raw["ai_provider"]
        if prov is None:
            data["ai_provider"] = None
        elif not isinstance(prov, str) or prov not in _VALID_AI_PROVIDERS:
            raise ValueError(
                f"ai_provider must be one of {_VALID_AI_PROVIDERS!r}, got {prov!r}"
            )
        else:
            data["ai_provider"] = None if prov == "" else prov

    return data


def _apply_preferences(
    db: Session, user_id: str, updates: dict[str, Any]
) -> UserPreferences:
    prefs = (
        db.query(UserPreferences)
        .filter(UserPreferences.user_id == user_id)
        .first()
    )
    if prefs is None:
        prefs = UserPreferences(user_id=user_id)
        db.add(prefs)

    validate_preference_change(updates, prefs.ai_provider)
    for key, val in updates.items():
        if key == "ai_provider" and not hasattr(UserPreferences, "ai_provider"):
            continue
        setattr(prefs, key, val)
    return prefs


def _validate_view_spec(item: Any, idx: int) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ValueError(f"views[{idx}] must be an object")

    slug = item.get("slug")
    if not isinstance(slug, str) or not _SLUG_RE.match(slug):
        raise ValueError(
            f"views[{idx}].slug must match ^[a-z0-9][a-z0-9_-]{{0,63}}$"
        )

    title_raw = item.get("title")
    if not isinstance(title_raw, str) or not title_raw.strip():
        raise ValueError(f"views[{idx}].title is required")
    title = title_raw.strip()
    if len(title) > 120:
        raise ValueError(f"views[{idx}].title must be at most 120 characters")

    description = item.get("description")
    if description is not None and not isinstance(description, str):
        raise ValueError(f"views[{idx}].description must be a string")

    is_default = item.get("is_default")
    if is_default is not None and not isinstance(is_default, bool):
        raise ValueError(f"views[{idx}].is_default must be a boolean")

    config_yaml = item.get("config_yaml")
    config = item.get("config")
    if config_yaml is not None and config is not None:
        raise ValueError(
            f"views[{idx}] must provide either config_yaml or config, not both"
        )
    if config_yaml is not None:
        if not isinstance(config_yaml, str) or not config_yaml.strip():
            raise ValueError(f"views[{idx}].config_yaml must be a non-empty string")
        cfg = parse_view_config_text(config_yaml, fmt="auto")
    elif config is not None:
        cfg = MoneyViewConfig.model_validate(config)
    else:
        raise ValueError(
            f"views[{idx}] must provide either config_yaml or config"
        )

    return {
        "slug": slug,
        "title": title,
        "description": description,
        "is_default": is_default,
        "config": cfg,
    }


def _validate_list(args: dict[str, Any], key: str) -> list[Any]:
    raw = args.get(key)
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"{key} must be a list")
    return raw


async def get_preferences(args: dict[str, Any]) -> str:
    """Return non-secret user preferences (auto-creating defaults if absent)."""
    user_id = resolve_user_id()
    with session_scope() as db:
        prefs = (
            db.query(UserPreferences)
            .filter(UserPreferences.user_id == user_id)
            .first()
        )
        if prefs is None:
            prefs = UserPreferences(user_id=user_id)
            db.add(prefs)
            db.commit()
            db.refresh(prefs)
        return json.dumps(_serialize_preferences(prefs))


async def update_preferences(args: dict[str, Any]) -> str:
    """Update non-secret user preferences, validating and normalizing ai_provider."""
    updates = _validate_preferences_payload(args)
    user_id = resolve_user_id()
    with session_scope() as db:
        prefs = _apply_preferences(db, user_id, updates)
        db.commit()
        db.refresh(prefs)
        return json.dumps(_serialize_preferences(prefs))


async def bulk_setup_workspace(args: dict[str, Any]) -> str:
    """Validate and atomically provision preferences, budgets, goals, debts, plans, and views."""
    dry_run_raw = args.get("dry_run", False)
    if not isinstance(dry_run_raw, bool):
        raise ValueError("dry_run must be a boolean")
    dry_run = dry_run_raw

    # Phase 1: Validate ALL inputs completely before opening any write transaction.
    prefs_updates: dict[str, Any] | None = None
    if args.get("preferences") is not None:
        prefs_updates = _validate_preferences_payload(args["preferences"])

    budgets = [BudgetCreate.model_validate(b) for b in _validate_list(args, "budgets")]
    goals = [
        SavingsGoalCreate.model_validate(g)
        for g in _validate_list(args, "savings_goals")
    ]
    debts = [DebtCreate.model_validate(d) for d in _validate_list(args, "debts")]
    plans = [PlanCreate.model_validate(p) for p in _validate_list(args, "plans")]

    views: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()
    for idx, item in enumerate(_validate_list(args, "views")):
        spec = _validate_view_spec(item, idx)
        if spec["slug"] in seen_slugs:
            raise ValueError(f"Duplicate view slug {spec['slug']!r} in views list")
        seen_slugs.add(spec["slug"])
        views.append(spec)

    user_id = resolve_user_id()

    if dry_run:
        if prefs_updates and prefs_updates.get("ai_base_url"):
            with session_scope() as db:
                prior = db.query(UserPreferences.ai_provider).filter_by(user_id=user_id).scalar()
                validate_preference_change(prefs_updates, prior)
        return json.dumps(
            {
                "dry_run": True,
                "validated": True,
                "summary": {
                    "preferences_fields": (
                        sorted(prefs_updates.keys()) if prefs_updates is not None else []
                    ),
                    "counts": {
                        "preferences": 1 if prefs_updates is not None else 0,
                        "budgets": len(budgets),
                        "savings_goals": len(goals),
                        "debts": len(debts),
                        "plans": len(plans),
                        "views": len(views),
                    },
                    "view_slugs": [v["slug"] for v in views],
                },
            },
            default=str,
        )

    # Phase 2: Apply all mutations inside a single transaction (flush + single commit).
    with session_scope() as db:
        try:
            prefs_row: UserPreferences | None = None
            if prefs_updates is not None:
                prefs_row = _apply_preferences(db, user_id, prefs_updates)
                db.flush()

            budget_ids: list[str] = []
            for b_payload in budgets:
                if b_payload.trip_id:
                    owned = (
                        db.query(Trip.id)
                        .filter(
                            Trip.id == b_payload.trip_id, Trip.user_id == user_id
                        )
                        .first()
                    )
                    if not owned:
                        raise ValueError(f"Trip {b_payload.trip_id} not found")
                row = Budget(**b_payload.model_dump(), user_id=user_id)
                db.add(row)
                db.flush()
                budget_ids.append(row.id)

            goal_ids: list[str] = []
            for g_payload in goals:
                row = SavingsGoal(**g_payload.model_dump(), user_id=user_id)
                db.add(row)
                db.flush()
                goal_ids.append(row.id)

            debt_ids: list[str] = []
            for d_payload in debts:
                row = Debt(**d_payload.model_dump(), user_id=user_id)
                db.add(row)
                db.flush()
                debt_ids.append(row.id)

            plan_ids: list[str] = []
            for p_payload in plans:
                if p_payload.parent_id:
                    parent_owned = (
                        db.query(Plan.id)
                        .filter(
                            Plan.id == p_payload.parent_id, Plan.user_id == user_id
                        )
                        .first()
                    )
                    if not parent_owned:
                        raise ValueError(
                            f"Parent plan {p_payload.parent_id} not found"
                        )
                row = Plan(**p_payload.model_dump(), user_id=user_id)
                db.add(row)
                db.flush()
                plan_ids.append(row.id)

            view_results: list[dict[str, str]] = []
            has_config_json = hasattr(MoneyView, "config_json")
            for v_spec in views:
                cfg_dict = v_spec["config"].model_dump(mode="json")
                if v_spec["is_default"] is True:
                    db.query(MoneyView).filter(
                        MoneyView.user_id == user_id,
                        MoneyView.is_default.is_(True),
                    ).update({"is_default": False}, synchronize_session="fetch")

                existing = (
                    db.query(MoneyView)
                    .filter(
                        MoneyView.user_id == user_id,
                        MoneyView.slug == v_spec["slug"],
                    )
                    .first()
                )
                if existing is not None:
                    existing.title = v_spec["title"]
                    existing.description = v_spec["description"]
                    existing.schema_version = v_spec["config"].schema_version
                    if v_spec["is_default"] is not None:
                        existing.is_default = v_spec["is_default"]
                    if has_config_json:
                        existing.config_json = cfg_dict
                    else:
                        existing.config = cfg_dict
                    db_view = existing
                else:
                    view_kwargs: dict[str, Any] = {
                        "user_id": user_id,
                        "slug": v_spec["slug"],
                        "title": v_spec["title"],
                        "description": v_spec["description"],
                        "is_default": bool(v_spec["is_default"]),
                        "schema_version": v_spec["config"].schema_version,
                    }
                    if has_config_json:
                        view_kwargs["config_json"] = cfg_dict
                    else:
                        view_kwargs["config"] = cfg_dict
                    db_view = MoneyView(**view_kwargs)
                    db.add(db_view)

                db.flush()
                view_results.append({"id": db_view.id, "slug": db_view.slug})

            db.flush()
            db.commit()
            invalidate_user_all(user_id)
        except Exception:
            db.rollback()
            raise

        return json.dumps(
            {
                "dry_run": False,
                "validated": True,
                "preferences_updated": prefs_row is not None,
                "preferences": (
                    _serialize_preferences(prefs_row) if prefs_row is not None else None
                ),
                "budgets": budget_ids,
                "savings_goals": goal_ids,
                "debts": debt_ids,
                "plans": plan_ids,
                "views": view_results,
                "view_slugs": [v["slug"] for v in view_results],
            },
            default=str,
        )


TOOLS = [
    types.Tool(
        name="get_preferences",
        description=(
            "Get the authenticated user's non-secret preferences (currency, "
            "default_date_range_days, items_per_page, ai_auto_suggestions, ai_provider, ai_model)."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="update_preferences",
        description=(
            "Update user preferences (currency, default_date_range_days, items_per_page, "
            "ai_auto_suggestions, ai_provider, ai_model). Pass '' to clear ai_provider or ai_model."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                **pydantic_to_mcp_schema(UserPreferencesUpdate).get("properties", {}),
                "ai_provider": {
                    "type": "string",
                    "enum": ["", "openai", "anthropic", "typhoon", "groq"],
                },
            },
        },
    ),
    types.Tool(
        name="bulk_setup_workspace",
        description=(
            "Validate and atomically bootstrap an Aegis workspace (preferences, budgets, "
            "savings_goals, debts, plans, and YAML/JSON views). Set dry_run=true to validate "
            "all inputs and inspect the summary without writing to the database."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "dry_run": {"type": "boolean", "default": False},
                "preferences": {
                    "type": "object",
                    "properties": {
                        **pydantic_to_mcp_schema(UserPreferencesUpdate).get(
                            "properties", {}
                        ),
                        "ai_provider": {
                            "type": "string",
                            "enum": ["", "openai", "anthropic", "typhoon", "groq"],
                        },
                    },
                },
                "budgets": {
                    "type": "array",
                    "items": pydantic_to_mcp_schema(BudgetCreate),
                },
                "savings_goals": {
                    "type": "array",
                    "items": pydantic_to_mcp_schema(SavingsGoalCreate),
                },
                "debts": {
                    "type": "array",
                    "items": pydantic_to_mcp_schema(DebtCreate),
                },
                "plans": {
                    "type": "array",
                    "items": pydantic_to_mcp_schema(PlanCreate),
                },
                "views": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "slug": {
                                "type": "string",
                                "pattern": "^[a-z0-9][a-z0-9_-]{0,63}$",
                            },
                            "title": {
                                "type": "string",
                                "minLength": 1,
                                "maxLength": 120,
                            },
                            "description": {"type": "string"},
                            "is_default": {"type": "boolean", "default": False},
                            "config_yaml": {"type": "string"},
                            "config": {"type": "object"},
                        },
                        "required": ["slug", "title"],
                    },
                },
            },
        },
    ),
]


HANDLERS = {
    "get_preferences": get_preferences,
    "update_preferences": update_preferences,
    "bulk_setup_workspace": bulk_setup_workspace,
}
