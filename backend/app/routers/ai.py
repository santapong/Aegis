import hashlib
import inspect
from datetime import datetime, timedelta

import yaml
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from loguru import logger
from sqlalchemy import case
from sqlalchemy import func as sa_func
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..cache import get_cache, user_scope
from ..config import SUPPORTED_AI_PROVIDERS, get_settings
from ..database import get_db
from ..models.ai_recommendation import AIRecommendation
from ..models.ai_usage import AIUsage
from ..models.transaction import Transaction, TransactionType
from ..models.user import User
from ..schemas.ai import (
    AgentApplyActionRequest,
    AgentApplyActionResponse,
    AgentChatRequest,
    AgentChatResponse,
    AIAnalyzeRequest,
    AIForecastRequest,
    AIForecastResponse,
    AIModelsResponse,
    AIRecommendationResponse,
    AIUsageModelRow,
    AIUsageResponse,
    GenerateViewRequest,
    GenerateViewResponse,
    InsightItem,
    WeeklySummaryResponse,
)
from ..schemas.money_view import MoneyViewConfig
from ..services.ai_agent import apply_proposed_action, run_agent_chat
from ..services.ai_engine import (
    AIEngine,
    _default_base_url_for,
    _env_api_key_for,
    _lookup_user_ai_prefs,
    configured_provider_and_model,
    list_provider_models,
    provider_failure_message,
    resolve_user_ai_runtime,
    usable_models,
)
from ..services.ai_pricing import PRICES_AS_OF, estimate_cost
from ..services.finance_reads import cutover_active, financial_today, report

_settings = get_settings()

router = APIRouter(prefix="/api/ai", tags=["ai"])

# Model catalogs change on the order of weeks; an hour of staleness in a
# settings dropdown is invisible, while an uncached fetch would put a
# third-party round-trip on every settings page render.
_MODELS_CACHE_TTL_S = 3600


def _cached_provider_models(
    provider: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
) -> list[dict]:
    """The effective provider's usable model catalog, cached per (provider, key, base_url).

    Shared by /models (which renders the ids) and /usage (which reads the
    per-token pricing), so a settings page render costs at most one upstream
    call rather than one per panel.

    Raises on upstream failure. A failure is deliberately never cached, so a
    transient outage doesn't pin a degraded list for the full TTL.
    """
    cache = get_cache()
    eff_provider = provider or get_settings().ai_provider
    key_tag = (
        hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12]
        if api_key
        else "env"
    )
    clean_base = base_url.strip().rstrip("/") if base_url and base_url.strip() else None
    if clean_base:
        base_tag = hashlib.sha256(clean_base.encode("utf-8")).hexdigest()[:8]
        cache_key = f"ai:models:{eff_provider}:{key_tag}:{base_tag}"
    else:
        cache_key = f"ai:models:{eff_provider}:{key_tag}"

    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    sig = inspect.signature(list_provider_models)
    params = sig.parameters
    accepts_varkw = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
    )
    if provider is None and api_key is None and clean_base is None:
        raw_models = list_provider_models()
    elif accepts_varkw or "base_url" in params:
        raw_models = list_provider_models(
            provider=provider, api_key=api_key, base_url=clean_base
        )
    elif len(params) >= 2:
        raw_models = list_provider_models(provider=provider, api_key=api_key)
    else:
        raw_models = list_provider_models()

    catalog = usable_models(raw_models)
    cache.set(cache_key, catalog, ttl=_MODELS_CACHE_TTL_S)
    return catalog


def _fetch_user_models_catalog(
    provider: str,
    resolved_key: str | None,
    base_url: str | None = None,
) -> list[dict]:
    """Fetch cached models while staying compatible with 0-arg test stubs."""
    sig = inspect.signature(_cached_provider_models)
    params = sig.parameters
    if len(params) == 0:
        return _cached_provider_models()
    settings = get_settings()
    env_key = _env_api_key_for(provider, settings)
    default_base = _default_base_url_for(provider, settings)
    clean_base = base_url.strip() if base_url and base_url.strip() else None
    has_base_override = bool(
        clean_base
        and (
            default_base is None
            or clean_base.rstrip("/") != default_base.rstrip("/")
        )
    )
    has_override = (
        provider != settings.ai_provider
        or (resolved_key is not None and resolved_key != env_key)
        or has_base_override
    )
    if has_override:
        if has_base_override and (
            "base_url" in params
            or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        ):
            return _cached_provider_models(
                provider, resolved_key, base_url=clean_base
            )
        return _cached_provider_models(provider, resolved_key)
    return _cached_provider_models()


def _provider_configured(
    provider: str, api_key: str | None, base_url: str | None
) -> bool:
    if provider == "ollama":
        return True
    if provider == "custom":
        return bool(base_url and base_url.strip())
    return bool(api_key and api_key.strip())


@router.get("/models", response_model=AIModelsResponse)
def list_models(
    provider: str | None = Query(default=None),
    base_url: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Models the effective provider currently offers, for the settings picker.

    Accepts optional `provider` and `base_url` overrides for inspecting an
    un-saved provider choice without mutating user preferences.
    """
    clean_provider = provider.strip().lower() if provider and provider.strip() else None
    if clean_provider is not None and clean_provider not in SUPPORTED_AI_PROVIDERS:
        raise HTTPException(
            status_code=422, detail=f"Unsupported AI provider {provider!r}"
        )

    eff_provider, _, resolved_key, resolved_base_url = resolve_user_ai_runtime(
        db,
        current_user.id,
        provider_override=clean_provider,
        base_url_override=base_url,
    )
    _, default_model = configured_provider_and_model(eff_provider)

    pref_provider, pref_model, _ = _lookup_user_ai_prefs(db, current_user.id)
    override = (
        pref_model
        if (clean_provider is None or clean_provider == pref_provider)
        else None
    )
    current = override or default_model
    configured = _provider_configured(eff_provider, resolved_key, resolved_base_url)

    try:
        catalog = _fetch_user_models_catalog(
            eff_provider, resolved_key, resolved_base_url
        )
        models = [m["id"] for m in catalog]
    except Exception as e:
        message = provider_failure_message(e)
        logger.warning("model list fetch failed for {}: {}", eff_provider, message)
        return AIModelsResponse(
            provider=eff_provider,
            current=current,
            default=default_model,
            override=override,
            models=[current] if current else [],
            stale=True,
            error=message,
            base_url=resolved_base_url,
            configured=configured,
            supported_providers=list(SUPPORTED_AI_PROVIDERS),
        )

    if current and current not in models:
        models = [current, *models]

    return AIModelsResponse(
        provider=eff_provider,
        current=current,
        default=default_model,
        override=override,
        models=models,
        stale=False,
        base_url=resolved_base_url,
        configured=configured,
        supported_providers=list(SUPPORTED_AI_PROVIDERS),
    )


@router.get("/usage", response_model=AIUsageResponse)
def ai_usage(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Metered AI usage for the caller, with an estimated cost.

    Token counts are measured — they come straight off the provider response
    and need no maintenance. Cost is *derived*, preferring the provider's own
    published per-token prices (Groq publishes them; Anthropic/OpenAI do not)
    and falling back to a dated static table. A model neither source prices is
    reported with its usage and no cost, and named in `models_missing_price`,
    so a short total is always visible rather than silent.
    """
    cutoff = datetime.utcnow() - timedelta(days=days)

    rows = (
        db.query(
            AIUsage.provider,
            AIUsage.model,
            sa_func.count(AIUsage.id).label("calls"),
            sa_func.coalesce(sa_func.sum(AIUsage.input_tokens), 0).label("in_tok"),
            sa_func.coalesce(sa_func.sum(AIUsage.output_tokens), 0).label("out_tok"),
        )
        .filter(AIUsage.user_id == current_user.id, AIUsage.created_at >= cutoff)
        .group_by(AIUsage.provider, AIUsage.model)
        .all()
    )

    # Live per-token prices, when the effective provider publishes them.
    # Reuses the same cached catalog the picker renders from; a failure here
    # only costs price *precision*, so it degrades to the static table rather
    # than failing the endpoint.
    live_prices: dict[str, tuple[float, float]] = {}
    try:
        eff_provider, _, resolved_key, resolved_url = resolve_user_ai_runtime(db, current_user.id)
        for m in _fetch_user_models_catalog(eff_provider, resolved_key, resolved_url):
            if m["prompt_price"] is not None and m["completion_price"] is not None:
                live_prices[m["id"]] = (m["prompt_price"], m["completion_price"])
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("live price lookup failed, using static table: {}", provider_failure_message(e))

    by_model: list[AIUsageModelRow] = []
    missing: list[str] = []
    cost_total = 0.0
    any_priced = False

    for r in rows:
        in_tok, out_tok = int(r.in_tok), int(r.out_tok)
        estimate = estimate_cost(r.model, in_tok, out_tok, live_prices)
        cost = source = None
        if estimate is None:
            missing.append(r.model)
        else:
            cost, source = estimate
            cost_total += cost
            any_priced = True
        by_model.append(
            AIUsageModelRow(
                model=r.model,
                provider=r.provider,
                calls=int(r.calls),
                input_tokens=in_tok,
                output_tokens=out_tok,
                estimated_cost_usd=round(cost, 6) if cost is not None else None,
                cost_source=source,
            )
        )

    return AIUsageResponse(
        period_days=days,
        total_calls=sum(m.calls for m in by_model),
        total_input_tokens=sum(m.input_tokens for m in by_model),
        total_output_tokens=sum(m.output_tokens for m in by_model),
        estimated_cost_usd=round(cost_total, 6) if any_priced else None,
        models_missing_price=sorted(set(missing)),
        prices_as_of=PRICES_AS_OF,
        by_model=sorted(by_model, key=lambda m: -m.calls),
    )


@router.post("/analyze", response_model=list[AIRecommendationResponse])
def analyze_finances(
    request: AIAnalyzeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    engine = AIEngine(
        db,
        user_id=current_user.id,
        provider_override=request.provider,
        model_override=request.model,
        base_url_override=request.base_url,
    )
    recommendations = engine.analyze(
        question=request.question,
        days=request.date_range_days,
    )
    return recommendations


@router.post("/recommend", response_model=list[AIRecommendationResponse])
def get_recommendations(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    engine = AIEngine(db, user_id=current_user.id)
    return engine.analyze()


@router.post("/forecast", response_model=AIForecastResponse)
def forecast_finances(
    months: int = Query(default=3, ge=1, le=24),
    body: AIForecastRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    months_ahead = (
        body.months_ahead
        if body is not None and "months_ahead" in body.model_fields_set
        else months
    )
    engine = AIEngine(
        db,
        user_id=current_user.id,
        provider_override=body.provider if body else None,
        model_override=body.model if body else None,
        base_url_override=body.base_url if body else None,
    )
    forecast = engine.forecast(months_ahead=months_ahead)
    forecast.setdefault("provider", engine.provider)
    forecast.setdefault("model", engine.model)
    return forecast


@router.post("/generate-view", response_model=GenerateViewResponse)
def generate_view(
    body: GenerateViewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    engine = AIEngine(
        db,
        user_id=current_user.id,
        provider_override=body.provider,
        model_override=body.model,
        base_url_override=body.base_url,
    )
    generated = engine.generate_view_config(
        body.prompt,
        current_config=body.current_config,
        current_title=body.current_title,
    )
    config = generated["config"]
    if not isinstance(config, MoneyViewConfig):
        config = MoneyViewConfig.model_validate(config)
    yaml_text = yaml.safe_dump(
        config.model_dump(mode="json"),
        sort_keys=False,
        allow_unicode=True,
    )
    return GenerateViewResponse(
        title=generated["title"],
        description=generated.get("description"),
        config=config,
        yaml=yaml_text,
        provider=generated.get("provider", engine.provider),
        model=generated.get("model", engine.model),
    )


@router.post("/chat", response_model=AgentChatResponse)
def agent_chat(
    body: AgentChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    engine = AIEngine(
        db,
        user_id=current_user.id,
        provider_override=body.provider,
        model_override=body.model,
        base_url_override=body.base_url,
    )
    result = run_agent_chat(
        engine,
        body.messages,
        active_view_slug=body.active_view_slug,
    )
    return AgentChatResponse(**result)


@router.post("/agent/apply", response_model=AgentApplyActionResponse)
def agent_apply_action(
    body: AgentApplyActionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = apply_proposed_action(
        db,
        current_user.id,
        body.action_type,
        body.payload,
    )
    return AgentApplyActionResponse(**result)


@router.get("/history", response_model=list[AIRecommendationResponse])
def get_ai_history(
    limit: int = Query(default=20, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return (
        db.query(AIRecommendation)
        .filter(AIRecommendation.user_id == current_user.id)
        .order_by(AIRecommendation.created_at.desc())
        .limit(limit)
        .all()
    )


@router.patch("/history/{rec_id}/accept")
def accept_recommendation(
    rec_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rec = (
        db.query(AIRecommendation)
        .filter(
            AIRecommendation.id == rec_id, AIRecommendation.user_id == current_user.id
        )
        .first()
    )
    if rec:
        rec.accepted = True
        db.commit()
    return {"status": "ok"}


@router.delete("/history/{rec_id}")
def delete_recommendation(
    rec_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rec = (
        db.query(AIRecommendation)
        .filter(
            AIRecommendation.id == rec_id, AIRecommendation.user_id == current_user.id
        )
        .first()
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="Recommendation not found")
    db.delete(rec)
    db.commit()
    return {"status": "deleted", "id": rec_id}


@router.get("/weekly-summary", response_model=WeeklySummaryResponse)
def weekly_summary(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    cache = get_cache()
    cache_key = user_scope("ai:weekly-summary", current_user.id)
    cached = cache.get(cache_key)
    if cached is not None:
        return WeeklySummaryResponse(**cached)

    today = financial_today(db, current_user.id)
    week_ago = today - timedelta(days=7)
    two_weeks_ago = today - timedelta(days=14)

    # SQL-side aggregation: one query covering both weeks, grouped by
    # week bucket + type + category. Was two full .all() scans plus
    # four Python loops.
    income_sum = sa_func.coalesce(
        sa_func.sum(
            case(
                (Transaction.type == TransactionType.income, Transaction.amount),
                else_=0,
            )
        ),
        0,
    )
    expense_sum = sa_func.coalesce(
        sa_func.sum(
            case(
                (Transaction.type == TransactionType.expense, Transaction.amount),
                else_=0,
            )
        ),
        0,
    )

    # Two summary rows — current week and prior week.
    this_row = (
        db.query(
            income_sum.label("inc"),
            expense_sum.label("exp"),
            sa_func.count(Transaction.id).label("cnt"),
        )
        .filter(
            (Transaction.user_id == current_user.id)
            & Transaction.workspace_id.is_(None),
            Transaction.date >= week_ago,
            Transaction.date <= today,
        )
        .one()
    )
    last_row = (
        db.query(income_sum.label("inc"), expense_sum.label("exp"))
        .filter(
            (Transaction.user_id == current_user.id)
            & Transaction.workspace_id.is_(None),
            Transaction.date >= two_weeks_ago,
            Transaction.date < week_ago,
        )
        .one()
    )
    this_income = float(this_row.inc or 0)
    this_expenses = float(this_row.exp or 0)
    last_income = float(last_row.inc or 0)
    last_expenses = float(last_row.exp or 0)

    # Top-5 categories for current-week expenses — one GROUP BY, no
    # full-row .all().
    category_rows = (
        db.query(
            Transaction.category,
            sa_func.coalesce(sa_func.sum(Transaction.amount), 0).label("total"),
        )
        .filter(
            (Transaction.user_id == current_user.id)
            & Transaction.workspace_id.is_(None),
            Transaction.type == TransactionType.expense,
            Transaction.date >= week_ago,
            Transaction.date <= today,
        )
        .group_by(Transaction.category)
        .order_by(sa_func.sum(Transaction.amount).desc())
        .limit(5)
        .all()
    )
    top_categories = [(cat, float(total or 0)) for cat, total in category_rows]

    if cutover_active(db, current_user.id):
        exact = report(db, current_user.id, week_ago, today)
        prior = report(db, current_user.id, two_weeks_ago, week_ago - timedelta(days=1))
        this_income, this_expenses = (
            int(exact["income_minor"]) / 100,
            int(exact["expense_minor"]) / 100,
        )
        last_income, last_expenses = (
            int(prior["income_minor"]) / 100,
            int(prior["expense_minor"]) / 100,
        )
        top_categories = sorted(
            ((k, int(v) / 100) for k, v in exact["expense_by_category_minor"].items()),
            key=lambda x: x[1],
            reverse=True,
        )[:5]
        this_count = len(exact["transactions"])
    else:
        this_count = int(this_row.cnt or 0)

    expense_change = (
        ((this_expenses - last_expenses) / last_expenses * 100)
        if last_expenses > 0
        else 0
    )
    income_change = (
        ((this_income - last_income) / last_income * 100) if last_income > 0 else 0
    )

    result = WeeklySummaryResponse(
        period_start=week_ago.isoformat(),
        period_end=today.isoformat(),
        total_income=round(this_income, 2),
        total_expenses=round(this_expenses, 2),
        net_savings=round(this_income - this_expenses, 2),
        income_change_percent=round(income_change, 1),
        expense_change_percent=round(expense_change, 1),
        top_spending_categories=[
            {"category": c, "amount": round(a, 2)} for c, a in top_categories
        ],
        transaction_count=this_count,
    )
    cache.set(cache_key, result, ttl=_settings.cache_default_ttl)
    return result


@router.get("/insights", response_model=list[InsightItem])
def get_insights(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    cache = get_cache()
    cache_key = user_scope("ai:insights", current_user.id)
    cached = cache.get(cache_key)
    if cached is not None:
        return [InsightItem(**item) for item in cached]

    today = financial_today(db, current_user.id)
    month_ago = today - timedelta(days=30)
    two_months_ago = today - timedelta(days=60)

    # SQL aggregation — was two full .all() scans (60-day window total)
    # plus four Python passes. Now one GROUP BY over the full window
    # bucketed by (bucket, type, category) gives us every number used
    # below. Returns ≤ 2 × types × categories rows (typically 4-60).
    # "bucket" is 1 for current month, 0 for prior month. Computed in
    # SQL so we only do one round-trip; portable across all engines
    # via CASE (no date_trunc dialect quirks).
    bucket_expr = case((Transaction.date >= month_ago, 1), else_=0).label("bucket")
    cnt = sa_func.count(Transaction.id).label("cnt")

    # Aggregate 1: totals per (bucket, type) — gives income / expense
    # for current AND prior month plus the transaction count.
    totals_rows = (
        db.query(
            bucket_expr,
            Transaction.type,
            sa_func.coalesce(sa_func.sum(Transaction.amount), 0).label("total"),
            cnt,
        )
        .filter(
            (Transaction.user_id == current_user.id)
            & Transaction.workspace_id.is_(None),
            Transaction.date >= two_months_ago,
            Transaction.date < today + timedelta(days=1),
        )
        .group_by(bucket_expr, Transaction.type)
        .all()
    )
    recent_income = 0.0
    recent_expenses = 0.0
    prev_expenses = 0.0
    recent_count = 0
    for bucket, txn_type, total, count in totals_rows:
        total_f = float(total or 0)
        if int(bucket) == 1:  # current month
            recent_count += int(count or 0)
            if txn_type == TransactionType.income:
                recent_income = total_f
            else:
                recent_expenses = total_f
        else:  # prior month
            if txn_type == TransactionType.expense:
                prev_expenses = total_f

    # Aggregate 2: expense totals per (bucket, category) — gives both
    # months of per-category data for the "biggest increase" insight.
    cat_rows = (
        db.query(
            bucket_expr,
            Transaction.category,
            sa_func.coalesce(sa_func.sum(Transaction.amount), 0).label("total"),
        )
        .filter(
            (Transaction.user_id == current_user.id)
            & Transaction.workspace_id.is_(None),
            Transaction.type == TransactionType.expense,
            Transaction.date >= two_months_ago,
            Transaction.date < today + timedelta(days=1),
        )
        .group_by(bucket_expr, Transaction.category)
        .all()
    )
    recent_cats: dict[str, float] = {}
    prev_cats: dict[str, float] = {}
    for bucket, category, total in cat_rows:
        if int(bucket) == 1:
            recent_cats[category] = float(total or 0)
        else:
            prev_cats[category] = float(total or 0)

    if cutover_active(db, current_user.id):
        exact = report(db, current_user.id, month_ago, today)
        prior = report(
            db, current_user.id, two_months_ago, month_ago - timedelta(days=1)
        )
        recent_income, recent_expenses = (
            int(exact["income_minor"]) / 100,
            int(exact["expense_minor"]) / 100,
        )
        prev_expenses = int(prior["expense_minor"]) / 100
        recent_count = len(exact["transactions"])
        recent_cats = {
            k: int(v) / 100 for k, v in exact["expense_by_category_minor"].items()
        }
        prev_cats = {
            k: int(v) / 100 for k, v in prior["expense_by_category_minor"].items()
        }

    insights = []

    # Savings rate insight
    if recent_income > 0:
        savings_rate = (recent_income - recent_expenses) / recent_income * 100
        if savings_rate >= 20:
            insights.append(
                InsightItem(
                    type="positive",
                    title="Strong Savings Rate",
                    message=f"You're saving {savings_rate:.0f}% of your income this month. Great job!",
                    metric=f"{savings_rate:.0f}%",
                )
            )
        elif savings_rate < 10:
            insights.append(
                InsightItem(
                    type="warning",
                    title="Low Savings Rate",
                    message=f"Your savings rate is {savings_rate:.0f}%. Consider reducing discretionary spending.",
                    metric=f"{savings_rate:.0f}%",
                )
            )

    # Spending trend
    if prev_expenses > 0:
        change = (recent_expenses - prev_expenses) / prev_expenses * 100
        if change > 15:
            insights.append(
                InsightItem(
                    type="warning",
                    title="Spending Increase",
                    message=f"Your spending increased by {change:.0f}% compared to last month.",
                    metric=f"+{change:.0f}%",
                )
            )
        elif change < -10:
            insights.append(
                InsightItem(
                    type="positive",
                    title="Spending Decrease",
                    message=f"Your spending decreased by {abs(change):.0f}% compared to last month.",
                    metric=f"{change:.0f}%",
                )
            )

    # Top growing category
    biggest_increase = None
    biggest_change = 0
    for cat, amount in recent_cats.items():
        prev_amount = prev_cats.get(cat, 0)
        if prev_amount > 0:
            change = (amount - prev_amount) / prev_amount * 100
            if change > biggest_change:
                biggest_change = change
                biggest_increase = cat

    if biggest_increase and biggest_change > 20:
        insights.append(
            InsightItem(
                type="info",
                title=f"Rising: {biggest_increase.title()}",
                message=f"Spending on {biggest_increase} increased {biggest_change:.0f}% this month.",
                metric=f"+{biggest_change:.0f}%",
            )
        )

    # Transaction frequency
    if recent_count > 0:
        avg_per_day = recent_count / 30
        insights.append(
            InsightItem(
                type="info",
                title="Transaction Activity",
                message=f"You averaged {avg_per_day:.1f} transactions per day this month ({recent_count} total).",
                metric=str(recent_count),
            )
        )

    cache.set(
        cache_key, [i.model_dump() for i in insights], ttl=_settings.cache_default_ttl
    )
    return insights
