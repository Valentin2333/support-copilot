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

    # Resilience of real chat calls (app/llm/chat.py). One call, retries and fallback
    # included, never takes longer than LLM_CALL_DEADLINE_S. Each attempt gets
    # LLM_TIMEOUT_S; transient errors are retried LLM_MAX_RETRIES times with exponential
    # backoff and full jitter (a random wait up to base * 2^n seconds, capped at the max).
    llm_call_deadline_s: float = Field(default=90.0, gt=0, le=900)
    llm_timeout_s: float = Field(default=45.0, gt=0, le=600)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    llm_backoff_base_s: float = Field(default=0.5, gt=0, le=60)
    llm_backoff_max_s: float = Field(default=8.0, gt=0, le=300)
    # Tried once after the main model's retries are exhausted. Unset: no fallback.
    llm_fallback_model: str | None = None

    # Optional Langfuse tracing of real LiteLLM calls (needs all three and the `langfuse`
    # package). Off by default, never in mock mode or tests.
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str | None = None

    # Signed endpoints (app/intake/signing.py). WEBHOOK_SECRET signs POST /webhooks/email
    # (n8n); OUTBOX_SECRET signs the outbox (claim and result). Without a secret of at least 32
    # characters its endpoints answer 503: unsigned requests are never accepted. Requests
    # whose timestamp is more than WEBHOOK_TOLERANCE_S away from now, or whose body is
    # larger than WEBHOOK_MAX_BODY_BYTES, are refused (both settings apply to all of them).
    webhook_secret: SecretStr | None = None
    outbox_secret: SecretStr | None = None
    # Signs POST /webhooks/test-form, held by the dashboard's server only. Same rules, and
    # it must differ from WEBHOOK_SECRET, OUTBOX_SECRET and DASHBOARD_API_TOKEN.
    test_form_secret: SecretStr | None = None
    webhook_tolerance_s: int = Field(default=300, ge=1, le=3600)
    webhook_max_body_bytes: int = Field(default=256 * 1024, ge=1024, le=10 * 1024 * 1024)
    # How many tickets from the webhook the API processes with the agent at the same time.
    intake_max_concurrency: int = Field(default=2, ge=1, le=32)

    # Dashboard access (app/auth/dashboard.py, docs/adr/0007-dashboard-access.md). The
    # dashboard's server sends `Authorization: Bearer <DASHBOARD_API_TOKEN>` to every
    # dashboard endpoint. Unset, shorter than 32 characters, or equal to WEBHOOK_SECRET or
    # OUTBOX_SECRET: those endpoints answer 503.
    dashboard_api_token: SecretStr | None = None
    # Spend caps for the dashboard's test form (POST /webhooks/test-form): agent runs of
    # test-form tickets (new tickets and reprocessing) in the last hour and the last 24
    # hours. At a cap the API answers 429 with Retry-After and starts nothing. 0 turns the
    # test form off (503). Emails from n8n are never capped by these.
    test_form_max_per_hour: int = Field(default=20, ge=0, le=10_000)
    test_form_max_per_day: int = Field(default=200, ge=0, le=100_000)

    # Weekly reports (app/analytics). When enabled, the API regenerates reports shortly
    # after it starts and then every day at REPORT_HOUR_UTC: the current week, and each
    # past week until REPORT_GRACE_DAYS after its end (late emails and decisions still
    # count); the run after that closes the week for good. With several API instances, a
    # Postgres advisory lock makes one of them run the job and the others skip that run.
    reports_enabled: bool = True
    report_hour_utc: int = Field(default=2, ge=0, le=23)
    report_grace_days: int = Field(default=7, ge=0, le=60)

    # Daily LLM budget (app/llm/daily_budget.py, docs/adr/0009-public-demo-safeguards.md):
    # in US dollars per UTC day, across every caller that logs its LLM calls (the API, the
    # demo seed and reset, process_pending). Before each real (non-mock) call, today's
    # logged cost is summed; at or over the budget the call is refused and the ticket fails
    # with "daily LLM budget reached" (reprocess it the next day). 0 allows no real call at
    # all. There is deliberately no "unlimited": raise the number instead.
    llm_daily_budget_usd: float = Field(default=1.0, ge=0, le=1000)

    # Public demo (docs/adr/0009-public-demo-safeguards.md, docs/runbooks/demo.md). When
    # true: the API never emails a reply (the outbox hands out nothing and approved replies
    # are recorded as not sent), and every day at DEMO_RESET_HOUR_UTC it deletes all
    # tickets and their derived data and re-runs the demo seed. The seed runs in mock mode
    # only, unless DEMO_RESET_ALLOW_REAL_LLM is true (then it spends from the budget above).
    demo_mode: bool = False
    demo_reset_hour_utc: int = Field(default=3, ge=0, le=23)
    demo_reset_allow_real_llm: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
