"""Runtime settings for luaguard-ai advisor providers."""

from __future__ import annotations

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

AdvisorProviderName = Literal["rule-based", "gemini", "openai-compat"]


class Settings(BaseSettings):
    """Configuration loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    advisor_provider: AdvisorProviderName = Field(default="rule-based")

    gemini_api_key: str | None = Field(default=None)
    gemini_model: str = Field(default="gemini-helium")

    openai_api_key: str | None = Field(default=None)
    openai_base_url: str = Field(default="http://localhost:11434/v1")
    openai_model: str = Field(default="llama3.2")
