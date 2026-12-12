"""Where orders come from: the `OrdersProvider` interface and the seed-file implementation.

The agent and the API depend only on `OrdersProvider`. `SeedOrdersProvider` reads
`api/seed/orders.json`; a `ShopifyOrdersProvider` calling the Shopify Admin API can
replace it without touching the agent.
"""

import json
import re
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from app.orders.models import Order

SEED_ORDERS_PATH = Path(__file__).resolve().parents[2] / "seed" / "orders.json"

_ORDER_NUMBER_RE = re.compile(r"^#?\s*(\d{3,10})$")


def normalize_order_number(raw: str) -> str | None:
    """'#1042', '1042' and ' # 1042 ' all become '1042'. Anything else is None."""
    match = _ORDER_NUMBER_RE.match(raw.strip())
    return match.group(1) if match else None


class OrdersProvider(Protocol):
    async def get_order(self, order_number: str) -> Order | None:
        """The order with this number ('1042' or '#1042'), or None if there is none."""
        ...

    async def find_orders_by_email(self, email: str) -> list[Order]:
        """The customer's orders, newest first. Email matching ignores case."""
        ...


class _SeedFile(BaseModel):
    store: str
    generated_for: str
    orders: list[Order]


class SeedOrdersProvider:
    """Orders from a JSON file, loaded once. Read-only."""

    def __init__(self, path: Path = SEED_ORDERS_PATH) -> None:
        seed = _SeedFile.model_validate(json.loads(path.read_text(encoding="utf-8")))
        self._by_number = {str(order.order_number): order for order in seed.orders}
        self._orders = sorted(seed.orders, key=lambda order: order.created_at, reverse=True)

    def all_orders(self) -> list[Order]:
        """Every seed order, newest first (for the demo seed, not part of the interface)."""
        return list(self._orders)

    async def get_order(self, order_number: str) -> Order | None:
        number = normalize_order_number(order_number)
        return self._by_number.get(number) if number else None

    async def find_orders_by_email(self, email: str) -> list[Order]:
        wanted = email.strip().casefold()
        return [order for order in self._orders if order.email.casefold() == wanted]
