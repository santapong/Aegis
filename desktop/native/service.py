"""Run just the offline Aegis routes, without an HTTP socket or a login API."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import secrets
import sys
from typing import NamedTuple
from urllib.parse import urlsplit

MAX_BODY = 8 * 1024 * 1024
MAX_EXPORT = MAX_BODY


class Reply(NamedTuple):
    status: int
    content_type: str
    body: bytes


def result(data, status=200):
    return Reply(status, "application/json", json.dumps(data).encode())


def error(message, status=400):
    return result({"detail": message}, status)


def configure(root):
    # Never inherit database URLs, provider settings or a dotenv file from the
    # invoking shell. root is the installed directory, never the user's cwd.
    os.chdir(root)
    from app.config import Settings, get_settings
    for name in list(os.environ):
        if name.lower() in Settings.model_fields:
            del os.environ[name]
    os.environ.update(JWT_SECRET_KEY=secrets.token_urlsafe(48), DATABASE_URL="sqlite:///:memory:",
                      CACHE_BACKEND="disabled", CASHFLOW_WORKSPACES_ENABLED="true")
    get_settings()
    del os.environ["JWT_SECRET_KEY"]


def application(vault):
    from fastapi import FastAPI, APIRouter, HTTPException
    from sqlalchemy.orm import Session
    from app.database import get_db
    from app.schemas.user_preferences import UserPreferencesResponse
    from app.routers import (budgets, calendar, cashflow, dashboard, debts,
                             financial_ledger, gantt, investments, notifications, plans,
                             preferences, reports, savings_goals, transactions, trips, views)

    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    api.state.desktop_vault = vault

    def desktop_session():
        if vault.engine is None:
            raise HTTPException(401, "Unlock this vault first.")
        with Session(vault.engine, autoflush=False) as db:
            yield db

    from statement import csv_file, pdf
    from imports import preview, confirm
    ledger = APIRouter()
    ledger.routes.extend(route for route in transactions.router.routes
                         if not route.path.startswith("/api/transactions/import/"))
    api.include_router(ledger)
    api.post("/api/transactions/import/preview")(preview)
    api.post("/api/transactions/import/confirm")(confirm)
    api.dependency_overrides[get_db] = desktop_session
    api.get("/api/preferences", response_model=UserPreferencesResponse)(preferences.get_preferences)
    api.get("/api/reports/export.pdf")(pdf)
    api.get("/api/reports/export")(csv_file)
    api.get("/api/reports/category-comparison")(reports.category_comparison)
    for module in (budgets, calendar, cashflow, dashboard, debts, gantt,
                   investments, notifications, plans, savings_goals,
                   trips, views):
        api.include_router(module.router)
    api.include_router(transactions.tags_router)
    api.include_router(financial_ledger.status_router)
    return api


class Desktop:
    """Confined to one worker thread. Never accepts a filesystem path from JS."""

    def __init__(self, root: Path, data: Path):
        configure(root)
        import httpx
        from vault import Vault
        self.vault = Vault(data, root / "backend" / "alembic")
        self.loop = asyncio.Runner()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=application(self.vault)),
            base_url="https://aegis.invalid", trust_env=False, follow_redirects=True,
        )

    def close(self):
        try:
            self.loop.run(self.client.aclose())
            self.loop.close()
        finally:
            self.vault.close()

    def handle(self, method, uri, body=b"", media="", idempotency="", *, chosen=None):
        from vault import VaultError, save_export
        try:
            if len(body) > MAX_BODY:
                return error("This file is too large.", 413)
            parts = urlsplit(uri)
            if parts.scheme or parts.netloc or not uri.startswith("/") or uri.startswith("//"):
                return error("Only local Aegis routes are available.", 403)
            path = parts.path
            if method == "GET" and path == "/desktop/status":
                return result({"exists": self.vault.exists, "user": self.vault.user})
            if method == "POST" and path in {"/desktop/create", "/desktop/unlock", "/desktop/restore"}:
                data = json.loads(body)
                password = data.get("password")
                if path == "/desktop/create":
                    return result(self.vault.create(password, data.get("currency", "THB")))
                if path == "/desktop/restore":
                    if chosen is None:
                        return error("Choose an Aegis backup first.")
                    previous = self.vault.restore(chosen, password, data.get("confirm"))
                    return result({"previous": previous})
                return result(self.vault.unlock(password))

            if self.vault.user is None:
                return error("Unlock your vault first.", 401)
            if method == "POST" and path == "/desktop/backup" and chosen is not None:
                self.vault.backup(chosen)
                return result({"saved": chosen.name})
            if method == "POST" and path == "/desktop/export" and chosen is not None:
                save_export(chosen, body)
                return result({"saved": chosen.name})
            if not path.startswith("/api/") or method not in ("GET", "POST", "PUT", "DELETE", "PATCH"):
                return error("This feature isn't available offline.", 404)
            if media.lower().startswith("multipart/") and len(body) > 1024 * 1024:
                return error("Import smaller files of up to 1 MiB at a time.", 413)
            if path == "/api/transactions/summary":
                uri = uri.rstrip("?") + ("&" if parts.query else "?") + "expense_categories_only=true"
            return self.loop.run(self._request(method, uri, body, media, idempotency))
        except VaultError as exc:
            return error(str(exc))
        except FileExistsError:
            return error("That file already exists. Choose another name.", 409)
        except OSError:
            return error("Check free space and folder permissions, then review the files before retrying.", 507)
        except Exception as exc:
            # Protect transaction details, filenames and key material from logs.
            print("Aegis operation failed:", type(exc).__name__, file=sys.stderr)
            return error("Aegis could not complete the operation. Check your records before retrying.", 500)

    async def _request(self, method, uri, body, media, idempotency):
        from app.services.money_ledger import MoneyError
        # Neither cookies nor tokens cross the UI boundary. Desktop's
        # app.auth resolves the verified owner from this application's vault.
        headers = {}
        if media:
            headers["content-type"] = media
        if idempotency:
            headers["idempotency-key"] = idempotency
        try:
            res = await self.client.request(method, uri, headers=headers, content=body)
        except MoneyError as exc:
            return error(exc.message, exc.status)
        if len(res.content) > MAX_EXPORT:
            return error("Narrow the selected date range to export a smaller report.", 413)
        return Reply(res.status_code, res.headers.get("content-type", "application/json"), res.content)
