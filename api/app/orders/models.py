"""Shopify-style order models.

Field names follow the Shopify Admin REST API (`name` is the customer-facing "#1042",
`order_number` the integer 1042, money amounts are decimal strings in `currency`), so a
real Shopify provider can return these models with little or no mapping.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

FinancialStatus = Literal[
    "pending", "authorized", "paid", "partially_paid", "partially_refunded", "refunded", "voided"
]
# Shopify reports `null` for an order with nothing shipped yet.
FulfillmentStatus = Literal["fulfilled", "partial", "restocked"]
ShipmentStatus = Literal[
    "label_printed",
    "label_purchased",
    "confirmed",
    "in_transit",
    "out_for_delivery",
    "attempted_delivery",
    "ready_for_pickup",
    "delivered",
    "failure",
]
CancelReason = Literal["customer", "inventory", "fraud", "declined", "other"]


class ShopifyModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Customer(ShopifyModel):
    id: int
    email: str
    first_name: str
    last_name: str


class LineItem(ShopifyModel):
    id: int
    title: str
    variant_title: str | None
    sku: str
    quantity: int
    price: Decimal
    fulfillment_status: Literal["fulfilled"] | None


class DiscountCode(ShopifyModel):
    code: str
    amount: Decimal
    type: Literal["percentage", "fixed_amount", "shipping"]


class ShippingLine(ShopifyModel):
    title: str
    price: Decimal


class ShippingAddress(ShopifyModel):
    first_name: str
    last_name: str
    address1: str
    city: str
    zip: str
    country: str
    country_code: str


class Fulfillment(ShopifyModel):
    id: int
    status: Literal["pending", "open", "success", "cancelled", "error", "failure"]
    created_at: datetime
    tracking_company: str | None
    tracking_number: str | None
    tracking_url: str | None
    shipment_status: ShipmentStatus | None
    estimated_delivery_at: date | None
    delivered_at: datetime | None
    last_tracking_event_at: datetime | None
    line_item_ids: list[int]


class Refund(ShopifyModel):
    id: int
    created_at: datetime
    note: str
    amount: Decimal


class Order(ShopifyModel):
    id: int
    order_number: int
    name: str
    email: str
    created_at: datetime
    updated_at: datetime
    currency: str
    financial_status: FinancialStatus
    fulfillment_status: FulfillmentStatus | None
    cancelled_at: datetime | None
    cancel_reason: CancelReason | None
    customer: Customer
    line_items: list[LineItem]
    subtotal_price: Decimal
    total_discounts: Decimal
    total_shipping_price: Decimal
    total_tax: Decimal
    total_price: Decimal
    discount_codes: list[DiscountCode]
    shipping_lines: list[ShippingLine]
    shipping_address: ShippingAddress
    fulfillments: list[Fulfillment]
    refunds: list[Refund]
    note: str | None
    tags: list[str]
