"""Provider boundaries use synthetic data and client doubles only."""

from types import SimpleNamespace

import pytest
from app.config import get_settings
from app.services import ai_engine
from app.services.ai_endpoints import select_endpoint
from fastapi import HTTPException

from tests.conftest import _register

MAIN = "https://one.example.invalid/v1"
OTHER = "https://two.example.invalid/v1"


@pytest.fixture
def catalog(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "openai_base_url", MAIN)
    monkeypatch.setattr(settings, "openai_api_key", "synthetic-marker")
    monkeypatch.setattr(settings, "custom_ai_base_url", MAIN)
    monkeypatch.setattr(settings, "custom_ai_api_key", "synthetic-marker")
    monkeypatch.setattr(settings, "ai_keyless_endpoints", {"custom": [OTHER]})
    captured = []

    def record(key, endpoint, timeout):
        captured.append((key, endpoint))
        return SimpleNamespace(
            models=SimpleNamespace(list=lambda: SimpleNamespace(data=[]))
        )

    monkeypatch.setattr(ai_engine, "_cached_openai_client", record)
    return captured


def test_named_provider_cannot_change_destination(client, catalog):
    headers, _ = _register(client)
    options = {"provider": "openai", "base_url": OTHER}
    replies = [
        client.get("/api/ai/models", params=options, headers=headers),
        client.post(
            "/api/ai/chat",
            json={**options, "messages": [{"role": "user", "content": "Hello"}]},
            headers=headers,
        ),
        client.put(
            "/api/preferences",
            json={"ai_provider": "openai", "ai_base_url": OTHER},
            headers=headers,
        ),
    ]
    for reply in replies:
        assert reply.status_code == 422
        assert "synthetic-marker" not in reply.text and OTHER not in reply.text
    assert not catalog
    with pytest.raises(ValueError):
        ai_engine.list_provider_models("openai", base_url=OTHER)
    assert not catalog
    ai_engine.AIEngine(None, provider_override="openai", base_url_override=MAIN + "/")
    assert catalog == [("synthetic-marker", MAIN)]


def test_approved_alternative_never_receives_keys(catalog, monkeypatch):
    monkeypatch.setattr(ai_engine, "_lookup_stored_secret", lambda *_: "stored-marker")
    ai_engine.AIEngine(None, provider_override="custom", base_url_override=OTHER)
    ai_engine.list_provider_models("custom", base_url=OTHER)
    ai_engine.list_provider_models("custom", api_key="stored-marker", base_url=OTHER)
    assert catalog == [("no-key", OTHER)] * 3
    ai_engine.AIEngine(None, provider_override="custom")
    assert catalog[-1] == ("stored-marker", MAIN)


def test_saved_endpoint_and_provider_switch(client, catalog):
    headers, _ = _register(client)
    saved = client.put(
        "/api/preferences",
        headers=headers,
        json={"ai_provider": "custom", "ai_base_url": OTHER, "ai_model": "example"},
    )
    assert saved.status_code == 200
    assert client.get("/api/ai/models", headers=headers).status_code == 200
    assert catalog == [("no-key", OTHER)]
    switched = client.put(
        "/api/preferences", headers=headers, json={"ai_provider": "openai"}
    )
    assert switched.status_code == 200
    assert (
        switched.json()["ai_base_url"] is None and switched.json()["ai_model"] is None
    )


@pytest.mark.parametrize("suffix", ["/unapproved", "?q=1", "#alias", "/../v1"])
def test_endpoint_is_exact(catalog, suffix):
    with pytest.raises(ValueError):
        select_endpoint("custom", OTHER + suffix)
    assert not catalog


def test_unapproved_stored_address_fails_closed(catalog, monkeypatch):
    monkeypatch.setattr(
        ai_engine, "_lookup_user_ai_prefs", lambda *_: ("custom", None, OTHER)
    )
    monkeypatch.setattr(get_settings(), "ai_keyless_endpoints", {})
    with pytest.raises(HTTPException) as raised:
        ai_engine.AIEngine(None, user_id="synthetic")
    assert raised.value.status_code == 422
    assert not catalog


def test_sdk_clients_do_not_follow_redirects():
    for client in (
        ai_engine._cached_openai_client("sample", MAIN, 2),
        ai_engine._cached_anthropic_client("sample", 2),
    ):
        try:
            assert client._client.follow_redirects is False
        finally:
            client.close()
    ai_engine._cached_openai_client.cache_clear()
    ai_engine._cached_anthropic_client.cache_clear()


def test_disabled_stored_address_keeps_usage_available(client, catalog, monkeypatch):
    headers, _ = _register(client)
    monkeypatch.setattr(
        ai_engine, "_lookup_user_ai_prefs", lambda *_: ("custom", None, OTHER)
    )
    monkeypatch.setattr(get_settings(), "ai_keyless_endpoints", {})
    result = client.get("/api/ai/usage", headers=headers)
    assert result.status_code == 200
    assert result.json()["total_calls"] == 0
    assert not catalog


def test_opaque_provider_errors_do_not_echo_details_or_inject_finances(
    client, catalog, monkeypatch, capsys
):
    from app.routers import ai
    from loguru import logger

    headers, _ = _register(client)
    calls = []
    logs = []
    marker = "opaque-sensitive-content-from-provider"

    def unavailable(*args, **kwargs):
        calls.append(kwargs)
        raise RuntimeError(f"unavailable: {marker}")

    completion = SimpleNamespace(create=unavailable)
    monkeypatch.setattr(
        ai_engine,
        "_cached_openai_client",
        lambda *_: SimpleNamespace(chat=SimpleNamespace(completions=completion)),
    )
    monkeypatch.setattr(ai, "_fetch_user_models_catalog", unavailable)
    sink = logger.add(logs.append)
    try:
        reply = client.post(
            "/api/ai/chat",
            headers=headers,
            json={
                "provider": "openai",
                "messages": [{"role": "user", "content": "Hello"}],
            },
        )
        assert reply.status_code == 502
        assert len(calls) == 1
        result = client.get(
            "/api/ai/models", params={"provider": "openai"}, headers=headers
        )
        assert result.status_code == 200 and result.json()["stale"]
        assert len(calls) == 2
        assert (
            marker
            not in reply.text + result.text + "".join(logs) + capsys.readouterr().err
        )
    finally:
        logger.remove(sink)
