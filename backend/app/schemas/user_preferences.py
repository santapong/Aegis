"""Pydantic schemas for the user preferences endpoint.

Field names use snake_case on the wire to match the rest of the API. The
frontend translates these into its camelCase `AppSettings` shape.
"""
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class UserPreferencesResponse(BaseModel):
    currency: str
    default_date_range_days: int
    items_per_page: int
    ai_auto_suggestions: bool
    # None means "follow the env default".
    ai_provider: str | None = None
    # None means "follow the env default" — the settings UI renders that as
    # the provider's configured model with a "default" affordance.
    ai_model: str | None = None
    # None means "follow the provider default base URL".
    ai_base_url: str | None = None

    model_config = {"from_attributes": True}


class UserPreferencesUpdate(BaseModel):
    """Partial update payload — every field optional so PUT can patch one key
    at a time without requiring the client to re-send the whole shape."""

    currency: str | None = Field(default=None, max_length=8)
    default_date_range_days: int | None = Field(default=None, ge=1, le=3650)
    items_per_page: int | None = Field(default=None, ge=1, le=500)
    ai_auto_suggestions: bool | None = None
    # Sent as "" to clear the override and fall back to the env default.
    ai_provider: Literal[
        "",
        "openai",
        "anthropic",
        "gemini",
        "openrouter",
        "groq",
        "typhoon",
        "ollama",
        "custom",
    ] | None = None
    # Sent as "" to clear the override and fall back to the env default;
    # the router normalises "" -> None so the client doesn't have to send
    # an explicit JSON null.
    ai_model: str | None = Field(default=None, max_length=128)
    ai_base_url: str | None = Field(default=None, max_length=512)

    @field_validator("ai_base_url")
    @classmethod
    def _validate_base_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if cleaned == "":
            return ""
        if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
            raise ValueError("ai_base_url must start with http:// or https://")
        return cleaned.rstrip("/")
