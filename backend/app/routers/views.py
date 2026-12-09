"""Router for config-driven YAML/JSON money views."""
from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models.money_view import MoneyView
from ..models.user import User
from ..schemas.money_view import (
    MoneyViewConfig,
    MoneyViewCreateRequest,
    MoneyViewResponse,
    MoneyViewSummary,
    MoneyViewUpsertRequest,
    MoneyViewValidateRequest,
    MoneyViewValidateResponse,
    MoneyViewValidationError,
    RenderedViewResponse,
    ViewPresetResponse,
)
from ..services.view_engine import (
    delete_view_by_slug,
    dump_view_config_text,
    ensure_default_view,
    render_view_config,
    serialize_view_response,
    upsert_view,
    validate_view_input,
)
from ..services.view_presets import get_preset, list_presets

router = APIRouter(prefix="/api/views", tags=["views"])

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class PresetApplyRequest(BaseModel):
    slug: str | None = None
    set_default: bool | None = None


class MoneyViewPreviewRequest(BaseModel):
    title: str | None = None
    description: str | None = None
    config: MoneyViewConfig | None = None
    raw: str | None = None
    format: Literal["auto", "yaml", "json"] = "auto"


def _resolve_config_from_request(req: MoneyViewUpsertRequest) -> MoneyViewConfig:
    if req.raw is not None:
        ok, cfg, errors = validate_view_input(raw=req.raw, fmt=req.format)
        if not ok or cfg is None:
            raise HTTPException(status_code=422, detail={"errors": errors})
        return cfg
    if req.config is not None:
        return req.config
    raise HTTPException(
        status_code=422,
        detail={
            "errors": [{"loc": "input", "message": "Provide either 'config' or 'raw'"}]
        },
    )


def _get_user_view_or_404(db: Session, user_id: str, slug: str) -> MoneyView:
    view = (
        db.query(MoneyView)
        .filter(MoneyView.user_id == user_id, MoneyView.slug == slug)
        .first()
    )
    if view is None and slug == "overview":
        has_any = (
            db.query(MoneyView.id).filter(MoneyView.user_id == user_id).first()
            is not None
        )
        if not has_any:
            view = ensure_default_view(db, user_id)
    if view is None:
        raise HTTPException(status_code=404, detail="View not found")
    return view


@router.get("", response_model=list[MoneyViewSummary])
def list_views(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ensure_default_view(db, current_user.id)
    return (
        db.query(MoneyView)
        .filter(MoneyView.user_id == current_user.id)
        .order_by(MoneyView.is_default.desc(), MoneyView.created_at.asc())
        .all()
    )


@router.get("/presets", response_model=list[ViewPresetResponse])
def get_view_presets(
    current_user: User = Depends(get_current_user),
):
    return [ViewPresetResponse.model_validate(p) for p in list_presets()]


@router.post("/presets/{preset_id}", response_model=MoneyViewResponse)
def apply_view_preset(
    preset_id: str,
    slug: str | None = Query(default=None),
    set_default: bool = Query(default=False),
    body: PresetApplyRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    preset = get_preset(preset_id)
    if preset is None:
        raise HTTPException(status_code=404, detail=f"Preset {preset_id!r} not found")

    effective_slug = (
        body.slug if body is not None and body.slug is not None else slug
    ) or preset_id
    if not _SLUG_RE.match(effective_slug):
        raise HTTPException(
            status_code=422,
            detail={
                "errors": [
                    {
                        "loc": "slug",
                        "message": "Slug must match ^[a-z0-9][a-z0-9_-]{0,63}$",
                    }
                ]
            },
        )

    existing = (
        db.query(MoneyView)
        .filter(MoneyView.user_id == current_user.id, MoneyView.slug == effective_slug)
        .first()
    )
    if body is not None and body.set_default is not None:
        effective_default = body.set_default
    elif set_default:
        effective_default = True
    else:
        effective_default = existing.is_default if existing is not None else False

    view = upsert_view(
        db=db,
        user_id=current_user.id,
        slug=effective_slug,
        title=preset["title"],
        config=preset["config"],
        description=preset["description"],
        is_default=effective_default,
    )
    return serialize_view_response(view)


@router.post("/validate", response_model=MoneyViewValidateResponse)
def validate_view(
    req: MoneyViewValidateRequest,
    current_user: User = Depends(get_current_user),
):
    ok, cfg, errors = validate_view_input(
        config_dict=req.config, raw=req.raw, fmt=req.format
    )
    if ok and cfg is not None:
        return MoneyViewValidateResponse(
            valid=True,
            config=cfg,
            yaml=dump_view_config_text(cfg, "yaml"),
            errors=[],
        )
    return MoneyViewValidateResponse(
        valid=False,
        config=None,
        yaml=None,
        errors=[MoneyViewValidationError(**err) for err in errors],
    )


@router.post("/import", response_model=MoneyViewResponse, status_code=201)
def import_view(
    req: MoneyViewCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    cfg = _resolve_config_from_request(req)
    existing = (
        db.query(MoneyView)
        .filter(MoneyView.user_id == current_user.id, MoneyView.slug == req.slug)
        .first()
    )
    is_default = (
        req.is_default
        if req.is_default is not None
        else (existing.is_default if existing is not None else False)
    )
    view = upsert_view(
        db=db,
        user_id=current_user.id,
        slug=req.slug,
        title=req.title,
        config=cfg,
        description=req.description,
        is_default=is_default,
    )
    return serialize_view_response(view)


@router.post("", response_model=MoneyViewResponse, status_code=201)
def create_view(
    req: MoneyViewCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    cfg = _resolve_config_from_request(req)
    existing = (
        db.query(MoneyView)
        .filter(MoneyView.user_id == current_user.id, MoneyView.slug == req.slug)
        .first()
    )
    is_default = (
        req.is_default
        if req.is_default is not None
        else (existing.is_default if existing is not None else False)
    )
    view = upsert_view(
        db=db,
        user_id=current_user.id,
        slug=req.slug,
        title=req.title,
        config=cfg,
        description=req.description,
        is_default=is_default,
    )
    return serialize_view_response(view)


@router.post("/preview", response_model=RenderedViewResponse)
def preview_view(
    req: MoneyViewPreviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    cfg = _resolve_config_from_request(req)
    rendered = render_view_config(db, current_user.id, cfg)
    title = (req.title or "").strip()[:120] or "Preview"
    return RenderedViewResponse(
        slug="preview",
        title=title,
        description=req.description,
        **rendered,
    )


@router.get("/{slug}", response_model=MoneyViewResponse)
def get_view(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    view = _get_user_view_or_404(db, current_user.id, slug)
    return serialize_view_response(view)


@router.put("/{slug}", response_model=MoneyViewResponse)
def update_view(
    slug: str,
    req: MoneyViewUpsertRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    existing = (
        db.query(MoneyView)
        .filter(MoneyView.user_id == current_user.id, MoneyView.slug == slug)
        .first()
    )
    if existing is None:
        if req.title is None or (req.config is None and req.raw is None):
            raise HTTPException(status_code=404, detail="View not found")
        if not _SLUG_RE.match(slug):
            raise HTTPException(
                status_code=422,
                detail={
                    "errors": [
                        {
                            "loc": "slug",
                            "message": "Slug must match ^[a-z0-9][a-z0-9_-]{0,63}$",
                        }
                    ]
                },
            )
        cfg = _resolve_config_from_request(req)
        view = upsert_view(
            db=db,
            user_id=current_user.id,
            slug=slug,
            title=req.title,
            config=cfg,
            description=req.description,
            is_default=bool(req.is_default) if req.is_default is not None else False,
        )
        return serialize_view_response(view)

    title = req.title if req.title is not None else existing.title
    description = (
        req.description
        if "description" in req.model_fields_set
        else existing.description
    )
    is_default = (
        req.is_default if req.is_default is not None else existing.is_default
    )
    if req.raw is not None or req.config is not None:
        cfg = _resolve_config_from_request(req)
    else:
        cfg = MoneyViewConfig.model_validate(existing.config_json)

    view = upsert_view(
        db=db,
        user_id=current_user.id,
        slug=slug,
        title=title,
        config=cfg,
        description=description,
        is_default=is_default,
    )
    return serialize_view_response(view)


@router.delete("/{slug}")
def delete_view(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        delete_view_by_slug(db, current_user.id, slug)
    except ValueError as exc:
        msg = str(exc)
        if msg == "View not found":
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "deleted", "slug": slug}


@router.get("/{slug}/render", response_model=RenderedViewResponse)
def render_view(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    view = _get_user_view_or_404(db, current_user.id, slug)
    cfg = MoneyViewConfig.model_validate(view.config_json)
    rendered = render_view_config(db, current_user.id, cfg)
    return RenderedViewResponse(
        slug=view.slug,
        title=view.title,
        description=view.description,
        **rendered,
    )


@router.get("/{slug}/export", response_class=PlainTextResponse)
def export_view(
    slug: str,
    format: Literal["yaml", "json"] = Query("yaml"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    view = _get_user_view_or_404(db, current_user.id, slug)
    content = dump_view_config_text(view.config_json, fmt=format)
    media_type = (
        "text/yaml; charset=utf-8"
        if format == "yaml"
        else "application/json; charset=utf-8"
    )
    return PlainTextResponse(content=content, media_type=media_type)
