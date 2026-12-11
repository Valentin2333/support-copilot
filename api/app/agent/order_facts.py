"""Turn an order into the few facts a reply needs.

The draft prompt gets these facts, not the whole order: no address, no prices, no
payment details, and no order note (Shopify notes can be written by the customer at
checkout, so they are untrusted text). Less personal data in the prompt, fewer amounts
for a model to repeat, and no second channel for injected instructions.
"""

from datetime import date
from typing import Any

from app.orders.models import Fulfillment, Order


def order_facts(order: Order) -> dict[str, Any]:
    return {
        "order": order.name,
        "placed_on": order.created_at.date().isoformat(),
        "payment_status": order.financial_status,
        "fulfillment_status": order.fulfillment_status or "unfulfilled",
        "cancelled_on": order.cancelled_at.date().isoformat() if order.cancelled_at else None,
        "items": [
            {
                "title": item.title,
                "variant": item.variant_title,
                "quantity": item.quantity,
                "shipped": item.fulfillment_status == "fulfilled",
            }
            for item in order.line_items
        ],
        "shipments": [shipment_facts(fulfillment) for fulfillment in order.fulfillments],
    }


def shipment_facts(fulfillment: Fulfillment) -> dict[str, Any]:
    return {
        "carrier": fulfillment.tracking_company,
        "tracking_number": fulfillment.tracking_number,
        "tracking_url": fulfillment.tracking_url,
        "status": fulfillment.shipment_status,
        "estimated_delivery": iso_or_none(fulfillment.estimated_delivery_at),
        "delivered_on": iso_or_none(fulfillment.delivered_at.date())
        if fulfillment.delivered_at
        else None,
    }


def iso_or_none(value: date | None) -> str | None:
    return value.isoformat() if value else None


def order_status_sentence(order: Order, today: date) -> str:
    """One or two plain sentences about where the order is, without any amounts."""
    if order.cancelled_at:
        return f"Your order {order.name} was cancelled on {order.cancelled_at:%d %B %Y}."
    if not order.fulfillments:
        if "pre-order" in order.tags:
            return (
                f"Your order {order.name} is a pre-order. It ships as soon as the item is "
                "back in stock, and you will get a tracking link by email then."
            )
        return (
            f"Your order {order.name} is being prepared at our warehouse in Ghent and has "
            "not shipped yet. You will get a tracking link by email as soon as it leaves."
        )
    latest = max(order.fulfillments, key=lambda fulfillment: fulfillment.created_at)
    sentence = f"Your order {order.name} {shipment_phrase(latest, today)}"
    if order.fulfillment_status == "partial":
        sentence += " The remaining items will ship separately."
    if latest.tracking_url and latest.shipment_status != "delivered":
        sentence += (
            f" You can follow it here: {latest.tracking_url} "
            f"(tracking number {latest.tracking_number})."
        )
    return sentence


def shipment_phrase(fulfillment: Fulfillment, today: date) -> str:
    carrier = fulfillment.tracking_company or "the courier"
    eta = fulfillment.estimated_delivery_at
    match fulfillment.shipment_status:
        case "delivered" if fulfillment.delivered_at:
            return f"was delivered by {carrier} on {fulfillment.delivered_at:%d %B %Y}."
        case "out_for_delivery":
            return f"is out for delivery with {carrier} today."
        case "attempted_delivery":
            return (
                f"could not be delivered by {carrier} on their last attempt. They will try "
                "again or leave a card with pickup instructions."
            )
        case "ready_for_pickup":
            return f"is waiting for you at your {carrier} pickup point."
        case "failure":
            return (
                f"has a delivery problem reported by {carrier}. Our team is looking into it "
                "with the courier and will update you."
            )
        case "label_printed" | "label_purchased" | "confirmed":
            return f"is packed and will be handed to {carrier} shortly."
        case _ if eta and eta < today:
            return (
                f"is on its way with {carrier}. It was expected by {eta:%d %B %Y}, so it is "
                "running late; most courier delays resolve within a few days."
            )
        case _ if eta:
            return f"is on its way with {carrier} and is expected by {eta:%d %B %Y}."
        case _:
            return f"is on its way with {carrier}."
