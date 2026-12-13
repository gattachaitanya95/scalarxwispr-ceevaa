"""Sales order service: every create / update / cancel is a proposal first, applied only on confirmation.

The functions here validate and build payloads (propose) or apply a confirmed payload (apply_*). Applying
is idempotent through the pending action that carries the payload: it is committed exactly once.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..business_data.base import BusinessDataError, BusinessRepository
from ..business_data.models import OrderLine, SalesOrder

EDITABLE = ("confirmed",)  # ready / fulfilled orders are already made; cancelled ones are closed


def customer_id_for(name: str) -> str:
    slug = re.sub(r"[^A-Z0-9]+", "", name.upper())[:16] or "CUSTOMER"
    return f"CUS-{slug}"


def propose_create(
    repo: BusinessRepository, today: date, customer: str, product_id: str, quantity: int, fulfilment_date: date,
    fulfilment_time: str | None = None, channel: str = "phone", notes: str | None = None,
    source_document_id: str | None = None,
) -> dict[str, Any]:
    if quantity <= 0:
        raise BusinessDataError("Order quantity must be more than zero")
    if fulfilment_date < today:
        raise BusinessDataError(f"{fulfilment_date:%d %b} is in the past; give a fulfilment date from today on")
    name = customer.strip()
    if not name:
        raise BusinessDataError("Which customer is this order for?")
    known = repo.find_customer(name)
    product = repo.get_product(product_id)
    if product is None:
        raise BusinessDataError(f"Unknown product '{product_id}'")
    duplicate = next((o.id for o in repo.list_orders(fulfilment_date=fulfilment_date, status="confirmed")
                      if o.product_id == product_id and o.quantity == quantity
                      and known is not None and o.customer_id == known.id), None)
    return {
        "customer_id": known.id if known else customer_id_for(name),
        "customer_name": known.name if known else name,
        "new_customer": known is None,
        "product_id": product_id,
        "quantity": quantity,
        "unit_price": None if product.price is None else str(product.price),  # price snapshot
        "fulfilment_date": fulfilment_date.isoformat(),
        "fulfilment_time": fulfilment_time,
        "channel": channel,
        "notes": notes,
        "source_document_id": source_document_id,
        "possible_duplicate": duplicate,
    }


def apply_create(repo: BusinessRepository, payload: dict[str, Any], now: datetime) -> SalesOrder:
    order = SalesOrder(
        id=repo.next_order_id(payload["customer_name"]), customer_id=payload["customer_id"],
        customer_name=payload["customer_name"], order_date=now.date(),
        fulfilment_date=date.fromisoformat(payload["fulfilment_date"]), fulfilment_time=payload.get("fulfilment_time"),
        channel=payload.get("channel") or "phone", status="confirmed", notes=payload.get("notes"),
        source_document_id=payload.get("source_document_id"),
        lines=[OrderLine(line_no=1, product_id=payload["product_id"], quantity=payload["quantity"],
                         unit_price=None if payload.get("unit_price") is None else Decimal(payload["unit_price"]))],
    )
    return repo.create_sales_order(order, now)


def editable_order(repo: BusinessRepository, order_id: str) -> SalesOrder:
    order = repo.get_sales_order(order_id.strip().upper())
    if order is None:
        raise BusinessDataError(f"Unknown order '{order_id}'")
    if order.status not in EDITABLE:
        raise BusinessDataError(f"{order.id} is {order.status}; only confirmed orders can be changed or cancelled")
    return order


def propose_update(
    repo: BusinessRepository, today: date, order_id: str, quantity: int | None = None,
    fulfilment_date: date | None = None, fulfilment_time: str | None = None, product_id: str | None = None,
) -> dict[str, Any]:
    """One change to one order: quantity, date, time and/or the product itself (a wrong product is corrected
    here, keeping the order's id and its source note, never by cancel + re-add)."""
    order = editable_order(repo, order_id)
    if product_id is not None and product_id == order.lines[0].product_id:
        product_id = None
    if quantity is None and fulfilment_date is None and fulfilment_time is None and product_id is None:
        raise BusinessDataError("What should change: the product, the quantity, the date or the time?")
    if (quantity is not None or product_id is not None) and len(order.lines) != 1:
        raise BusinessDataError(f"{order.id} has several products; say which line to change")
    product = repo.get_product(product_id) if product_id else None
    if product_id and (product is None or not repo.get_recipe(product_id)):
        raise BusinessDataError(f"Unknown product '{product_id}'")
    if quantity is not None and quantity <= 0:
        raise BusinessDataError("Use cancel to remove an order; a quantity must be more than zero")
    if fulfilment_date is not None and fulfilment_date < today:
        raise BusinessDataError(f"{fulfilment_date:%d %b} is in the past")
    return {
        "order_id": order.id, "customer_name": order.customer_name, "product_id": order.lines[0].product_id,
        "new_product_id": product_id, "new_unit_price": str(product.price) if product and product.price is not None else None,
        "old_quantity": order.lines[0].quantity, "quantity": quantity,
        "old_fulfilment_date": order.fulfilment_date.isoformat(),
        "fulfilment_date": fulfilment_date.isoformat() if fulfilment_date else None,
        "fulfilment_time": fulfilment_time,
    }


def apply_update(repo: BusinessRepository, payload: dict[str, Any], now: datetime) -> SalesOrder:
    order = editable_order(repo, payload["order_id"])
    lines = None
    if payload.get("quantity") is not None or payload.get("new_product_id"):
        update: dict[str, Any] = {}
        if payload.get("quantity") is not None:
            update["quantity"] = payload["quantity"]
        if payload.get("new_product_id"):
            price = payload.get("new_unit_price")
            update |= {"product_id": payload["new_product_id"], "unit_price": Decimal(price) if price else None}
        lines = [order.lines[0].model_copy(update=update)]
    return repo.update_sales_order(
        order.id, now, lines=lines,
        fulfilment_date=date.fromisoformat(payload["fulfilment_date"]) if payload.get("fulfilment_date") else None,
        fulfilment_time=payload.get("fulfilment_time"),
    )


def propose_cancel(repo: BusinessRepository, order_id: str) -> dict[str, Any]:
    order = editable_order(repo, order_id)
    return {"order_id": order.id, "customer_name": order.customer_name,
            "fulfilment_date": order.fulfilment_date.isoformat(),
            "lines": [{"product_id": line.product_id, "quantity": line.quantity} for line in order.lines]}


def apply_cancel(repo: BusinessRepository, payload: dict[str, Any], now: datetime) -> SalesOrder:
    """Removes the order's demand. Stock already used for it stays used: nothing is reversed."""
    order = editable_order(repo, payload["order_id"])
    return repo.update_sales_order(order.id, now, status="cancelled")
