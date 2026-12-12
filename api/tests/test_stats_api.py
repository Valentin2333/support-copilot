"""/stats validation and the window arithmetic; no database needed."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.stats.queries import ratio, stats_window
from tests.dashboard import TEST_DASHBOARD_SECRET, dashboard_client

UNREACHABLE_DATABASE_URL = "postgresql://nobody:nothing@127.0.0.1:1/nowhere"


@pytest.fixture
def client() -> TestClient:
    settings = Settings(
        database_url=UNREACHABLE_DATABASE_URL,
        llm_mock=True,
        dashboard_api_token=TEST_DASHBOARD_SECRET,
    )
    app = create_app(settings)
    app.state.pool = None  # lifespan not started: any database access would fail loudly
    return dashboard_client(app)


@pytest.mark.parametrize("days", ["0", "91", "-1", "seven", "1.5"])
def test_days_must_be_between_1_and_90(client: TestClient, days: str) -> None:
    assert client.get("/stats", params={"days": days}).status_code == 422


def test_the_window_is_whole_utc_days_including_today() -> None:
    now = datetime(2026, 12, 11, 15, 30, tzinfo=UTC)

    window = stats_window(7, now)

    assert window.since == datetime(2026, 12, 5, tzinfo=UTC)
    assert window.until == now
    assert stats_window(1, now).since == datetime(2026, 12, 11, tzinfo=UTC)
    with pytest.raises(ValueError, match="between 1 and 90"):
        stats_window(91, now)


def test_rates_without_a_denominator_are_null_not_zero() -> None:
    assert ratio(0, 0) is None
    assert ratio(1, 4) == 0.25
