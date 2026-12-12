"""The seed orders provider and the mock Shopify endpoints. No database needed."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.orders.provider import SeedOrdersProvider, normalize_order_number
from tests.dashboard import TEST_DASHBOARD_SECRET, dashboard_client

UNREACHABLE_DATABASE_URL = "postgresql://nobody:nothing@127.0.0.1:1/nowhere"


@pytest.fixture(scope="module")
def provider() -> SeedOrdersProvider:
    return SeedOrdersProvider()


@pytest.fixture
def client() -> TestClient:
    # No `with`: the lifespan (database pool, agent) is not needed for these endpoints.
    settings = Settings(
        database_url=UNREACHABLE_DATABASE_URL,
        llm_mock=True,
        dashboard_api_token=TEST_DASHBOARD_SECRET,
    )
    return dashboard_client(create_app(settings))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("1042", "1042"), ("#1042", "1042"), (" # 1042 ", "1042"), ("abc", None), ("#12", None)],
)
def test_normalize_order_number(raw: str, expected: str | None) -> None:
    assert normalize_order_number(raw) == expected


@pytest.mark.asyncio
async def test_get_order_accepts_with_and_without_hash(provider: SeedOrdersProvider) -> None:
    with_hash = await provider.get_order("#1042")
    without_hash = await provider.get_order("1042")

    assert with_hash is not None
    assert with_hash == without_hash
    assert with_hash.name == "#1042"
    assert with_hash.customer.first_name == "Emma"


@pytest.mark.asyncio
@pytest.mark.parametrize("number", ["9999", "not-a-number", ""])
async def test_unknown_or_invalid_order_number_returns_none(
    provider: SeedOrdersProvider, number: str
) -> None:
    assert await provider.get_order(number) is None


@pytest.mark.asyncio
async def test_find_by_email_ignores_case_and_returns_newest_first(
    provider: SeedOrdersProvider,
) -> None:
    orders = await provider.find_orders_by_email("  Emma.Janssens@EXAMPLE.com ")

    assert [order.name for order in orders] == ["#1042", "#1031"]
    assert await provider.find_orders_by_email("nobody@example.com") == []


@pytest.mark.asyncio
async def test_seed_orders_are_consistent(provider: SeedOrdersProvider) -> None:
    orders = await provider.find_orders_by_email("emma.janssens@example.com")
    everything = [await provider.get_order(str(number)) for number in range(1031, 1061)]

    assert len(orders) == 2
    assert all(order is not None for order in everything)
    for order in filter(None, everything):
        items = sum(item.price * item.quantity for item in order.line_items)
        assert order.subtotal_price == items, order.name
        assert order.total_price == (
            order.subtotal_price - order.total_discounts + order.total_shipping_price
        ), order.name
        assert order.email.endswith(("@example.com", "@example.net")), order.name
        assert order.currency == "EUR"


@pytest.mark.asyncio
async def test_seed_covers_the_cases_the_agent_must_handle(provider: SeedOrdersProvider) -> None:
    orders = [await provider.get_order(str(number)) for number in range(1031, 1061)]
    present = [order for order in orders if order is not None]
    shipment_statuses = {f.shipment_status for order in present for f in order.fulfillments}

    assert any(order.cancelled_at for order in present)
    assert {"refunded", "partially_refunded", "pending"} <= {o.financial_status for o in present}
    assert any(order.fulfillment_status == "partial" for order in present)
    assert any(order.fulfillment_status is None for order in present)
    assert {"delivered", "in_transit", "failure", "out_for_delivery"} <= shipment_statuses
    assert any("delayed" in order.tags for order in present)


def test_get_order_endpoint_uses_shopify_envelope(client: TestClient) -> None:
    response = client.get("/mock-shopify/orders/1042")

    assert response.status_code == 200
    order = response.json()["order"]
    assert order["name"] == "#1042"
    assert order["order_number"] == 1042
    assert order["total_price"] == "197.00"  # money as decimal strings, like Shopify
    assert Decimal(order["line_items"][0]["price"]) > 0
    assert order["fulfillments"][0]["tracking_company"] == "bpost"


def test_get_order_endpoint_404_and_validation(client: TestClient) -> None:
    assert client.get("/mock-shopify/orders/9999").status_code == 404
    assert client.get("/mock-shopify/orders/abc").status_code == 422


def test_find_orders_endpoint(client: TestClient) -> None:
    response = client.get("/mock-shopify/orders", params={"email": "EMMA.JANSSENS@example.com"})

    assert response.status_code == 200
    assert [order["name"] for order in response.json()["orders"]] == ["#1042", "#1031"]
    assert client.get("/mock-shopify/orders", params={"email": "x@y.zz"}).json() == {"orders": []}


@pytest.mark.parametrize("params", [{}, {"email": "not-an-email"}])
def test_find_orders_endpoint_validates_email(client: TestClient, params: dict[str, str]) -> None:
    assert client.get("/mock-shopify/orders", params=params).status_code == 422
