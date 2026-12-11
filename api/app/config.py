"""Application settings, read from environment variables (see `.env.example`)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# The repository's `.env` file, used when running on the host. Real environment
# variables (for example those set by docker-compose or CI) always take precedence.
REPO_ROOT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql://copilot:copilot@127.0.0.1:5433/copilot"
    llm_mock: bool = True
    openrouter_api_key: SecretStr | None = None
    # LiteLLM model name, used only when llm_mock is false. Mock mode always uses
    # app.llm.embeddings.MOCK_EMBEDDING_MODEL.
    embedding_model: str = "openrouter/openai/text-embedding-3-small"
    # LiteLLM model name for the agent's chat calls (classify, draft), used only when
    # llm_mock is false. Must support structured output (JSON schema) on OpenRouter.
    llm_model: str = "openrouter/anthropic/claude-haiku-5.5"
    # Tickets whose classification confidence is below this always go to a person,
    # whatever else the policy gate decides. Between 0 and 1.
    auto_approve_threshold: float = Field(default=0.85, ge=0.0, le=1.0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
