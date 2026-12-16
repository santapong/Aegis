"""Provider boundaries use synthetic data and client doubles only."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.config import get_settings
from app.services import ai_engine
from app.services.ai_endpoints import select_endpoint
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
        return SimpleNamespace(models=SimpleNamespace(list=lambda: SimpleNamespace(data=[])))

    monkeypatch.setattr(ai_engine, "_cached_openai_client", record)
    return captured


def test_named_provider_cannot_change_destination(client, catalog):
    headers, _ = _register(client)
    options = {"provider": "openai", "base_url": OTHER}
    replies = [
        client.get("/api/ai/models", params=options, headers=headers),
        client.post("/api/ai/chat", json={**options, "messages": [{"role": "user", "content": "Hello"}]},
                    headers=headers),
        client.put("/api/preferences", json={"ai_provider": "openai", "ai_base_url": OTHER},
                   headers=headers),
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
    saved = client.put("/api/preferences", headers=headers, json={
        "ai_provider": "custom", "ai_base_url": OTHER, "ai_model": "example"
    })
    assert saved.status_code == 200
    assert client.get("/api/ai/models", headers=headers).status_code == 200
    assert catalog == [("no-key", OTHER)]
    switched = client.put("/api/preferences", headers=headers, json={"ai_provider": "openai"})
    assert switched.status_code == 200
    assert switched.json()["ai_base_url"] is None and switched.json()["ai_model"] is None


@pytest.mark.parametrize("suffix", ["/unapproved", "?q=1", "#alias", "/../v1"])
def test_endpoint_is_exact(catalog, suffix):
    with pytest.raises(ValueError):
        select_endpoint("custom", OTHER + suffix)
    assert not catalog


def test_unapproved_stored_address_fails_closed(catalog, monkeypatch):
    monkeypatch.setattr(ai_engine, "_lookup_user_ai_prefs", lambda *_: ("custom", None, OTHER))
    monkeypatch.setattr(get_settings(), "ai_keyless_endpoints", {})
    with pytest.raises(HTTPException) as raised:
        ai_engine.AIEngine(None, user_id="synthetic")
    assert raised.value.status_code == 422
    assert not catalog


def test_sdk_clients_do_not_follow_redirects():
    for client in (ai_engine._cached_openai_client("sample", MAIN, 2),
                   ai_engine._cached_anthropic_client("sample", 2)):
        try:
            assert client._client.follow_redirects is False
        finally:
            client.close()
    ai_engine._cached_openai_client.cache_clear()
    ai_engine._cached_anthropic_client.cache_clear()
