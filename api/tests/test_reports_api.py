"""The weekly report endpoints without a database: validation and the 503 path."""

import pytest

from app.analytics import routes
from app.config import Settings
from app.main import create_app
from tests.dashboard import TEST_DASHBOARD_SECRET, dashboard_client

# A port nothing listens on, so connections are refused immediately.
UNREACHABLE_DATABASE_URL = "postgresql://nobody:nothing@127.0.0.1:1/nowhere"


def test_without_a_database_the_report_endpoints_answer_503_and_validate_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(routes, "POOL_TIMEOUT_SECONDS", 0.2)
    settings = Settings(
        database_url=UNREACHABLE_DATABASE_URL,
        reports_enabled=False,
        dashboard_api_token=TEST_DASHBOARD_SECRET,
    )

    with dashboard_client(create_app(settings)) as client:
        listed = client.get("/reports/weekly")
        detail = client.get("/reports/weekly/2026-11-30")
        too_few = client.get("/reports/weekly?limit=0")
        too_many = client.get("/reports/weekly?limit=105")
        not_a_date = client.get("/reports/weekly/last-week")
        not_monday = client.get("/reports/weekly/2026-12-01")

    assert listed.status_code == 503
    assert listed.json() == {"detail": "reports are unavailable: database error"}
    assert detail.status_code == 503
    # Bad input is refused before the database is asked anything.
    assert [r.status_code for r in (too_few, too_many, not_a_date, not_monday)] == [422] * 4
