"""Tests for 8-provider AI engine, custom base URLs, Financial Agent, view preview, and history delete."""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.cache import get_cache
from app.config import SUPPORTED_AI_PROVIDERS, Settings, get_settings
from app.database import Base
from app.models.ai_recommendation import AIRecommendation, ActionType
from app.models.ai_usage import AIUsage
from app.models.budget import Budget
from app.models.debt import Debt, DebtType
from app.models.investment import Investment
from app.models.money_view import MoneyView
from app.models.plan import Plan, PlanCategory, PlanStatus, Recurrence
from app.models.savings_goal import SavingsGoal
from app.models.transaction import Transaction, TransactionType
from app.models.user import User
from app.models.user_preferences import UserPreferences
from app.models.user_secret import (
    SECRET_GEMINI_API_KEY,
    SECRET_OPENROUTER_API_KEY,
    UserSecret,
)
from app.services import ai_engine as ai_engine_module
from app.services.ai_agent import _tool_query_financial_data
from app.services.ai_engine import (
    ANALYZE_TOOL,
    AIEngine,
    _cached_anthropic_client,
    _cached_openai_client,
    _default_base_url_for,
    _redact,
    configured_provider_and_model,
    list_provider_models,
    resolve_user_ai_runtime,
    usable_models,
)
from app.services.ai_pricing import estimate_cost
from app.services.secrets import encrypt

from .conftest import _register


@pytest.fixture(autouse=True)
def _clean_ai_caches(monkeypatch):
    # These in-process fixtures emulate specific operator-approved test servers.
    monkeypatch.setattr(get_settings(), "ai_keyless_endpoints", {
        "ollama": ["http://127.0.0.1:11434/v1"],
        "custom": ["http://localhost:1234/v1", "http://localhost:8000/v1"],
    })
    get_cache().delete_prefix("ai:models:")
    _cached_openai_client.cache_clear()
    _cached_anthropic_client.cache_clear()
    yield
    get_cache().delete_prefix("ai:models:")
    _cached_openai_client.cache_clear()
    _cached_anthropic_client.cache_clear()


@pytest.fixture
def engine_db():
    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    session = sessionmaker(bind=eng)()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(eng)


def _openai_msg_resp(
    content: str | None = None,
    tool_calls: list | None = None,
    prompt_tokens: int = 120,
    completion_tokens: int = 45,
):
    return SimpleNamespace(
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens, completion_tokens=completion_tokens
        ),
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content, tool_calls=tool_calls or [])
            )
        ],
    )


def _openai_tc(call_id: str, name: str, args: dict):
    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=json.dumps(args)),
    )


# --- 8-provider support, redaction, pricing, and runtime resolution -----------


def test_all_8_providers_settings_defaults_and_redaction():
    assert len(SUPPORTED_AI_PROVIDERS) == 8
    for prov in (
        "openai",
        "anthropic",
        "gemini",
        "openrouter",
        "groq",
        "typhoon",
        "ollama",
        "custom",
    ):
        s = Settings(_env_file=None, debug=True, jwt_secret_key="x" * 32, ai_provider=prov)
        assert s.ai_provider == prov

    gemini_key = "AIzaSyDummyGeminiSecretKey1234567890"
    openrouter_key = "sk-or-v1-DummyOpenRouterSecret1234567890"
    for key in (gemini_key, openrouter_key):
        redacted = _redact(f"401 header Bearer {key} rejected")
        assert key not in redacted
        assert "REDACTED" in redacted


def test_gemini_and_openrouter_pricing():
    c_pro, src_pro = estimate_cost("gemini-2.5-pro", 1_000_000, 1_000_000, {})
    assert src_pro == "table"
    assert c_pro == pytest.approx(11.25)

    c_flash, _ = estimate_cost("gemini-2.5-flash", 1_000_000, 1_000_000, {})
    assert c_flash == pytest.approx(0.75)

    c_or_oai, src_or = estimate_cost("openai/gpt-4.1-mini", 1_000_000, 1_000_000, {})
    assert src_or == "table"
    assert c_or_oai == pytest.approx(2.00)

    c_or_ant, _ = estimate_cost(
        "anthropic/claude-sonnet-4-6", 1_000_000, 1_000_000, {}
    )
    assert c_or_ant == pytest.approx(18.00)


def test_runtime_resolution_overrides_custom_url_and_sol_model(engine_db, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "openai", raising=False)
    monkeypatch.setattr(settings, "openai_api_key", "sk-proj-env-key-1234567890", raising=False)
    monkeypatch.setattr(settings, "ollama_base_url", "http://localhost:11434/v1", raising=False)
    monkeypatch.setattr(settings, "ollama_model", "llama3.2", raising=False)
    monkeypatch.setattr(settings, "custom_ai_base_url", "", raising=False)

    engine_db.add(
        UserPreferences(
            user_id="u-1",
            ai_provider="openai",
            ai_model="gpt-4o",
            ai_base_url="http://stale-url.local/v1",
        )
    )
    engine_db.add(
        UserSecret(
            user_id="u-1",
            key_name=SECRET_GEMINI_API_KEY,
            encrypted_value=encrypt("AIzaSyStoredGeminiKey1234567890"),
        )
    )
    engine_db.add(
        UserSecret(
            user_id="u-1",
            key_name=SECRET_OPENROUTER_API_KEY,
            encrypted_value=encrypt("sk-or-v1-StoredOpenRouterKey123456"),
        )
    )
    engine_db.commit()

    # Non-ollama/custom provider ignores stale pref_base_url
    prov, model, key, base = resolve_user_ai_runtime(engine_db, "u-1")
    assert (prov, model, base) == ("openai", "gpt-4o", settings.openai_base_url)
    assert key == "sk-proj-env-key-1234567890"

    # Switching via override drops incompatible pref_model & uses override model `sol`
    prov, model, key, base = resolve_user_ai_runtime(
        engine_db,
        "u-1",
        provider_override="ollama",
        model_override="sol",
        base_url_override="http://127.0.0.1:11434/v1",
    )
    assert (prov, model, base) == ("ollama", "sol", "http://127.0.0.1:11434/v1")

    # Provider override without model_override ignores pref_model ("gpt-4o")
    prov2, model2, key2, base2 = resolve_user_ai_runtime(
        engine_db, "u-1", provider_override="gemini"
    )
    assert prov2 == "gemini"
    assert model2 == settings.gemini_model
    assert key2 == "AIzaSyStoredGeminiKey1234567890"
    assert base2 == _default_base_url_for("gemini", settings)

    # Custom provider without base_url raises 503 CUSTOM_AI_BASE_URL
    with pytest.raises(HTTPException) as exc_info:
        AIEngine(engine_db, user_id="u-1", provider_override="custom")
    assert exc_info.value.status_code == 503
    assert "CUSTOM_AI_BASE_URL" in exc_info.value.detail["message"]

    # Custom provider WITH base_url and model="sol" works keyless
    custom_engine = AIEngine(
        engine_db,
        user_id="u-1",
        provider_override="custom",
        model_override="sol",
        base_url_override="http://localhost:8000/v1",
    )
    assert custom_engine.provider == "custom"
    assert custom_engine.model == "sol"
    assert custom_engine.base_url == "http://localhost:8000/v1"

    # Ollama works keyless even when no secret or env key is configured
    ollama_engine = AIEngine(
        engine_db,
        user_id="u-1",
        provider_override="ollama",
        model_override="sol",
    )
    assert ollama_engine.provider == "ollama"
    assert ollama_engine.model == "sol"
    assert ollama_engine.base_url == "http://localhost:11434/v1"

    # Configured default model lookup covers all 8 providers
    assert configured_provider_and_model("openrouter")[1] == settings.openrouter_model
    assert configured_provider_and_model("custom")[1] == settings.custom_ai_model


def test_list_provider_models_gemini_ollama_custom_and_endpoint(client, monkeypatch):
    # Gemini filters imagen/veo/embedding while keeping gemini-*
    captured = {}

    def fake_cached_client(api_key: str, base_url: str, timeout: float):
        captured["api_key"] = api_key
        captured["base_url"] = base_url
        return SimpleNamespace(
            models=SimpleNamespace(
                list=lambda: SimpleNamespace(
                    data=[
                        SimpleNamespace(id="gemini-2.5-flash"),
                        SimpleNamespace(id="gemini-2.5-pro"),
                        SimpleNamespace(id="imagen-3.0-generate-002"),
                        SimpleNamespace(id="veo-2.0-generate-001"),
                        SimpleNamespace(id="text-embedding-004"),
                    ]
                )
            )
        )

    monkeypatch.setattr(ai_engine_module, "_cached_openai_client", fake_cached_client)

    gem_models = usable_models(
        list_provider_models(provider="gemini", api_key="AIzaSyTestKey1234567890123")
    )
    assert [m["id"] for m in gem_models] == ["gemini-2.5-flash", "gemini-2.5-pro"]
    assert "generativelanguage.googleapis.com" in captured["base_url"]

    # Ollama keyless model listing via HTTP endpoint without mutating preferences
    headers, _ = _register(client, email="m8@example.com", username="m8user")
    client.put(
        "/api/preferences",
        json={"ai_provider": "openai", "ai_model": "gpt-4o"},
        headers=headers,
    )

    def fake_ollama_client(api_key: str, base_url: str, timeout: float):
        captured["ollama_key"] = api_key
        captured["ollama_base"] = base_url
        return SimpleNamespace(
            models=SimpleNamespace(
                list=lambda: SimpleNamespace(
                    data=[SimpleNamespace(id="llama3.2"), SimpleNamespace(id="sol")]
                )
            )
        )

    monkeypatch.setattr(ai_engine_module, "_cached_openai_client", fake_ollama_client)

    r = client.get("/api/ai/models?provider=ollama", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provider"] == "ollama"
    assert body["configured"] is True
    assert body["base_url"] == "http://localhost:11434/v1"
    assert "sol" in body["models"]
    assert set(body["supported_providers"]) == set(SUPPORTED_AI_PROVIDERS)
    # Stored user preference stayed untouched
    assert client.get("/api/preferences", headers=headers).json()["ai_provider"] == "openai"

    # Invalid provider query returns 422
    assert client.get("/api/ai/models?provider=bogus", headers=headers).status_code == 422


def test_call_tool_retries_on_max_tokens_parameter_mismatch(engine_db, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "custom", raising=False)
    monkeypatch.setattr(settings, "custom_ai_base_url", "http://localhost:8000/v1", raising=False)

    engine = AIEngine(engine_db, user_id="swap-user")
    seen_kwargs = []

    def fake_create(**kwargs):
        seen_kwargs.append(dict(kwargs))
        if "max_tokens" in kwargs:
            raise RuntimeError("Unsupported parameter: 'max_tokens' is not supported, use 'max_completion_tokens'")
        return _openai_msg_resp(
            tool_calls=[
                _openai_tc("tc1", "provide_recommendations", {"recommendations": []})
            ]
        )

    monkeypatch.setattr(engine._openai.chat.completions, "create", fake_create)
    res = engine._call_tool("sys", "user", ANALYZE_TOOL, operation="analyze")
    assert res == {"recommendations": []}
    assert len(seen_kwargs) == 2
    assert "max_tokens" in seen_kwargs[0]
    assert "max_completion_tokens" in seen_kwargs[1]


# --- Capabilities -------------------------------------------------------------


def test_capabilities_supports_ollama_and_custom(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "custom_ai_base_url", "", raising=False)
    headers, _ = _register(client, email="cap8@example.com", username="cap8user")

    client.put("/api/preferences", json={"ai_provider": "ollama"}, headers=headers)
    r_oll = client.get("/api/capabilities", headers=headers)
    assert r_oll.status_code == 200
    assert r_oll.json()["ai_provider"] == "ollama"
    assert r_oll.json()["ai_configured"] is True
    assert set(r_oll.json()["supported_ai_providers"]) == set(SUPPORTED_AI_PROVIDERS)

    client.put("/api/preferences", json={"ai_provider": "custom"}, headers=headers)
    r_cust_no_url = client.get("/api/capabilities", headers=headers)
    assert r_cust_no_url.json()["ai_configured"] is False

    client.put(
        "/api/preferences",
        json={"ai_provider": "custom", "ai_base_url": "http://localhost:8000/v1"},
        headers=headers,
    )
    r_cust_ok = client.get("/api/capabilities", headers=headers)
    assert r_cust_ok.json()["ai_configured"] is True


# --- Financial Agent chat, tool loop, user isolation, fallback, apply ---------


def test_agent_query_financial_data_isolation_and_aggregations(engine_db):
    today = date.today()
    u1 = User(id="agent-u1", email="au1@example.com", username="au1")
    u2 = User(id="agent-u2", email="au2@example.com", username="au2")
    engine_db.add_all([u1, u2])
    engine_db.add_all(
        [
            Transaction(
                user_id="agent-u1",
                amount=1200,
                type=TransactionType.expense,
                category="food",
                date=today - timedelta(days=2),
                description="Pad Thai",
            ),
            Transaction(
                user_id="agent-u1",
                amount=3000,
                type=TransactionType.income,
                category="salary",
                date=today - timedelta(days=1),
                description="Payroll",
            ),
            # Workspace-scoped transaction must be excluded
            Transaction(
                user_id="agent-u1",
                workspace_id="ws-secret",
                amount=99999,
                type=TransactionType.expense,
                category="food",
                date=today,
                description="Workspace Hidden",
            ),
            # Other user's transaction must NEVER leak
            Transaction(
                user_id="agent-u2",
                amount=88888,
                type=TransactionType.expense,
                category="food",
                date=today,
                description="Other User Secret",
            ),
            Budget(
                user_id="agent-u1",
                name="Food Cap",
                category="food",
                amount=2000,
                period_start=today.replace(day=1),
                period_end=today + timedelta(days=15),
            ),
            Budget(
                user_id="agent-u2",
                name="Other Budget",
                category="food",
                amount=5000,
                period_start=today.replace(day=1),
                period_end=today + timedelta(days=15),
            ),
            SavingsGoal(
                user_id="agent-u1",
                name="Emergency",
                target_amount=10000,
                current_amount=2500,
            ),
            Debt(
                user_id="agent-u1",
                name="Card",
                balance=500,
                original_balance=1000,
                minimum_payment=50,
                debt_type=DebtType.credit_card,
            ),
            Plan(
                user_id="agent-u1",
                title="Monthly Rent Plan",
                category=PlanCategory.expense,
                amount=1000,
                start_date=today,
                recurrence=Recurrence.monthly,
                status=PlanStatus.planned,
            ),
            Investment(
                user_id="agent-u1",
                name="Tech ETF",
                tradingview_symbol="NASDAQ:QQQ",
                units=2,
                cost_basis=800,
                current_price=500,
                currency="USD",
            ),
        ]
    )
    engine_db.commit()

    settings = get_settings()
    # Ollama requires no key
    engine = AIEngine(engine_db, user_id="agent-u1", provider_override="ollama")
    assert settings.ollama_base_url

    res_cat = _tool_query_financial_data(
        engine, {"dataset": "transactions", "mode": "aggregate", "group_by": "category"}
    )
    assert res_cat["total_amount"] == 4200.0
    assert res_cat["total_count"] == 2

    res_month = _tool_query_financial_data(
        engine, {"dataset": "transactions", "mode": "aggregate", "group_by": "month"}
    )
    assert len(res_month["groups"]) >= 1

    res_week = _tool_query_financial_data(
        engine, {"dataset": "transactions", "mode": "aggregate", "group_by": "week"}
    )
    assert len(res_week["groups"]) >= 1

    res_rows = _tool_query_financial_data(
        engine, {"dataset": "transactions", "mode": "rows", "search": "Pad"}
    )
    assert res_rows["total_count"] == 1
    assert res_rows["rows"][0]["description"] == "Pad Thai"

    res_budgets = _tool_query_financial_data(engine, {"dataset": "budgets"})
    assert res_budgets["count"] == 1
    assert res_budgets["total_spent"] == 1200.0

    assert _tool_query_financial_data(engine, {"dataset": "goals"})["total_saved"] == 2500.0
    assert _tool_query_financial_data(engine, {"dataset": "debts"})["total_balance"] == 500.0
    assert _tool_query_financial_data(engine, {"dataset": "plans"})["count"] == 1
    assert (
        _tool_query_financial_data(engine, {"dataset": "investments"})["total_market_value"]
        == 1000.0
    )


def test_agent_chat_openai_tool_loop_and_confirmation_gated_apply(client, monkeypatch):
    headers, user_id = _register(client, email="agent1@example.com", username="agent1")
    client.post(
        "/api/transactions/",
        json={
            "amount": 450.0,
            "type": "expense",
            "category": "dining",
            "date": date.today().isoformat(),
            "description": "Dinner",
        },
        headers=headers,
    )

    turn = {"i": 0}
    captured_models = []

    def fake_create(**kwargs):
        captured_models.append(kwargs.get("model"))
        idx = turn["i"]
        turn["i"] += 1
        if idx == 0:
            return _openai_msg_resp(
                tool_calls=[
                    _openai_tc("c1", "get_financial_summary", {"days": 30}),
                    _openai_tc(
                        "c2",
                        "propose_create_budget",
                        {"name": "Dining Cap", "category": "dining", "amount": 1500},
                    ),
                    _openai_tc(
                        "c3",
                        "propose_create_goal",
                        {"name": "Laptop Fund", "target_amount": 30000, "current_amount": 5000},
                    ),
                    _openai_tc(
                        "c4",
                        "propose_create_plan",
                        {"title": "Bonus Save", "category": "savings", "amount": 5000},
                    ),
                    _openai_tc(
                        "c5",
                        "propose_create_view",
                        {
                            "title": "Dining Tracker",
                            "slug": "dining-tracker",
                            "config": {
                                "schema_version": 1,
                                "layout": {"columns": 12},
                                "widgets": [
                                    {
                                        "id": "dining_kpi",
                                        "title": "Total Spend",
                                        "type": "kpi_card",
                                        "span": 12,
                                        "query": {"metric": "total_expense"},
                                    }
                                ],
                            },
                        },
                    ),
                ],
                prompt_tokens=200,
                completion_tokens=90,
            )
        return _openai_msg_resp(
            content="You spent 450.00 on dining. I prepared 4 proposals for your confirmation.",
            prompt_tokens=250,
            completion_tokens=60,
        )

    monkeypatch.setattr(
        ai_engine_module,
        "_cached_openai_client",
        lambda *_a, **_k: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))
        ),
    )

    r = client.post(
        "/api/ai/chat",
        json={
            "messages": [{"role": "user", "content": "Review dining spend and set up tracking"}],
            "provider": "ollama",
            "model": "sol",
            "base_url": "http://127.0.0.1:11434/v1",
            "active_view_slug": "overview",
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provider"] == "ollama"
    assert body["model"] == "sol"
    assert captured_models == ["sol", "sol"]
    assert "450.00" in body["reply"]
    assert len(body["tool_traces"]) == 5
    assert len(body["proposed_actions"]) == 4

    # Proposals must NOT have persisted any rows yet
    assert client.get("/api/budgets/", headers=headers).json() == []
    assert client.get("/api/savings-goals/", headers=headers).json() == []
    assert client.get("/api/plans/", headers=headers).json() == []
    assert client.get("/api/views/dining-tracker", headers=headers).status_code == 404

    # Now apply each proposed action through /api/ai/agent/apply
    expected_links = {
        "create_budget": "/budgets",
        "create_goal": "/savings",
        "create_plan": "/plans",
        "create_view": "/views/dining-tracker",
    }
    for action in body["proposed_actions"]:
        app_res = client.post(
            "/api/ai/agent/apply",
            json={
                "action_type": action["action_type"],
                "payload": action["payload"],
            },
            headers=headers,
        )
        assert app_res.status_code == 200, app_res.text
        applied = app_res.json()
        assert applied["status"] == "applied"
        assert applied["link"] == expected_links[action["action_type"]]
        assert applied["resource_id"]

    assert len(client.get("/api/budgets/", headers=headers).json()) == 1
    assert len(client.get("/api/savings-goals/", headers=headers).json()) == 1
    assert len(client.get("/api/plans/", headers=headers).json()) == 1
    assert client.get("/api/views/dining-tracker", headers=headers).status_code == 200

    # Invalid apply payload returns 422
    assert (
        client.post(
            "/api/ai/agent/apply",
            json={"action_type": "create_budget", "payload": {"name": "", "amount": -5}},
            headers=headers,
        ).status_code
        == 422
    )

    # Usage metered across both agent turns
    usage = client.get("/api/ai/usage", headers=headers).json()
    assert usage["total_calls"] == 2
    assert usage["total_input_tokens"] == 450


def test_agent_chat_anthropic_tool_loop(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-test-key-1234567890", raising=False)
    headers, _ = _register(client, email="agentant@example.com", username="agentant")

    turn = {"i": 0}

    def fake_messages_create(**kwargs):
        idx = turn["i"]
        turn["i"] += 1
        if idx == 0:
            return SimpleNamespace(
                stop_reason="tool_use",
                usage=SimpleNamespace(input_tokens=110, output_tokens=40),
                content=[
                    SimpleNamespace(
                        type="tool_use",
                        id="toolu_1",
                        name="run_cashflow_forecast",
                        input={"months_ahead": 6},
                    )
                ],
            )
        return SimpleNamespace(
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=150, output_tokens=30),
            content=[SimpleNamespace(type="text", text="6-month forecast computed.")],
        )

    monkeypatch.setattr(
        ai_engine_module,
        "_cached_anthropic_client",
        lambda *_a, **_k: SimpleNamespace(
            messages=SimpleNamespace(create=fake_messages_create)
        ),
    )

    r = client.post(
        "/api/ai/chat",
        json={
            "messages": [{"role": "user", "content": "Forecast next 6 months"}],
            "provider": "anthropic",
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provider"] == "anthropic"
    assert "6-month forecast" in body["reply"]
    assert body["tool_traces"][0]["tool"] == "run_cashflow_forecast"


def test_agent_chat_tool_unsupported_graceful_fallback_and_secret_redaction(client, monkeypatch):
    headers, _ = _register(client, email="agentfb@example.com", username="agentfb")

    def fake_create(**kwargs):
        if "tools" in kwargs:
            raise RuntimeError("400 Bad Request: tool calling is not supported on this model")
        return _openai_msg_resp(content="Fallback answer using 90d summary.", prompt_tokens=80, completion_tokens=20)

    monkeypatch.setattr(
        ai_engine_module,
        "_cached_openai_client",
        lambda *_a, **_k: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))
        ),
    )

    r = client.post(
        "/api/ai/chat",
        json={
            "messages": [{"role": "user", "content": "How am I doing?"}],
            "provider": "custom",
            "base_url": "http://localhost:1234/v1",
            "model": "local-instruct",
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "Fallback answer" in body["reply"]
    assert len(body["warnings"]) == 1
    assert [t["tool"] for t in body["tool_traces"]] == [
        "get_financial_summary",
        "list_user_views",
    ]

    # Complete provider failure returns 502 with secret redacted
    secret = "sk-or-v1-LeakedSecretToken1234567890"
    monkeypatch.setattr(
        ai_engine_module,
        "_cached_openai_client",
        lambda *_a, **_k: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **_kw: (_ for _ in ()).throw(
                        RuntimeError(f"401 Unauthorized Bearer {secret}")
                    )
                )
            )
        ),
    )
    r_err = client.post(
        "/api/ai/chat",
        json={
            "messages": [{"role": "user", "content": "Hello"}],
            "provider": "openrouter",
        },
        headers=headers,
    )
    # Without openrouter key -> 503; with openrouter key -> 502 redacted
    assert r_err.status_code == 503

    # Restore original _cached_openai_client before /api/secrets PUT calls cache_clear()
    monkeypatch.undo()
    client.put(
        f"/api/secrets/{SECRET_OPENROUTER_API_KEY}",
        json={"value": secret},
        headers=headers,
    )
    monkeypatch.setattr(
        ai_engine_module,
        "_cached_openai_client",
        lambda *_a, **_k: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **_kw: (_ for _ in ()).throw(
                        RuntimeError(f"401 Unauthorized Bearer {secret}")
                    )
                )
            )
        ),
    )
    r_err2 = client.post(
        "/api/ai/chat",
        json={
            "messages": [{"role": "user", "content": "Hello"}],
            "provider": "openrouter",
        },
        headers=headers,
    )
    assert r_err2.status_code == 502
    assert secret not in r_err2.text
    assert "REDACTED" in r_err2.text


# --- Iterative generate-view, forecast, preview, history delete ---------------


def test_iterative_generate_view_normalization_and_ollama_json_fallback(client, monkeypatch):
    headers, _ = _register(client, email="gviter@example.com", username="gviter")
    captured_prompts = []

    def fake_create(**kwargs):
        captured_prompts.append(kwargs["messages"][-1]["content"])
        if "tools" in kwargs:
            return _openai_msg_resp(tool_calls=[])
        # JSON fallback returns quirks: span=5 (normalizes to 4), duplicate/bad ids, None lists
        payload = {
            "title": "Refined Dining View",
            "description": "Updated with bar chart",
            "config": {
                "schema_version": None,
                "global_filters": {
                    "date_range": "30d",
                    "categories": ["dining", None],
                    "exclude_categories": None,
                    "tags": None,
                },
                "category_groups": {"Eating": ["dining", None], "Empty": None},
                "widgets": [
                    {
                        "id": "01 bad id!",
                        "title": "Spend",
                        "type": "kpi_card",
                        "span": 5,
                        "query": {"metric": "total_expense", "categories": None},
                    },
                    {
                        "id": "01 bad id!",
                        "title": "By Month",
                        "type": "bar_chart",
                        "span": 7,
                        "query": {"group_by": "month"},
                    },
                ],
            },
        }
        return _openai_msg_resp(
            content=f"```json\n{json.dumps(payload)}\n```",
            prompt_tokens=300,
            completion_tokens=120,
        )

    monkeypatch.setattr(
        ai_engine_module,
        "_cached_openai_client",
        lambda *_a, **_k: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))
        ),
    )

    existing_cfg = {
        "schema_version": 1,
        "layout": {"columns": 12},
        "widgets": [
            {
                "id": "kpi_1",
                "title": "Existing",
                "type": "kpi_card",
                "span": 12,
                "query": {"metric": "total_expense"},
            }
        ],
    }
    r = client.post(
        "/api/ai/generate-view",
        json={
            "prompt": "Add a monthly bar chart",
            "current_title": "Original View",
            "current_config": existing_cfg,
            "provider": "ollama",
            "model": "sol",
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provider"] == "ollama"
    assert body["model"] == "sol"
    assert "Original View" in captured_prompts[0]
    assert "kpi_1" in captured_prompts[0]

    widgets = body["config"]["widgets"]
    assert widgets[0]["span"] == 4
    assert widgets[1]["span"] == 6
    assert widgets[0]["id"] != widgets[1]["id"]
    assert body["config"]["global_filters"]["categories"] == ["dining"]
    assert body["config"]["category_groups"] == {"Eating": ["dining"]}


def test_forecast_body_and_query_and_views_preview_and_history_delete(client, monkeypatch):
    # Unauthenticated check before _register populates TestClient session cookies
    assert client.post("/api/views/preview", json={"config": {"widgets": []}}).status_code in (401, 403)

    headers, user_id = _register(client, email="misc@example.com", username="miscuser")
    other_headers, _ = _register(client, email="misc2@example.com", username="miscuser2")

    client.post(
        "/api/transactions/",
        json={
            "amount": 500.0,
            "type": "expense",
            "category": "groceries",
            "date": date.today().isoformat(),
            "description": "Market",
        },
        headers=headers,
    )

    # Forecast accepts JSON body overrides as well as ?months= query param
    monkeypatch.setattr(
        ai_engine_module,
        "_cached_openai_client",
        lambda *_a, **_k: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **_kw: _openai_msg_resp(
                        tool_calls=[
                            _openai_tc(
                                "fc1",
                                "provide_forecast",
                                {
                                    "projected_balance": 1000.0,
                                    "projected_income": 3000.0,
                                    "projected_expenses": 2000.0,
                                    "insights": ["Stable", "Watch food", "Save more"],
                                },
                            )
                        ]
                    )
                )
            )
        ),
    )

    r_fc = client.post(
        "/api/ai/forecast",
        json={"months_ahead": 9, "provider": "ollama", "model": "sol"},
        headers=headers,
    )
    assert r_fc.status_code == 200, r_fc.text
    fc = r_fc.json()
    assert fc["months_ahead"] == 9
    assert fc["provider"] == "ollama"
    assert fc["model"] == "sol"

    r_fc_q = client.post("/api/ai/forecast?months=5", json={"provider": "ollama"}, headers=headers)
    assert r_fc_q.status_code == 200
    assert r_fc_q.json()["months_ahead"] == 5

    # POST /api/views/preview renders widgets without saving any MoneyView row
    preview_cfg = {
        "schema_version": 1,
        "global_filters": {"date_range": "30d"},
        "widgets": [
            {
                "id": "prev_exp",
                "title": "Expenses",
                "type": "kpi_card",
                "span": 12,
                "query": {"metric": "total_expense"},
            }
        ],
    }
    r_prev = client.post(
        "/api/views/preview",
        json={"title": "Draft Preview", "config": preview_cfg},
        headers=headers,
    )
    assert r_prev.status_code == 200, r_prev.text
    prev_body = r_prev.json()
    assert prev_body["slug"] == "preview"
    assert prev_body["title"] == "Draft Preview"
    assert prev_body["widgets"][0]["data"]["value"] == 500.0
    assert client.get("/api/views/preview", headers=headers).status_code == 404

    # Invalid YAML in preview returns 422
    assert (
        client.post(
            "/api/views/preview",
            json={"raw": "schema_version: 99\nwidgets: []", "format": "yaml"},
            headers=headers,
        ).status_code
        == 422
    )

    # DELETE /api/ai/history/{rec_id} deletes owned recommendation and rejects other user
    from app.database import get_db
    from app.main import app

    gen = app.dependency_overrides[get_db]()
    db = next(gen)
    try:
        rec = AIRecommendation(
            user_id=user_id,
            recommendation="Trim subscriptions",
            confidence=0.9,
            category="subscriptions",
            action_type=ActionType.reduce,
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        rec_id = rec.id
    finally:
        gen.close()

    assert client.delete(f"/api/ai/history/{rec_id}", headers=other_headers).status_code == 404
    r_del = client.delete(f"/api/ai/history/{rec_id}", headers=headers)
    assert r_del.status_code == 200
    assert client.get("/api/ai/history", headers=headers).json() == []


def test_agent_chat_formats_model_not_found_and_auth_cleanly(client, monkeypatch):
    headers, _ = _register(client, email="agent404@example.com", username="agent404")
    settings = get_settings()
    monkeypatch.setattr(settings, "openai_api_key", "sk-proj-testkey1234567890", raising=False)

    calls = {"n": 0}

    def raise_not_found(**_kw):
        calls["n"] += 1
        err = RuntimeError(
            "Error code: 404 - {'error': {'message': 'The model `sol` does not exist or you do not have access to it.', 'type': 'invalid_request_error', 'param': None, 'code': 'model_not_found'}}"
        )
        err.status_code = 404  # type: ignore[attr-defined]
        raise err

    monkeypatch.setattr(
        ai_engine_module,
        "_cached_openai_client",
        lambda *_a, **_k: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=raise_not_found))
        ),
    )

    r = client.post(
        "/api/ai/chat",
        json={
            "messages": [{"role": "user", "content": "Hello"}],
            "provider": "openai",
            "model": "sol",
        },
        headers=headers,
    )
    assert r.status_code == 502
    # Must NOT retry toolless fallback for a 404 model_not_found
    assert calls["n"] == 1
    msg = r.json()["detail"]["message"]
    assert "Model 'sol' is not available on openai." in msg
    assert "'error': {'message'" not in msg
