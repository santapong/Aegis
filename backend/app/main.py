from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from loguru import logger
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from .services.money_ledger import MoneyError

from .config import get_settings
from .database import SessionLocal, engine
from .logging_config import configure_logging
from .middleware import (
    BodySizeLimitMiddleware,
    RateLimitMiddleware,
    RequestIDMiddleware,
    SecurityHeadersMiddleware,
)
from .routers import (
    financial_ledger,
    finance_integration,
    finance_reconciliation,
    auth,
    line_finance,
    cashflow,
    plans,
    calendar,
    gantt,
    transactions,
    dashboard,
    ai,
    budgets,
    reports,
    savings_goals,
    debts,
    payments,
    notifications,
    trips,
    preferences,
    secrets,
    investments,
    market,
    export,
    jobs,
    views,
    capabilities,
)

settings = get_settings()
configure_logging(settings.log_format, settings.debug)

APP_VERSION = "1.6.0"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """FastAPI lifespan handler.

    Startup: log the active configuration so deploy logs make it obvious
    which provider / DB is wired in. Shutdown: dispose of the SQLAlchemy
    engine so its pool closes cleanly when the process receives SIGTERM
    — without this, container hosts wait for the TCP timeout instead of
    draining gracefully.
    """
    logger.info("Aegis v{version} started", version=APP_VERSION)
    logger.info(
        "config: debug={debug} db={db} ai_provider={prov} ai={ai} market={market} stripe={stripe} log_format={fmt}",
        debug=settings.debug,
        db=_db_backend(settings.database_url),
        prov=settings.ai_provider,
        ai="configured" if _ai_configured(settings) else "not_configured",
        market=_market_mode(settings),
        stripe="configured" if settings.stripe_secret_key else "not_configured",
        fmt=settings.log_format,
    )
    yield
    logger.info("Aegis shutting down — disposing DB engine")
    engine.dispose()


app = FastAPI(
    title=settings.app_name,
    version=APP_VERSION,
    docs_url="/api/docs" if settings.debug else None,
    redoc_url="/api/redoc" if settings.debug else None,
    lifespan=lifespan,
)


@app.exception_handler(MoneyError)
async def money_error(request, exc):
    import uuid

    return JSONResponse(
        status_code=exc.status,
        content={
            "detail": {
                "code": exc.code,
                "message": exc.message,
                "field_errors": exc.field_errors,
                "retryable": False,
                "correlation_id": getattr(request.state, "request_id", None)
                or uuid.uuid4().hex,
            }
        },
    )


@app.exception_handler(SQLAlchemyError)
async def database_error(request, exc):
    import uuid

    logger.error("Database operation failed: {kind}", kind=type(exc).__name__)
    return JSONResponse(
        status_code=503,
        content={
            "detail": {
                "code": "DATABASE_UNAVAILABLE",
                "message": "The database could not commit this operation. Retry using the same idempotency key.",
                "field_errors": [],
                "retryable": True,
                "correlation_id": getattr(request.state, "request_id", None)
                or uuid.uuid4().hex,
            }
        },
    )


# add_middleware prepends, so the last call wraps outermost.
# RequestIDMiddleware must be outermost so its logger.contextualize() covers
# every downstream log line (including SecurityHeadersMiddleware's request log).
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    RateLimitMiddleware, requests_per_minute=settings.rate_limit_per_minute
)
app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_body_bytes)
# gzip after the routing middlewares so headers we set (Content-Security-Policy
# etc.) still apply to the compressed response. 500-byte floor skips tiny
# responses where the gzip overhead (CPU + 20-byte header) costs more than it
# saves. Dashboard JSON payloads run 10–50 kB → ~75% reduction over the wire.
app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization", "X-Request-ID", "Idempotency-Key"],
    expose_headers=["X-Request-ID"],
)
app.add_middleware(RequestIDMiddleware)

app.include_router(auth.router)
app.include_router(financial_ledger.router)
app.include_router(financial_ledger.status_router)
app.include_router(finance_integration.router)
app.include_router(finance_reconciliation.router)
app.include_router(line_finance.router)
app.include_router(cashflow.router)
app.include_router(plans.router)
app.include_router(calendar.router)
app.include_router(gantt.router)
app.include_router(transactions.router)
app.include_router(transactions.tags_router)
app.include_router(dashboard.router)
app.include_router(ai.router)
app.include_router(budgets.router)
app.include_router(reports.router)
app.include_router(savings_goals.router)
app.include_router(debts.router)
app.include_router(payments.router)
app.include_router(notifications.router)
app.include_router(trips.router)
app.include_router(preferences.router)
app.include_router(secrets.router)
app.include_router(investments.router)
app.include_router(market.router)
app.include_router(export.router)
app.include_router(jobs.router)
app.include_router(views.router)
app.include_router(capabilities.router)


def _db_backend(url: str) -> str:
    scheme = urlparse(url).scheme.split("+", 1)[0]
    return scheme or "unknown"


def _market_mode(s) -> str:
    # "finnhub" = equities + crypto search; "binance-only" = keyless
    # crypto-only fallback (degraded). Matches MarketService topology.
    return "finnhub" if s.finnhub_api_key else "binance-only"


def _ai_configured(s) -> bool:
    if s.ai_provider == "openai":
        return bool(s.openai_api_key)
    if s.ai_provider == "anthropic":
        return bool(s.anthropic_api_key)
    if s.ai_provider == "gemini":
        return bool(s.gemini_api_key)
    if s.ai_provider == "openrouter":
        return bool(s.openrouter_api_key)
    if s.ai_provider == "typhoon":
        return bool(s.typhoon_api_key)
    if s.ai_provider == "groq":
        return bool(s.groq_api_key)
    if s.ai_provider == "ollama":
        return True
    if s.ai_provider == "custom":
        return bool(s.custom_ai_base_url)
    return False


@app.get("/api/health")
def health():
    db_ok = True
    db_error: str | None = None
    try:
        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 — health probe catches everything
        db_ok = False
        db_error = str(exc)[:200]

    body = {
        "status": "ok" if db_ok else "degraded",
        "version": APP_VERSION,
        "db": "ok" if db_ok else "error",
        "features": {
            "ai": "configured" if _ai_configured(settings) else "not_configured",
            "ai_provider": settings.ai_provider,
            "stripe": "configured" if settings.stripe_secret_key else "not_configured",
        },
        "stripe_mode": settings.stripe_mode
        if settings.stripe_secret_key
        else "not_configured",
    }
    if not db_ok:
        body["db_error"] = db_error
        return JSONResponse(body, status_code=503)
    return body
