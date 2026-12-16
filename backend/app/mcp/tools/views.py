"""MCP tools for config-driven Money Views (YAML/JSON dashboards & presets)."""
from __future__ import annotations

import json
import re
from typing import Any

from mcp import types

from ...models.money_view import MoneyView
from ...schemas.money_view import MoneyViewConfig, MoneyViewSummary
from ...services.view_engine import (
    delete_view_by_slug,
    dump_view_config_text,
    ensure_default_view,
    parse_view_config_text,
    render_view_config,
    upsert_view,
)
from ...services.view_presets import get_preset, list_presets
from ..session import resolve_user_id, session_scope

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _validate_slug(raw: Any) -> str:
    if not isinstance(raw, str) or not _SLUG_RE.match(raw):
        raise ValueError(
            "slug must be 1-64 lowercase alphanumeric characters, hyphens, or underscores, "
            "starting with [a-z0-9]"
        )
    return raw


def _extract_raw_config(view: MoneyView) -> dict[str, Any]:
    raw = getattr(view, "config_json", None)
    if raw is None:
        raw = getattr(view, "config", None)
    if isinstance(raw, MoneyViewConfig):
        return raw.model_dump(mode="json")
    if isinstance(raw, dict):
        return raw
    raise ValueError(f"View {view.slug!r} has invalid stored config")


def _serialize_summary(view: MoneyView) -> dict[str, Any]:
    return json.loads(MoneyViewSummary.model_validate(view).model_dump_json())


def _resolve_inline_config(config_yaml: Any, config: Any) -> MoneyViewConfig:
    if config_yaml is not None and config is not None:
        raise ValueError("Provide either config_yaml or config, not both")
    if config_yaml is not None:
        if not isinstance(config_yaml, str) or not config_yaml.strip():
            raise ValueError("config_yaml must be a non-empty YAML/JSON string")
        return parse_view_config_text(config_yaml, fmt="auto")
    if config is not None:
        return MoneyViewConfig.model_validate(config)
    raise ValueError("Provide either config_yaml or config")


async def list_views(args: dict[str, Any]) -> str:
    """List saved Money Views (provisioning the default view first) and available presets."""
    user_id = resolve_user_id()
    with session_scope() as db:
        ensure_default_view(db, user_id)
        db.commit()
        rows = (
            db.query(MoneyView)
            .filter(MoneyView.user_id == user_id)
            .order_by(MoneyView.is_default.desc(), MoneyView.updated_at.desc())
            .all()
        )
        presets = [
            {
                "id": p.get("id"),
                "slug": p.get("slug"),
                "title": p.get("title"),
                "description": p.get("description"),
            }
            for p in list_presets()
        ]
        return json.dumps(
            {
                "views": [_serialize_summary(v) for v in rows],
                "presets": presets,
            },
            default=str,
        )


async def get_view_config(args: dict[str, Any]) -> str:
    """Return a saved view's metadata plus its YAML or JSON configuration text."""
    slug = _validate_slug(args.get("slug"))
    fmt_raw = args.get("format") or "yaml"
    if not isinstance(fmt_raw, str) or fmt_raw.lower() not in ("yaml", "json"):
        raise ValueError("format must be 'yaml' or 'json'")
    fmt = fmt_raw.lower()

    user_id = resolve_user_id()
    with session_scope() as db:
        view = (
            db.query(MoneyView)
            .filter(MoneyView.user_id == user_id, MoneyView.slug == slug)
            .first()
        )
        if view is None:
            raise ValueError(f"View {slug!r} not found")
        raw_cfg = _extract_raw_config(view)
        config_text = dump_view_config_text(raw_cfg, fmt=fmt)
        payload: dict[str, Any] = {
            **_serialize_summary(view),
            "format": fmt,
            "config_text": config_text,
            "config": raw_cfg,
        }
        if fmt == "yaml":
            payload["yaml"] = config_text
        return json.dumps(payload, default=str)


async def upsert_view_config(args: dict[str, Any]) -> str:
    """Validate YAML/JSON view config, upsert by slug, and return summary + YAML."""
    slug = _validate_slug(args.get("slug"))
    title_raw = args.get("title")
    if not isinstance(title_raw, str) or not title_raw.strip():
        raise ValueError("title is required")
    title = title_raw.strip()
    if len(title) > 120:
        raise ValueError("title must be at most 120 characters")

    description = args.get("description")
    if description is not None and not isinstance(description, str):
        raise ValueError("description must be a string")
    is_default = bool(args.get("is_default", False))

    cfg = _resolve_inline_config(args.get("config_yaml"), args.get("config"))

    user_id = resolve_user_id()
    with session_scope() as db:
        view = upsert_view(
            db,
            user_id,
            slug=slug,
            title=title,
            config=cfg,
            description=description,
            is_default=is_default,
        )
        db.commit()
        db.refresh(view)
        yaml_text = dump_view_config_text(cfg, fmt="yaml")
        return json.dumps(
            {
                **_serialize_summary(view),
                "yaml": yaml_text,
                "config": cfg.model_dump(mode="json"),
            },
            default=str,
        )


async def delete_view(args: dict[str, Any]) -> str:
    """Delete a saved Money View by slug."""
    slug = _validate_slug(args.get("slug"))
    user_id = resolve_user_id()
    with session_scope() as db:
        deleted = delete_view_by_slug(db, user_id, slug)
        if not deleted:
            raise ValueError(f"View {slug!r} not found")
        db.commit()
        return json.dumps({"deleted": True, "slug": slug})


async def preview_view_data(args: dict[str, Any]) -> str:
    """Compute live KPIs and chart payloads for a YAML/dict config, saved slug, or default view."""
    config_yaml = args.get("config_yaml")
    config = args.get("config")
    slug_raw = args.get("slug")

    inline_cfg: MoneyViewConfig | None = None
    if config_yaml is not None or config is not None:
        inline_cfg = _resolve_inline_config(config_yaml, config)

    user_id = resolve_user_id()
    with session_scope() as db:
        view_meta: dict[str, str] | None = None
        if inline_cfg is not None:
            cfg = inline_cfg
        elif slug_raw is not None:
            slug = _validate_slug(slug_raw)
            view = (
                db.query(MoneyView)
                .filter(MoneyView.user_id == user_id, MoneyView.slug == slug)
                .first()
            )
            if view is None:
                raise ValueError(f"View {slug!r} not found")
            cfg = MoneyViewConfig.model_validate(_extract_raw_config(view))
            view_meta = {"slug": view.slug, "title": view.title}
        else:
            view = (
                db.query(MoneyView)
                .filter(MoneyView.user_id == user_id, MoneyView.is_default.is_(True))
                .first()
            )
            if view is None:
                view = ensure_default_view(db, user_id)
                db.commit()
            cfg = MoneyViewConfig.model_validate(_extract_raw_config(view))
            view_meta = {"slug": view.slug, "title": view.title}

        rendered = render_view_config(db, user_id, cfg)
        if view_meta and "slug" not in rendered:
            rendered = {**view_meta, **rendered}
        return json.dumps(rendered, default=str)


async def apply_view_preset(args: dict[str, Any]) -> str:
    """Save one of the built-in Money View presets into the user's saved views."""
    preset_id = args.get("preset_id")
    if not isinstance(preset_id, str) or not preset_id.strip():
        raise ValueError("preset_id is required")
    preset = get_preset(preset_id.strip())
    if preset is None:
        raise ValueError(f"Preset {preset_id!r} not found")

    target_slug = _validate_slug(args.get("slug") or preset["slug"])
    set_default = bool(args.get("set_default", False))
    cfg = MoneyViewConfig.model_validate(preset["config"])

    user_id = resolve_user_id()
    with session_scope() as db:
        view = upsert_view(
            db,
            user_id,
            slug=target_slug,
            title=preset["title"],
            config=cfg,
            description=preset.get("description"),
            is_default=set_default,
            create_only=True,
        )
        db.commit()
        db.refresh(view)
        yaml_text = dump_view_config_text(cfg, fmt="yaml")
        return json.dumps(
            {
                **_serialize_summary(view),
                "preset_id": preset["id"],
                "yaml": yaml_text,
                "config": cfg.model_dump(mode="json"),
            },
            default=str,
        )


TOOLS = [
    types.Tool(
        name="list_views",
        description=(
            "List the user's saved Money Views (creating a default view if none exists) "
            "along with available built-in view presets."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="get_view_config",
        description="Fetch a saved Money View's metadata and YAML or JSON config text by slug.",
        inputSchema={
            "type": "object",
            "properties": {
                "slug": {"type": "string"},
                "format": {"type": "string", "enum": ["yaml", "json"], "default": "yaml"},
            },
            "required": ["slug"],
        },
    ),
    types.Tool(
        name="upsert_view_config",
        description=(
            "Create or update a Money View from a YAML string (`config_yaml`) or JSON object "
            "(`config`). Validates against MoneyViewConfig and returns saved summary + YAML."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "slug": {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]{0,63}$"},
                "title": {"type": "string", "minLength": 1, "maxLength": 120},
                "config_yaml": {"type": "string"},
                "config": {"type": "object"},
                "description": {"type": "string"},
                "is_default": {"type": "boolean", "default": False},
            },
            "required": ["slug", "title"],
        },
    ),
    types.Tool(
        name="delete_view",
        description="Delete a saved Money View by slug.",
        inputSchema={
            "type": "object",
            "properties": {
                "slug": {"type": "string"},
            },
            "required": ["slug"],
        },
    ),
    types.Tool(
        name="preview_view_data",
        description=(
            "Render live KPI and chart data for a view config (`config_yaml` or `config`), "
            "a saved `slug`, or the user's default view so you can verify computed outputs."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "slug": {"type": "string"},
                "config_yaml": {"type": "string"},
                "config": {"type": "object"},
            },
        },
    ),
    types.Tool(
        name="apply_view_preset",
        description=(
            "Apply a built-in Money View preset by `preset_id`, optionally customizing `slug` "
            "or marking it as the default view (`set_default`)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "preset_id": {"type": "string"},
                "slug": {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]{0,63}$"},
                "set_default": {"type": "boolean", "default": False},
            },
            "required": ["preset_id"],
        },
    ),
]


HANDLERS = {
    "list_views": list_views,
    "get_view_config": get_view_config,
    "upsert_view_config": upsert_view_config,
    "delete_view": delete_view,
    "preview_view_data": preview_view_data,
    "apply_view_preset": apply_view_preset,
}
