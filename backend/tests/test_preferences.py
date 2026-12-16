"""Tests for /api/preferences — the server-backed replacement for the
zustand-only settings store."""
from .conftest import _register


DEFAULTS = {
    "currency": "USD",
    "default_date_range_days": 30,
    "items_per_page": 25,
    "ai_auto_suggestions": True,
    "ai_provider": None,
    # None = "follow the env default model"; see the AI model picker in
    # docs/design/006-ai-provider-configuration.md.
    "ai_model": None,
    "ai_base_url": None,
}


def test_get_preferences_auto_creates_with_defaults(client):
    headers, _ = _register(client, email="prefs1@example.com", username="prefs1")

    r = client.get("/api/preferences", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == DEFAULTS

    # A second GET must return the same row, not a fresh one — proves
    # _get_or_create is idempotent.
    r = client.get("/api/preferences", headers=headers)
    assert r.status_code == 200
    assert r.json() == DEFAULTS


def test_put_preferences_round_trip(client):
    headers, _ = _register(client, email="prefs2@example.com", username="prefs2")

    new_values = {
        "currency": "EUR",
        "default_date_range_days": 90,
        "items_per_page": 50,
        "ai_auto_suggestions": False,
        "ai_provider": "groq",
        "ai_model": "llama-3.3-70b-versatile",
        "ai_base_url": None,
    }
    r = client.put("/api/preferences", json=new_values, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == new_values

    # GET must reflect what PUT wrote.
    r = client.get("/api/preferences", headers=headers)
    assert r.status_code == 200
    assert r.json() == new_values


def test_partial_update_does_not_clobber_other_fields(client):
    headers, _ = _register(client, email="prefs3@example.com", username="prefs3")

    # Seed everything to non-defaults.
    client.put(
        "/api/preferences",
        json={
            "currency": "GBP",
            "default_date_range_days": 60,
            "items_per_page": 100,
            "ai_auto_suggestions": False,
        },
        headers=headers,
    )

    # PUT only currency — other fields must survive untouched.
    r = client.put(
        "/api/preferences", json={"currency": "JPY"}, headers=headers
    )
    assert r.status_code == 200
    body = r.json()
    assert body["currency"] == "JPY"
    assert body["default_date_range_days"] == 60
    assert body["items_per_page"] == 100
    assert body["ai_auto_suggestions"] is False


def test_preferences_isolated_per_user(client):
    h1, _ = _register(client, email="pref-a@example.com", username="prefa")
    h2, _ = _register(client, email="pref-b@example.com", username="prefb")

    client.put(
        "/api/preferences",
        json={"currency": "EUR", "items_per_page": 10},
        headers=h1,
    )

    # User 2 must still see defaults — their row was auto-created independently.
    r = client.get("/api/preferences", headers=h2)
    assert r.status_code == 200
    assert r.json() == DEFAULTS

    # And user 1's row is untouched by user 2's GET.
    r = client.get("/api/preferences", headers=h1)
    assert r.json()["currency"] == "EUR"
    assert r.json()["items_per_page"] == 10


def test_put_first_without_prior_get_still_creates(client):
    """PUT must be safe to call before GET — it should create the row."""
    headers, _ = _register(client, email="prefs4@example.com", username="prefs4")

    r = client.put(
        "/api/preferences", json={"currency": "THB"}, headers=headers
    )
    assert r.status_code == 200
    body = r.json()
    assert body["currency"] == "THB"
    # Other fields fall back to defaults from the freshly-created row.
    assert body["default_date_range_days"] == DEFAULTS["default_date_range_days"]
    assert body["items_per_page"] == DEFAULTS["items_per_page"]
    assert body["ai_auto_suggestions"] == DEFAULTS["ai_auto_suggestions"]


def test_preferences_requires_auth(client):
    r = client.get("/api/preferences")
    assert r.status_code in (401, 403)
    r = client.put("/api/preferences", json={"currency": "USD"})
    assert r.status_code in (401, 403)


def test_put_rejects_invalid_values(client):
    headers, _ = _register(client, email="prefs5@example.com", username="prefs5")

    # items_per_page must be positive
    r = client.put(
        "/api/preferences", json={"items_per_page": 0}, headers=headers
    )
    assert r.status_code == 422

    # unknown ai_provider must be rejected
    r = client.put(
        "/api/preferences", json={"ai_provider": "unknown-provider"}, headers=headers
    )
    assert r.status_code == 422


def test_switching_ai_provider_clears_stale_model_and_empty_string_normalizes(client):
    headers, _ = _register(client, email="prefs6@example.com", username="prefs6")

    # Set provider + model together -> both preserved.
    r = client.put(
        "/api/preferences",
        json={"ai_provider": "openai", "ai_model": "gpt-4.1-mini"},
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["ai_provider"] == "openai"
    assert r.json()["ai_model"] == "gpt-4.1-mini"

    # Re-sending the same provider without ai_model keeps existing model.
    r = client.put(
        "/api/preferences",
        json={"ai_provider": "openai"},
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["ai_model"] == "gpt-4.1-mini"

    # Switching provider without supplying ai_model clears stale model.
    r = client.put(
        "/api/preferences",
        json={"ai_provider": "anthropic"},
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["ai_provider"] == "anthropic"
    assert r.json()["ai_model"] is None

    # Supplying both in one PUT updates both instead of clearing.
    r = client.put(
        "/api/preferences",
        json={"ai_provider": "groq", "ai_model": "llama-3.3-70b-versatile"},
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["ai_provider"] == "groq"
    assert r.json()["ai_model"] == "llama-3.3-70b-versatile"

    # Sending "" for ai_provider normalizes to None and clears previous model.
    r = client.put(
        "/api/preferences",
        json={"ai_provider": ""},
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["ai_provider"] is None
    assert r.json()["ai_model"] is None


def test_preferences_ai_base_url_and_new_providers(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "custom_ai_base_url", "https://gateway.example.com/v1")
    headers, _ = _register(client, email="prefs7@example.com", username="prefs7")

    for provider in ("gemini", "openrouter", "ollama", "custom"):
        r = client.put(
            "/api/preferences",
            json={"ai_provider": provider},
            headers=headers,
        )
        assert r.status_code == 200, r.text
        assert r.json()["ai_provider"] == provider

    # Valid http:// and https:// URLs normalize trailing slash and persist
    r_http = client.put(
        "/api/preferences",
        json={"ai_provider": "ollama", "ai_base_url": "http://localhost:11434/v1/"},
        headers=headers,
    )
    assert r_http.status_code == 200, r_http.text
    assert r_http.json()["ai_base_url"] == "http://localhost:11434/v1"

    r_https = client.put(
        "/api/preferences",
        json={"ai_provider": "custom", "ai_base_url": "https://gateway.example.com/v1"},
        headers=headers,
    )
    assert r_https.status_code == 200, r_https.text
    assert r_https.json()["ai_base_url"] == "https://gateway.example.com/v1"

    # Empty string clears ai_base_url back to None
    r_clear = client.put(
        "/api/preferences",
        json={"ai_base_url": ""},
        headers=headers,
    )
    assert r_clear.status_code == 200
    assert r_clear.json()["ai_base_url"] is None

    # Invalid URL schemes are rejected with 422
    for bad_url in ("ftp://files.example.com/v1", "not-a-url", "javascript:alert(1)"):
        r_bad = client.put(
            "/api/preferences",
            json={"ai_base_url": bad_url},
            headers=headers,
        )
        assert r_bad.status_code == 422
