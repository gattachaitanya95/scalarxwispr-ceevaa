"""Purchasing: how much to buy, from whom, and the purchase order itself.

A purchase order is a promise from a supplier, never stock: inventory changes only when a goods
receipt is recorded against a line (see the repository's `record_receipt`).

Residual shortfall (blueprint): max(0, required - (on_hand + outstanding on open purchase orders)),
taken from the fulfilment engine so it matches every other number Ceevaa says. It is then rounded
UP to whole supplier packs; the supplier whose packs overshoot least wins (then a known price, then
the cheaper total).
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from ..business_data.base import BusinessDataError, BusinessRepository
from ..business_data.models import PurchaseOrder, PurchaseOrderLine, SupplierItem
from ..storage.state import IST
from .fulfilment import assess_fulfilment

DELIVER_BY = time(7, 0)  # default: before baking on the day the stock is needed


class SupplierOption(BaseModel):
    supplier_id: str
    supplier_name: str
    pack_size: int
    packs: int
    quantity: int
    price_per_pack: Decimal | None
    total: Decimal | None
    terms: str | None


class PurchasePlan(BaseModel):
    item_id: str
    target_date: date
    required: int  # today's unmade orders + the target day's demand
    on_hand: int
    outstanding: int  # still to arrive on open purchase orders that are not yet late (contingent, not stock)
    residual: int  # short even if every on-time open purchase order arrives
    overdue: int = 0  # on open purchase orders already past their due time: not counted as cover
    overdue_ids: list[str] = []
    requested: int | None  # an amount the owner asked for, if any
    chosen: SupplierOption
    options: list[SupplierOption]
    expected_at: datetime


def _option(repo: BusinessRepository, offer: SupplierItem, need: int) -> SupplierOption:
    supplier = next((s for s in repo.list_suppliers() if s.id == offer.supplier_id), None)
    packs = max(1, math.ceil(need / offer.pack_size))
    price = offer.price_per_pack
    return SupplierOption(
        supplier_id=offer.supplier_id, supplier_name=supplier.name if supplier else offer.supplier_id,
        pack_size=offer.pack_size, packs=packs, quantity=packs * offer.pack_size, price_per_pack=price,
        total=None if price is None else price * packs, terms=supplier.default_terms if supplier else None)


def plan_purchase(
    repo: BusinessRepository, today: date, target_date: date, item_id: str, now: datetime,
    supplier_id: str | None = None, quantity: int | None = None, expected_at: datetime | None = None,
) -> PurchasePlan:
    """What to buy for `item_id` so the target day's demand can be met. Reads only; writes nothing."""
    item = repo.get_ingredient(item_id)
    if item is None:
        raise BusinessDataError(f"Unknown item '{item_id}'")
    risk = assess_fulfilment(repo, today, target_date)
    short = next((s for s in risk.shortfalls if s.ingredient_id == item_id), None)
    # A delivery already past its due time and not received is uncertain: a backup must not lean on it.
    open_pos = repo.list_purchases(item_id, open_only=True)
    late = [p for p in open_pos if p.expected_at <= now]
    outstanding = sum(p.outstanding_g for p in open_pos if p not in late)
    overdue = sum(p.outstanding_g for p in late)
    residual = max(0, short.short - outstanding) if short else 0
    if quantity is not None and quantity <= 0:
        raise BusinessDataError("The amount to order must be more than zero")
    need = quantity if quantity is not None else residual
    if need == 0:
        raise BusinessDataError(
            f"Nothing needs ordering: {item.name.lower()} covers the demand"
            + (" once the open purchase orders arrive" if outstanding else "")
            + ". Give an amount if the owner still wants to order.")
    offers = repo.list_supplier_items(item_id)
    if supplier_id:
        offers = [o for o in offers if o.supplier_id == supplier_id]
        if not offers:
            raise BusinessDataError(f"{supplier_id} does not supply {item.name.lower()} in the records")
    if not offers:
        raise BusinessDataError(f"No supplier is set up for {item.name.lower()}")
    options = sorted((_option(repo, o, need) for o in offers),
                     key=lambda o: (o.quantity, o.total is None, o.total or 0, o.supplier_name))
    if expected_at is None:
        expected_at = datetime.combine(target_date, DELIVER_BY, IST)
        if expected_at <= now:
            expected_at = now + timedelta(hours=2)
    return PurchasePlan(
        item_id=item_id, target_date=target_date, required=short.required if short else 0,
        on_hand=item.on_hand, outstanding=outstanding, residual=residual, requested=quantity,
        overdue=overdue, overdue_ids=[p.id for p in late],
        chosen=options[0], options=options, expected_at=expected_at)


def hindi_when(when: datetime, today: date) -> str:
    """'kal subah 7 baje' - how the owner would say a delivery time to a Hyderabad supplier."""
    delta = (when.date() - today).days
    day = {0: "aaj", 1: "kal"}.get(delta, f"{when:%d %b}")
    hour = when.hour
    part = "subah" if hour < 12 else "dopahar" if hour < 16 else "shaam" if hour < 20 else "raat"
    clock = f"{hour % 12 or 12}" + (f":{when.minute:02d}" if when.minute else "")
    return f"{day} {part} {clock} baje"


def supplier_message(plan: PurchasePlan, item_name: str, business_name: str, today: date, amount: str) -> dict[str, str]:
    """A message the OWNER sends (Ceevaa never contacts suppliers), and a WhatsApp link that opens it ready to
    send; the owner picks the supplier's chat, so no phone number is needed or guessed."""
    from urllib.parse import quote

    c = plan.chosen
    packs = f"{c.packs} pack" + ("s" if c.packs > 1 else "")
    text = (f"Namaste {c.supplier_name}, {business_name} se. {amount} {item_name} ({packs}) "
            f"{hindi_when(plan.expected_at, today)} tak bhej dijiye. Dhanyavaad.")
    return {"supplier_name": c.supplier_name, "text": text, "whatsapp_url": "https://wa.me/?text=" + quote(text)}


def proposal_payload(plan: PurchasePlan, today: date) -> dict[str, Any]:
    c = plan.chosen
    return {
        "supplier_id": c.supplier_id, "supplier_name": c.supplier_name, "item_id": plan.item_id,
        "quantity": c.quantity, "pack_size": c.pack_size, "packs": c.packs,
        "price_per_pack": None if c.price_per_pack is None else str(c.price_per_pack),
        "total": None if c.total is None else str(c.total), "terms": c.terms,
        "order_date": today.isoformat(), "expected_at": plan.expected_at.isoformat(),
        "residual": plan.residual, "target_date": plan.target_date.isoformat(),
    }


def apply_purchase_order(repo: BusinessRepository, payload: dict[str, Any], action_id: str, now: datetime) -> PurchaseOrder:
    """Create the confirmed purchase order once (the action id is unique on the order)."""
    existing = next((po for po in repo.list_purchase_orders() if po.source_action_id == action_id), None)
    if existing:
        return existing
    price = payload["price_per_pack"]
    return repo.create_purchase_order(PurchaseOrder(
        id=repo.next_purchase_order_id(), supplier_id=payload["supplier_id"], supplier_name=payload["supplier_name"],
        order_date=date.fromisoformat(payload["order_date"]), expected_at=datetime.fromisoformat(payload["expected_at"]),
        status="open", terms=payload["terms"], source_action_id=action_id,
        notes=f"Backup for {payload['target_date']}; short {payload['residual']} even with open orders",
        lines=[PurchaseOrderLine(line_no=1, item_id=payload["item_id"], ordered_qty=payload["quantity"],
                                 pack_size=payload["pack_size"],
                                 price_per_pack=None if price is None else Decimal(price))],
    ), now)
