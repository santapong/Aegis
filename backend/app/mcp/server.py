"""Aegis MCP server — stdio transport.

Usage::

    AEGIS_USER_EMAIL=you@example.com DATABASE_URL=... aegis-mcp

Register with Claude Desktop via the `mcpServers` block (see README).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from typing import Any

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from sqlalchemy import text

from ..config import get_settings
from ..models.user_preferences import UserPreferences
from ..models.user_secret import SECRET_AI_PROVIDER_KEY, UserSecret
from ..services.secrets import decrypt
from .session import MCPSessionError, resolve_user_id, session_scope
from .tools import all_handlers, all_tools


logger = logging.getLogger("aegis-mcp")


def _configure_logging() -> None:
    level_name = os.environ.get("AEGIS_MCP_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    # MCP uses stdout for the protocol; logs MUST go to stderr.
    logging.basicConfig(
        level=level,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s aegis-mcp %(message)s",
    )


def build_server() -> Server:
    server = Server("aegis", version="2.0.0")
    handlers = all_handlers()
    tools = all_tools()

    @server.list_tools()
    async def _list_tools() -> list[types.Tool]:
        return tools

    @server.call_tool()
    async def _call_tool(name: str, arguments: dict | None) -> list[types.TextContent]:
        handler = handlers.get(name)
        if handler is None:
            return [types.TextContent(type="text", text=f"Unknown tool: {name}")]
        try:
            result = await handler(arguments or {})
            return [types.TextContent(type="text", text=result)]
        except MCPSessionError as exc:
            logger.error("session error in %s: %s", name, exc)
            return [types.TextContent(type="text", text=f"Session error: {exc}")]
        except Exception as exc:  # noqa: BLE001 — surface error to MCP client
            logger.exception("tool %s failed", name)
            return [types.TextContent(type="text", text=f"Error in {name}: {exc}")]

    return server


async def _run() -> None:
    _configure_logging()
    try:
        user_id = resolve_user_id()
        logger.info("resolved AEGIS_USER_EMAIL to user_id=%s", user_id)
    except MCPSessionError as exc:
        logger.error("startup failed: %s", exc)
        # Continue running so the MCP client gets a structured error per-call
        # rather than a silent process exit.

    server = build_server()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


def _check_ai_availability(user_id: str | None) -> dict[str, Any]:
    """Inspect active AI provider and key presence without exposing any secret."""
    settings = get_settings()
    provider = settings.ai_provider
    model_override: str | None = None
    has_stored_key = False

    if user_id is not None:
        try:
            with session_scope() as db:
                prefs = (
                    db.query(UserPreferences)
                    .filter(UserPreferences.user_id == user_id)
                    .first()
                )
                if prefs is not None:
                    pref_provider = getattr(prefs, "ai_provider", None)
                    if pref_provider:
                        provider = pref_provider
                    model_override = prefs.ai_model or None

                encrypted = (
                    db.query(UserSecret.encrypted_value)
                    .filter(
                        UserSecret.user_id == user_id,
                        UserSecret.key_name == SECRET_AI_PROVIDER_KEY,
                    )
                    .scalar()
                )
                if encrypted:
                    has_stored_key = bool(decrypt(encrypted))
        except Exception:  # noqa: BLE001 — degrade cleanly if optional tables unavailable
            pass

    env_key_map = {
        "openai": getattr(settings, "openai_api_key", ""),
        "anthropic": settings.anthropic_api_key,
        "typhoon": settings.typhoon_api_key,
        "groq": settings.groq_api_key,
    }
    default_model_map = {
        "openai": getattr(settings, "openai_model", ""),
        "anthropic": settings.ai_model,
        "typhoon": settings.typhoon_model,
        "groq": settings.groq_model,
    }
    has_env_key = bool(env_key_map.get(provider, ""))
    key_source = (
        "user_secret" if has_stored_key else ("env" if has_env_key else "none")
    )
    return {
        "provider": provider,
        "model": model_override or default_model_map.get(provider, ""),
        "key_configured": has_stored_key or has_env_key,
        "key_source": key_source,
    }


def _run_check() -> int:
    """Run startup diagnostics (DB, user session, tool count, AI availability)."""
    db_ok = False
    db_error: str | None = None
    try:
        with session_scope() as db:
            db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:  # noqa: BLE001
        db_error = str(exc)[:200]

    user_ok = False
    user_id: str | None = None
    user_error: str | None = None
    try:
        user_id = resolve_user_id()
        user_ok = True
    except MCPSessionError as exc:
        user_error = str(exc)
    except Exception as exc:  # noqa: BLE001
        user_error = str(exc)[:200]

    tools = all_tools()
    handlers = all_handlers()
    tool_count = len(tools)
    tools_ok = (
        tool_count > 0
        and len(tools) == len(handlers)
        and {t.name for t in tools} == set(handlers.keys())
    )

    ai_info = _check_ai_availability(user_id)
    ok = db_ok and user_ok and tools_ok
    report = {
        "status": "ok" if ok else "error",
        "server_version": "2.0.0",
        "db": {"ok": db_ok, "error": db_error},
        "user": {
            "ok": user_ok,
            "email": os.environ.get("AEGIS_USER_EMAIL", "").strip().lower() or None,
            "user_id": user_id,
            "error": user_error,
        },
        "tools": {
            "ok": tools_ok,
            "count": tool_count,
        },
        "ai": ai_info,
    }
    print(json.dumps(report, indent=2))
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> None:
    """Console-script entry point used by `aegis-mcp`."""
    parser = argparse.ArgumentParser(
        prog="aegis-mcp",
        description="Aegis MCP server (stdio transport)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify DB connectivity, AEGIS_USER_EMAIL resolution, tool count, and AI readiness, then exit.",
    )
    parsed = parser.parse_args(argv)
    if parsed.check:
        raise SystemExit(_run_check())
    asyncio.run(_run())


if __name__ == "__main__":
    main()
