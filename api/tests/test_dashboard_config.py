"""GET /dashboard/config without a database: when it reads today's LLM spend."""

import logging

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.dashboard import routes
from app.llm.daily_budget import DailySpend
from app.main import create_app
from tests.dashboard import TEST_DASHBOARD_SECRET, dashboard_client

UNREACHABLE_DATABASE_URL = "postgresql://nobody:nothing@127.0.0.1:1/nowhere"


def config_client(*, llm_mock: bool) -> TestClient:
    settings = Settings(
        database_url=UNREACHABLE_DATABASE_URL,
        llm_mock=llm_mock,
        dashboard_api_token=TEST_DASHBOARD_SECRET,
    )
    app = create_app(settings)
    app.state.pool = None  # lifespan not started: any database access would fail loudly
    return dashboard_client(app)


def test_mock_mode_does_not_read_the_spend(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def must_not_run(pool: object) -> DailySpend | None:
        raise AssertionError("mock mode must not query today's spend")

    monkeypatch.setattr(routes, "read_spend", must_not_run)
    caplog.set_level(logging.WARNING)

    response = config_client(llm_mock=True).get("/dashboard/config")

    assert response.status_code == 200
    budget = response.json()["llm_budget"]
    assert budget["applies"] is False
    assert budget["spent_today_usd"] is None
    assert budget["unpriced_calls_today"] is None
    assert budget["reached"] is False
    assert "LLM spend" not in caplog.text


def test_real_mode_reads_the_spend(monkeypatch: pytest.MonkeyPatch) -> None:
    reads: list[object] = []

    async def fake_read_spend(pool: object) -> DailySpend | None:
        reads.append(pool)
        return DailySpend(known_usd=0.25, unpriced_calls=2)

    monkeypatch.setattr(routes, "read_spend", fake_read_spend)

    response = config_client(llm_mock=False).get("/dashboard/config")

    assert response.status_code == 200
    assert reads == [None]
    budget = response.json()["llm_budget"]
    assert budget["applies"] is True
    assert budget["spent_today_usd"] == pytest.approx(0.27)
    assert budget["unpriced_calls_today"] == 2
    assert budget["reached"] is False


def test_real_mode_reports_an_unreadable_spend_as_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unreadable(pool: object) -> DailySpend | None:
        return None

    monkeypatch.setattr(routes, "read_spend", unreadable)

    budget = config_client(llm_mock=False).get("/dashboard/config").json()["llm_budget"]

    assert budget["spent_today_usd"] is None
    assert budget["unpriced_calls_today"] is None
    assert budget["reached"] is None
