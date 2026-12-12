"""Mock Shopify endpoints over the same provider the agent uses.

Responses use Shopify's envelope (`{"order": ...}`, `{"orders": [...]}`), so the
dashboard and later integrations see the same shape a real store would return.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request, status
from pydantic import BaseModel

from app.auth.dashboard import DASHBOARD_ACCESS, DASHBOARD_RESPONSES
from app.orders.models import Order
from app.orders.provider import OrdersProvider

router = APIRouter(
    prefix="/mock-shopify",
    tags=["mock-shopify"],
    dependencies=[DASHBOARD_ACCESS],
    responses=DASHBOARD_RESPONSES,
)

# Deliberately loose: enough to reject obvious garbage without an email-validator dependency.
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class OrderEnvelope(BaseModel):
    order: Order


class OrdersEnvelope(BaseModel):
    orders: list[Order]


def get_orders_provider(request: Request) -> OrdersProvider:
    provider: OrdersProvider = request.app.state.orders_provider
    return provider


@router.get(
    "/orders/{number}",
    responses={status.HTTP_404_NOT_FOUND: {"description": "No order with this number"}},
)
async def get_order(
    request: Request,
    number: Annotated[str, Path(pattern=r"^\d{3,10}$", examples=["1042"])],
) -> OrderEnvelope:
    """One order by its number, without the '#'."""
    order = await get_orders_provider(request).get_order(number)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="order not found")
    return OrderEnvelope(order=order)


@router.get("/orders")
async def find_orders(
    request: Request,
    email: Annotated[str, Query(max_length=254, pattern=EMAIL_PATTERN)],
) -> OrdersEnvelope:
    """A customer's orders, newest first. An unknown email returns an empty list."""
    return OrdersEnvelope(orders=await get_orders_provider(request).find_orders_by_email(email))
