"""Bind each model destination to operator configuration, never to request credentials."""

from urllib.parse import urlsplit

from ..config import get_settings

CUSTOMIZABLE = {"ollama", "custom"}
UNAPPROVED = "Use the configured provider URL or an approved keyless endpoint."


def _url(value: str) -> str:
    result = value.strip().rstrip("/")
    try:
        parts = urlsplit(result)
        valid = (
            parts.scheme in ("http", "https")
            and bool(parts.hostname)
            and parts.username is None
            and not parts.query
            and not parts.fragment
            and not any(c.isspace() or c in "\\?#" or ord(c) < 32 for c in result)
            and parts.port != 0
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(UNAPPROVED)
    return result


def default_endpoint(provider: str, settings=None) -> str | None:
    s = settings or get_settings()
    raw = {
        "openai": s.openai_base_url,
        "gemini": s.gemini_base_url,
        "openrouter": s.openrouter_base_url,
        "groq": s.groq_base_url,
        "typhoon": s.typhoon_base_url,
        "ollama": s.ollama_base_url,
        "custom": s.custom_ai_base_url,
    }.get(provider)
    return _url(raw) if raw and raw.strip() else None


def select_endpoint(provider: str, requested: str | None) -> tuple[str | None, bool]:
    """Return the selected URL and whether a key is permitted for that URL."""
    settings = get_settings()
    default = default_endpoint(provider, settings)
    if not requested or not requested.strip():
        return default, True
    candidate = _url(requested)
    if candidate == default:
        return default, True
    if provider in CUSTOMIZABLE:
        for approved in settings.ai_keyless_endpoints.get(provider, []):
            if candidate == _url(approved):
                return candidate, False
    raise ValueError(UNAPPROVED)


def validate_preference_change(updates: dict, previous: str | None) -> None:
    """Validate partial updates before changing any row, including MCP writes."""
    provider = updates.get("ai_provider", previous) or get_settings().ai_provider
    if "ai_provider" in updates and updates["ai_provider"] != previous:
        updates.setdefault("ai_base_url", None)
        updates.setdefault("ai_model", None)
    if updates.get("ai_base_url"):
        endpoint, _ = select_endpoint(provider, updates["ai_base_url"])
        updates["ai_base_url"] = endpoint
