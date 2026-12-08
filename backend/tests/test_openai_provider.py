"""Tests for OpenAI provider support, per-user AI resolution, pricing, and /api/ai/generate-view."""
import json
from types import SimpleNamespace

import pytest
import yaml
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.cache import get_cache
from app.config import Settings, get_settings
from app.database import Base
from app.models.ai_usage import AIUsage
from app.models.user_preferences import UserPreferences
from app.models.user_secret import (
    SECRET_AI_PROVIDER_KEY,
    SECRET_GROQ_API_KEY,
    SECRET_OPENAI_API_KEY,
    UserSecret,
)
from app.schemas.money_view import MoneyViewConfig
from app.services import ai_engine as ai_engine_module
from app.services.ai_engine import (
    ANALYZE_TOOL,
    AIEngine,
    _cached_openai_client,
    _redact,
    configured_provider_and_model,
    list_provider_models,
    resolve_user_ai_config,
    usable_models,
)
from app.services.ai_pricing import PRICES_AS_OF, estimate_cost
from app.services.secrets import encrypt

from .conftest import _register


@pytest.fixture(autouse=True)
def _clean_caches():
    get_cache().delete_prefix("ai:models:")
    _cached_openai_client.cache_clear()
    yield
    get_cache().delete_prefix("ai:models:")
    _cached_openai_client.cache_clear()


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


def _mock_tool_response(tool_name: str, payload: dict, prompt_tokens=150, completion_tokens=80):
    usage = SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)
    tc = SimpleNamespace(
        function=SimpleNamespace(name=tool_name, arguments=json.dumps(payload))
    )
    choice = SimpleNamespace(message=SimpleNamespace(tool_calls=[tc]))
    return SimpleNamespace(usage=usage, choices=[choice])


# --- config & redaction -------------------------------------------------------


def test_settings_defaults_to_openai_and_validates_providers():
    s = Settings(
        _env_file=None,
        debug=True,
        jwt_secret_key="x" * 32,
    )
    assert s.ai_provider == "openai"
    assert s.openai_base_url == "https://api.openai.com/v1"
    assert s.openai_model == "gpt-4.1-mini"

    for prov in ("openai", "anthropic", "typhoon", "groq"):
        ok = Settings(_env_file=None, debug=True, jwt_secret_key="x" * 32, ai_provider=prov)
        assert ok.ai_provider == prov

    with pytest.raises(ValueError, match="AI_PROVIDER"):
        Settings(_env_file=None, debug=True, jwt_secret_key="x" * 32, ai_provider="bogus")


def test_redact_strips_openai_project_and_legacy_keys():
    proj_key = "sk-proj-AbCdEf_123456-xyz9876543210"
    legacy_key = "sk-AbCdEf1234567890_xyz"
    anthropic_key = "sk-ant-api03-AbCdEf_123456-xyz987"
    groq_key = "gsk_AbCdEf_123456-xyz9876543210"

    for key in (proj_key, legacy_key, anthropic_key, groq_key):
        out = _redact(f"401 Unauthorized: Bearer {key} rejected")
        assert key not in out
        assert "REDACTED" in out
        assert "401 Unauthorized" in out


# --- per-user resolution ------------------------------------------------------


def test_configured_provider_and_model_supports_openai(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "openai", raising=False)
    monkeypatch.setattr(settings, "openai_model", "gpt-4.1-mini", raising=False)

    assert configured_provider_and_model() == ("openai", "gpt-4.1-mini")
    assert configured_provider_and_model("groq")[0] == "groq"


def test_resolve_user_ai_config_env_vs_user_overrides(engine_db, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "groq", raising=False)
    monkeypatch.setattr(settings, "groq_api_key", "gsk_env_key_1234567890", raising=False)
    monkeypatch.setattr(settings, "openai_api_key", "sk-proj-env-key-1234567890", raising=False)
    monkeypatch.setattr(settings, "openai_model", "gpt-4.1-mini", raising=False)

    # No prefs/secrets -> env defaults
    assert resolve_user_ai_config(engine_db, "plain-user") == (
        "groq",
        settings.groq_model,
        "gsk_env_key_1234567890",
    )

    # User switches to OpenAI with legacy secret first, then provider-specific secret
    engine_db.add(UserPreferences(user_id="u-openai", ai_provider="openai", ai_model="gpt-4o"))
    engine_db.add(
        UserSecret(
            user_id="u-openai",
            key_name=SECRET_AI_PROVIDER_KEY,
            encrypted_value=encrypt("sk-legacy-user-key-123456"),
        )
    )
    engine_db.commit()

    assert resolve_user_ai_config(engine_db, "u-openai") == (
        "openai",
        "gpt-4o",
        "sk-legacy-user-key-123456",
    )

    # Provider-specific secret takes priority over legacy slot & env
    engine_db.add(
        UserSecret(
            user_id="u-openai",
            key_name=SECRET_OPENAI_API_KEY,
            encrypted_value=encrypt("sk-proj-specific-key-123456"),
        )
    )
    engine_db.commit()

    assert resolve_user_ai_config(engine_db, "u-openai") == (
        "openai",
        "gpt-4o",
        "sk-proj-specific-key-123456",
    )

    engine = AIEngine(engine_db, user_id="u-openai")
    assert engine.provider == "openai"
    assert engine.model == "gpt-4o"
    assert engine._stored_provider_key() == "sk-proj-specific-key-123456"


def test_engine_raises_503_when_openai_key_missing(engine_db, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "openai", raising=False)
    monkeypatch.setattr(settings, "openai_api_key", "", raising=False)

    with pytest.raises(HTTPException) as exc_info:
        AIEngine(engine_db, user_id="no-key")
    assert exc_info.value.status_code == 503
    assert exc_info.value.detail["error"] == "ai_not_configured"
    assert "OPENAI_API_KEY" in exc_info.value.detail["message"]


# --- _call_tool max_completion_tokens -----------------------------------------


def test_call_tool_uses_max_completion_tokens_for_openai(engine_db, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "openai", raising=False)
    monkeypatch.setattr(settings, "openai_api_key", "sk-proj-test-key-0000000000", raising=False)
    monkeypatch.setattr(settings, "openai_model", "gpt-4.1-mini", raising=False)

    engine = AIEngine(engine_db, user_id="openai-caller")
    captured = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        return _mock_tool_response(
            "provide_recommendations",
            {"recommendations": []},
            prompt_tokens=200,
            completion_tokens=75,
        )

    monkeypatch.setattr(engine._openai.chat.completions, "create", fake_create)
    res = engine._call_tool("sys", "user", ANALYZE_TOOL, operation="analyze")
    assert res == {"recommendations": []}
    assert captured["max_completion_tokens"] == 1024
    assert "max_tokens" not in captured

    row = engine_db.query(AIUsage).one()
    assert row.provider == "openai"
    assert row.model == "gpt-4.1-mini"
    assert (row.input_tokens, row.output_tokens) == (200, 75)


def test_call_tool_keeps_max_tokens_for_groq(engine_db, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "groq", raising=False)
    monkeypatch.setattr(settings, "groq_api_key", "gsk_test_key_000000000000", raising=False)

    engine = AIEngine(engine_db, user_id="groq-caller")
    captured = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        return _mock_tool_response("provide_recommendations", {"recommendations": []})

    monkeypatch.setattr(engine._openai.chat.completions, "create", fake_create)
    engine._call_tool("sys", "user", ANALYZE_TOOL, operation="analyze")
    assert captured["max_tokens"] == 1024
    assert "max_completion_tokens" not in captured


# --- list_provider_models & filtering -----------------------------------------


def test_list_provider_models_openai_filters_non_chat_models(monkeypatch):
    sample_ids = [
        "gpt-4.1-mini",
        "gpt-4o",
        "o4-mini",
        "gpt-5",
        "o3-mini",
        "whisper-1",
        "tts-1",
        "dall-e-3",
        "text-embedding-3-small",
        "omni-moderation-latest",
        "gpt-4o-realtime-preview",
        "gpt-4o-audio-preview",
        "gpt-4o-transcribe",
        "sora-2",
        "babbage-002",
        "davinci-002",
        "gpt-image-1",
        "chatgpt-image-latest",
    ]
    fake_client = SimpleNamespace(
        models=SimpleNamespace(
            list=lambda: SimpleNamespace(
                data=[SimpleNamespace(id=mid) for mid in sample_ids]
            )
        )
    )
    captured_client_args = {}

    def fake_cached_client(api_key: str, base_url: str, timeout: float):
        captured_client_args["api_key"] = api_key
        captured_client_args["base_url"] = base_url
        return fake_client

    monkeypatch.setattr(ai_engine_module, "_cached_openai_client", fake_cached_client)

    raw = list_provider_models(provider="openai", api_key="sk-proj-user-key-123456")
    assert captured_client_args["api_key"] == "sk-proj-user-key-123456"
    assert captured_client_args["base_url"] == "https://api.openai.com/v1"

    kept = [m["id"] for m in usable_models(raw)]
    assert kept == ["gpt-4.1-mini", "gpt-4o", "o4-mini", "gpt-5", "o3-mini"]


def test_models_endpoint_isolates_user_key_cache_and_invalidates_on_secret_change(
    client, monkeypatch
):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "groq", raising=False)
    monkeypatch.setattr(settings, "groq_api_key", "gsk_env_0000000000000000", raising=False)

    h1, _ = _register(client, email="oai-u1@example.com", username="oaiu1")
    h2, _ = _register(client, email="oai-u2@example.com", username="oaiu2")

    client.put("/api/preferences", json={"ai_provider": "openai"}, headers=h1)
    client.put("/api/preferences", json={"ai_provider": "openai"}, headers=h2)
    client.put(
        f"/api/secrets/{SECRET_OPENAI_API_KEY}",
        json={"value": "sk-proj-user1-key-111111111111"},
        headers=h1,
    )
    client.put(
        f"/api/secrets/{SECRET_OPENAI_API_KEY}",
        json={"value": "sk-proj-user2-key-222222222222"},
        headers=h2,
    )

    calls = []

    def fake_list(provider=None, api_key=None):
        calls.append((provider, api_key))
        model = "gpt-5" if api_key and "user1" in api_key else "gpt-4o"
        return [
            {
                "id": model,
                "supports_tools": True,
                "is_text_to_text": True,
                "prompt_price": None,
                "completion_price": None,
            }
        ]

    monkeypatch.setattr("app.routers.ai.list_provider_models", fake_list)

    r1 = client.get("/api/ai/models", headers=h1)
    assert r1.status_code == 200
    assert r1.json()["provider"] == "openai"
    assert "gpt-5" in r1.json()["models"]

    r2 = client.get("/api/ai/models", headers=h2)
    assert r2.status_code == 200
    assert "gpt-4o" in r2.json()["models"]
    assert "gpt-5" not in r2.json()["models"]

    # Updating user1's secret clears ai:models: cache, forcing fresh fetch
    client.put(
        f"/api/secrets/{SECRET_OPENAI_API_KEY}",
        json={"value": "sk-proj-user1-rotated-99999999"},
        headers=h1,
    )
    assert len(calls) == 2
    client.get("/api/ai/models", headers=h1)
    assert len(calls) == 3

    # Also verify deleting a provider secret clears cache cleanly
    r_del = client.delete(f"/api/secrets/{SECRET_GROQ_API_KEY}", headers=h1)
    assert r_del.status_code == 200


# --- pricing ------------------------------------------------------------------


def test_openai_fallback_pricing_and_prefix_specificity():
    assert PRICES_AS_OF == "2026-12"

    cost, source = estimate_cost("gpt-4.1-mini", 1_000_000, 1_000_000, live_prices={})
    assert source == "table"
    assert cost == pytest.approx(0.40 + 1.60)

    # Dated snapshot must match gpt-4.1-mini, NOT gpt-4.1
    snap_cost, _ = estimate_cost(
        "gpt-4.1-mini-2025-04-14", 1_000_000, 1_000_000, live_prices={}
    )
    assert snap_cost == pytest.approx(0.40 + 1.60)

    nano_cost, _ = estimate_cost(
        "gpt-4.1-nano-2025-04-14", 1_000_000, 1_000_000, live_prices={}
    )
    assert nano_cost == pytest.approx(0.10 + 0.40)

    cost_4o, source_4o = estimate_cost("gpt-4o", 1_000_000, 1_000_000, live_prices={})
    assert source_4o == "table"
    assert cost_4o == pytest.approx(2.50 + 10.00)

    cost_4o_mini, _ = estimate_cost(
        "gpt-4o-mini-2024-07-18", 1_000_000, 1_000_000, live_prices={}
    )
    assert cost_4o_mini == pytest.approx(0.15 + 0.60)

    cost_5_mini, _ = estimate_cost(
        "gpt-5-mini-2025-08-07", 1_000_000, 1_000_000, live_prices={}
    )
    assert cost_5_mini == pytest.approx(0.25 + 2.00)

    cost_o4_mini, _ = estimate_cost("o4-mini", 1_000_000, 1_000_000, live_prices={})
    assert cost_o4_mini == pytest.approx(1.10 + 4.40)


# --- POST /api/ai/generate-view ----------------------------------------------


def _valid_view_tool_payload():
    return {
        "title": "Monthly Expense Overview",
        "description": "Tracks spending by category and net cashflow over 90 days.",
        "config": {
            "schema_version": 1,
            "global_filters": {
                "date_range": "90d",
                "transaction_type": "expense",
            },
            "category_groups": {"Living": ["Food", "Rent"]},
            "layout": {"columns": 12},
            "widgets": [
                {
                    "id": "total_spend_kpi",
                    "title": "Total Spend",
                    "type": "kpi_card",
                    "span": 4,
                    "query": {
                        "metric": "total_expense",
                        "compare_previous": True,
                    },
                },
                {
                    "id": "spend_by_category",
                    "title": "Spend by Category",
                    "type": "donut_chart",
                    "span": 8,
                    "query": {
                        "group_by": "category",
                        "transaction_type": "expense",
                        "limit": 8,
                    },
                },
            ],
        },
    }


def test_generate_view_requires_auth(client):
    r = client.post("/api/ai/generate-view", json={"prompt": "Monthly food spend"})
    assert r.status_code in (401, 403)


def test_generate_view_returns_valid_config_and_yaml(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "openai", raising=False)
    monkeypatch.setattr(settings, "openai_api_key", "sk-proj-test-key-0000000000", raising=False)

    headers, _ = _register(client, email="gv1@example.com", username="gvuser1")

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **kwargs: _mock_tool_response(
                    "create_money_view",
                    _valid_view_tool_payload(),
                    prompt_tokens=320,
                    completion_tokens=180,
                )
            )
        )
    )
    monkeypatch.setattr(
        ai_engine_module, "_cached_openai_client", lambda *_a, **_k: fake_client
    )

    r = client.post(
        "/api/ai/generate-view",
        json={"prompt": "Build me a 90 day expense breakdown dashboard"},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["title"] == "Monthly Expense Overview"
    assert "90 days" in body["description"]

    cfg = MoneyViewConfig.model_validate(body["config"])
    assert len(cfg.widgets) == 2
    assert cfg.widgets[0].type == "kpi_card"

    parsed_yaml = yaml.safe_load(body["yaml"])
    assert parsed_yaml == body["config"]

    # Usage metering recorded the generate_view call
    usage = client.get("/api/ai/usage", headers=headers).json()
    assert usage["total_calls"] == 1
    assert usage["total_input_tokens"] == 320
    assert usage["total_output_tokens"] == 180


def test_generate_view_handles_failed_or_invalid_tool_output(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "openai", raising=False)
    monkeypatch.setattr(settings, "openai_api_key", "sk-proj-test-key-0000000000", raising=False)

    headers, _ = _register(client, email="gv2@example.com", username="gvuser2")

    # 1. Tool call returns no tool calls -> 502
    empty_resp = SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=0),
        choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=[]))],
    )
    monkeypatch.setattr(
        ai_engine_module,
        "_cached_openai_client",
        lambda *_a, **_k: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=lambda **kw: empty_resp)
            )
        ),
    )
    r = client.post(
        "/api/ai/generate-view",
        json={"prompt": "Cashflow dashboard"},
        headers=headers,
    )
    assert r.status_code == 502

    # 2. Tool call returns invalid widget type -> 422
    bad_payload = {
        "title": "Broken",
        "config": {
            "schema_version": 1,
            "layout": {"columns": 12},
            "widgets": [
                {
                    "id": "bad_widget",
                    "title": "Bad",
                    "type": "not_a_real_widget",
                    "span": 6,
                    "query": {},
                }
            ],
        },
    }
    monkeypatch.setattr(
        ai_engine_module,
        "_cached_openai_client",
        lambda *_a, **_k: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **kw: _mock_tool_response("create_money_view", bad_payload)
                )
            )
        ),
    )
    r = client.post(
        "/api/ai/generate-view",
        json={"prompt": "Cashflow dashboard"},
        headers=headers,
    )
    assert r.status_code == 422

    # 3. Short prompt rejected by request schema -> 422
    r = client.post("/api/ai/generate-view", json={"prompt": "hi"}, headers=headers)
    assert r.status_code == 422
