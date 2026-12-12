"""`GET /dashboard/config`: the API settings the dashboard shows or adapts to.

Only values that are safe to show an operator: never secrets, URLs or model names.
"""

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.auth.dashboard import DASHBOARD_ACCESS, DASHBOARD_RESPONSES
from app.config import Settings

router = APIRouter(
    prefix="/dashboard",
    tags=["dashboard"],
    dependencies=[DASHBOARD_ACCESS],
    responses=DASHBOARD_RESPONSES,
)


class DashboardConfig(BaseModel):
    auto_approve_threshold: float = Field(
        description="Classification confidence below this always goes to a person."
    )
    llm_mock: bool = Field(description="True: answers are deterministic mock output.")
    test_form_max_per_hour: int = Field(description="Test-form tickets allowed per hour.")
    test_form_max_per_day: int = Field(description="Test-form tickets allowed per 24 hours.")


@router.get("/config")
async def dashboard_config(request: Request) -> DashboardConfig:
    settings: Settings = request.app.state.settings
    return DashboardConfig(
        auto_approve_threshold=settings.auto_approve_threshold,
        llm_mock=settings.llm_mock,
        test_form_max_per_hour=settings.test_form_max_per_hour,
        test_form_max_per_day=settings.test_form_max_per_day,
    )
