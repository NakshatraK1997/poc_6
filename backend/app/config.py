"""Application settings, read from the environment (and a local .env file in development).

Nothing here has a default for a secret, a credential, an environment-specific URL or a currency:
a missing value stops the application at startup with a clear message.
"""
from __future__ import annotations

from functools import lru_cache
from decimal import Decimal
from typing import Annotated

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REQUIRED_SCHEMA = "poc6"
MIN_API_KEY_LENGTH = 16


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = Field(description="Postgres connection string (backend only)")
    db_schema: str = Field(default=REQUIRED_SCHEMA)
    api_key: str = Field(description="Shared secret expected in the X-API-Key header")
    default_currency: str = Field(description="ISO 4217 code used when a case is created without one")
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # --- LLM providers (Stage 3). Everything is optional at startup: without a provider the agent endpoints answer
    # 503 llm_not_configured. No key, model name or URL has a default (agent-design.md section 9).
    llm_primary_type: str | None = None          # openai_compatible | anthropic
    llm_primary_base_url: str | None = None
    llm_primary_api_key: SecretStr | None = None
    llm_primary_model: str | None = None
    llm_primary_json_mode: bool = True           # openai_compatible only: send response_format json_object
    llm_primary_reasoning_effort: str | None = None  # openai_compatible only, optional (low|medium|high): limits hidden reasoning tokens of reasoning models
    llm_primary_workspace_id: str | None = None  # anthropic only, optional: sent as anthropic-workspace-id for keys not scoped to a workspace
    llm_fallback_type: str | None = None
    llm_fallback_base_url: str | None = None
    llm_fallback_api_key: SecretStr | None = None
    llm_fallback_model: str | None = None
    llm_fallback_json_mode: bool = True
    llm_fallback_workspace_id: str | None = None
    llm_fallback_reasoning_effort: str | None = None
    llm_timeout_seconds: float = Field(default=60, gt=0, le=600)
    llm_max_output_tokens: int = Field(default=4096, ge=256, le=64000)
    llm_temperature: float = Field(default=0.0, ge=0, le=0.2)  # structured outputs need low temperature (agent-design.md 9)
    llm_rate_limit_max_wait_seconds: float = Field(default=30, ge=0, le=120)
    agent_run_timeout_seconds: float = Field(default=300, gt=0, le=3600)
    agent_input_max_chars: int = Field(default=24000, ge=2000, le=500000)
    agent_parallel: bool = True                  # Cost and Benefit Modeller in parallel; false = sequential (rate-limit fallback)
    benefit_realisation_cap: Decimal | None = Field(default=None, ge=0, le=1)  # [NEED: finance owner, OQ-5/6]; unset = not enforced

    # AI proposals are never accepted automatically. This switch exists only for demos and tests; it is off unless explicitly enabled.
    allow_demo_auto_accept: bool = False

    # --- POC 4 integration (Stage 4). Optional: without a base URL the import endpoints answer 503 source_unavailable.
    # POC 4 is only ever read (GET); its URL is never hard-coded.
    poc4_base_url: str | None = None
    poc4_timeout_seconds: float = Field(default=15, gt=0, le=120)
    poc4_max_retries: int = Field(default=2, ge=0, le=5)           # extra attempts after the first, for connection errors/timeouts/5xx
    poc4_retry_backoff_seconds: float = Field(default=0.5, ge=0, le=10)

    @field_validator("poc4_base_url")
    @classmethod
    def _poc4_url(cls, value: str | None) -> str | None:
        value = (value or "").strip().rstrip("/")
        if not value:
            return None
        if not value.startswith(("http://", "https://")):
            raise ValueError("POC4_BASE_URL must start with http:// or https://")
        return value

    @field_validator("database_url")
    @classmethod
    def _database_url(cls, value: str) -> str:
        value = value.strip()
        if value.startswith("postgres://"):
            value = "postgresql://" + value[len("postgres://"):]
        if value.startswith("postgresql://"):
            value = "postgresql+psycopg://" + value[len("postgresql://"):]
        if not value.startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL must be a PostgreSQL URL (postgresql://...)")
        return value

    @field_validator("db_schema")
    @classmethod
    def _schema_is_poc6(cls, value: str) -> str:
        if value != REQUIRED_SCHEMA:
            raise ValueError(f"DB_SCHEMA must be '{REQUIRED_SCHEMA}': this application may only use that schema")
        return value

    @field_validator("api_key")
    @classmethod
    def _api_key(cls, value: str) -> str:
        if len(value) < MIN_API_KEY_LENGTH:
            raise ValueError(f"API_KEY must be at least {MIN_API_KEY_LENGTH} characters")
        return value

    @field_validator("default_currency")
    @classmethod
    def _currency(cls, value: str) -> str:
        value = value.strip().upper()
        if len(value) != 3 or not value.isalpha() or not value.isascii():
            raise ValueError("DEFAULT_CURRENCY must be a 3-letter ISO 4217 code")
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _cors(cls, value):
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment
