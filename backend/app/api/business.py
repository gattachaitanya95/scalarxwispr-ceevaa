"""Chat (text fallback / guided demo) and direct, validated business endpoints."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from ..agent import keyless
from ..agent.tools import ToolResult, execute
from ..deps import Services, get_services
from ..domain.invoicing import invoice_pdf
import uuid

from ..storage.actions import current_conversation, current_turn
from .common import after_change, ok_or_422

router = APIRouter(prefix="/api", tags=["business"])


class ChatRequest(BaseModel):
    message: str | None = Field(None, max_length=1000)
    intent: Literal[keyless.INTENTS] | None = None  # type: ignore[valid-type]
    args: dict[str, Any] = Field(default_factory=dict)
    # Omit to start a new conversation (page load, idle, new day, "New conversation").
    conversation_id: str | None = Field(None, max_length=64)
    # First message after re-opening a conversation from history: its old proposals must not be confirmable.
    resume: bool = False


@router.post("/chat")
async def chat(body: ChatRequest, svc: Services = Depends(get_services)) -> dict:
    """Text/voice-transcript channel. Without AI keys it runs the deterministic guided assistant."""
    now = svc.clock.now()
    conv, created = svc.resolve_conversation(body.conversation_id)
    if body.resume and not created:
        svc.actions.expire_all()
    waiting = []
    if created:
        # Alerts that fired while nobody was talking open the new conversation.
        waiting = svc.alerts.list(unread_only=True)
        for alert in reversed(waiting):
            svc.messages.add(conv.id, "alert", alert.message, "alert", now, "hi-en", [f"alert:{alert.id}"])

    user_text = body.message or f"[{body.intent}]"
    svc.messages.add(conv.id, "owner", user_text, "text", now)
    token = current_conversation.set(conv.id)
    turn_token = current_turn.set(f"chat:{uuid.uuid4().hex}")
    try:
        reply = keyless.handle(svc, body.intent, body.args, body.message, conversation=conv)
    finally:
        current_conversation.reset(token)
        current_turn.reset(turn_token)
    evidence = [{"tool": c.name, "args": c.args, "ok": c.ok, "facts": c.summary, "sources": c.source_refs}
                for c in reply.tool_calls]
    svc.messages.add(conv.id, "assistant", reply.reply, "text", now, reply.language, reply.source_refs, evidence)
    svc.conversations.set_awaiting(conv.id, reply.awaiting)
    svc.conversations.touch(conv.id, svc.clock.now_fn(), first_text=user_text)

    alerts = []
    if any(call.ok and call.name in WRITE_TOOLS for call in reply.tool_calls):
        alerts = await after_change(svc, f"chat:{reply.intent}")
    await svc.hub.publish({"type": "conversations.changed", "id": conv.id})
    return reply.model_dump() | {
        "source_refs": reply.source_refs,
        "evidence": evidence,
        "alerts": alerts,
        "conversation_id": conv.id,
        "conversation_created": created,
        "waiting_alerts": [a.model_dump(mode="json") for a in waiting],
    }


@router.get("/conversations")
def list_conversations(svc: Services = Depends(get_services)) -> list[dict]:
    return [c.model_dump(mode="json", exclude={"awaiting"}) for c in svc.conversations.list() if c.message_count]


@router.get("/conversations/{conversation_id}/messages")
def conversation_messages(conversation_id: str, svc: Services = Depends(get_services)) -> list[dict]:
    if svc.conversations.get(conversation_id) is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return svc.conversations.messages(conversation_id)


WRITE_TOOLS = {"confirm_pending_action", "create_monitoring_commitment", "cancel_pending_action",
               "propose_inventory_consumption", "propose_purchase_receipt", "propose_sales_order",
               "propose_order_update", "propose_order_cancellation", "propose_purchase_order",
               "propose_invoice_draft", "propose_order_from_note"}


class ConsumeRequest(BaseModel):
    ingredient_id: str
    quantity: float = Field(..., gt=0)
    unit: str | None = Field(None, max_length=20)
    reason: str = "production"


@router.post("/inventory/consume")
async def propose_consumption(body: ConsumeRequest, svc: Services = Depends(get_services)) -> ToolResult:
    """Step 1: returns a pending action. Nothing changes until /api/actions/{id}/confirm."""
    result = ok_or_422(execute(svc, "propose_inventory_consumption", body.model_dump()))
    await svc.hub.publish({"type": "state.changed", "reason": "proposed"})
    return result


class ReceiptRequest(BaseModel):
    quantity: float | None = Field(None, gt=0)
    unit: str | None = Field(None, max_length=20)


@router.post("/purchases/{purchase_id}/receipt")
async def propose_receipt(purchase_id: str, body: ReceiptRequest, svc: Services = Depends(get_services)) -> ToolResult:
    result = ok_or_422(execute(svc, "propose_purchase_receipt", {"purchase_id": purchase_id} | body.model_dump()))
    await svc.hub.publish({"type": "state.changed", "reason": "proposed"})
    return result


@router.get("/orders")
def list_orders(fulfilment_date: str | None = None, status: str | None = None,
                svc: Services = Depends(get_services)) -> ToolResult:
    return ok_or_422(execute(svc, "get_sales_orders", {"fulfilment_date": fulfilment_date, "status": status}))


class OrderRequest(BaseModel):
    customer: str = Field(..., max_length=80)
    product_id: str
    quantity: int = Field(..., gt=0, le=10000)
    fulfilment_date: str = "tomorrow"
    fulfilment_time: str | None = Field(None, max_length=10)
    notes: str | None = Field(None, max_length=200)


@router.post("/orders")
async def propose_order(body: OrderRequest, svc: Services = Depends(get_services)) -> ToolResult:
    """Step 1: returns a pending action. The order exists only after /api/actions/{id}/confirm."""
    result = ok_or_422(execute(svc, "propose_sales_order", body.model_dump()))
    await svc.hub.publish({"type": "state.changed", "reason": "proposed"})
    return result


class OrderUpdateRequest(BaseModel):
    quantity: int | None = Field(None, gt=0, le=10000)
    fulfilment_date: str | None = None
    fulfilment_time: str | None = Field(None, max_length=10)


@router.post("/orders/{order_id}/update")
async def propose_order_update(order_id: str, body: OrderUpdateRequest,
                               svc: Services = Depends(get_services)) -> ToolResult:
    result = ok_or_422(execute(svc, "propose_order_update", {"order_id": order_id} | body.model_dump()))
    await svc.hub.publish({"type": "state.changed", "reason": "proposed"})
    return result


@router.post("/orders/{order_id}/cancel")
async def propose_order_cancel(order_id: str, svc: Services = Depends(get_services)) -> ToolResult:
    result = ok_or_422(execute(svc, "propose_order_cancellation", {"order_id": order_id}))
    await svc.hub.publish({"type": "state.changed", "reason": "proposed"})
    return result


@router.get("/purchase-orders")
def list_purchase_orders(open_only: bool = False, svc: Services = Depends(get_services)) -> list[dict[str, Any]]:
    return [po.model_dump(mode="json") | {"total": None if po.total is None else str(po.total)}
            for po in svc.repo.list_purchase_orders(open_only=open_only)]


@router.get("/purchase-orders/{po_id}")
def get_purchase_order(po_id: str, svc: Services = Depends(get_services)) -> dict[str, Any]:
    po = svc.repo.get_purchase_order(po_id.upper())
    if po is None:
        raise HTTPException(404, f"Unknown purchase order '{po_id}'")
    return po.model_dump(mode="json") | {"total": None if po.total is None else str(po.total)}


class PurchaseOrderRequest(BaseModel):
    ingredient_id: str
    quantity: float | None = Field(None, gt=0)
    unit: str | None = Field(None, max_length=20)
    supplier: str | None = Field(None, max_length=80)
    for_day: str | None = None
    expected_date: str | None = None
    expected_time: str | None = Field(None, max_length=10)


@router.post("/purchase-orders/recommendation")
async def recommend_purchase(body: PurchaseOrderRequest, svc: Services = Depends(get_services)) -> ToolResult:
    """What to buy and from whom, plus a message for the owner to send. Records nothing."""
    result = ok_or_422(execute(svc, "recommend_purchase", body.model_dump()))
    await svc.hub.publish({"type": "state.changed", "reason": "supplier_draft"})
    return result


@router.post("/purchase-orders")
async def propose_purchase_order(body: PurchaseOrderRequest, svc: Services = Depends(get_services)) -> ToolResult:
    """Step 1: the amount still short after open orders, in whole supplier packs. Never adds stock."""
    result = ok_or_422(execute(svc, "propose_purchase_order", body.model_dump()))
    await svc.hub.publish({"type": "state.changed", "reason": "proposed"})
    return result


@router.post("/purchase-orders/{po_id}/receipts")
async def propose_goods_receipt(po_id: str, body: ReceiptRequest, svc: Services = Depends(get_services)) -> ToolResult:
    """Step 1 of a delivery (partial allowed, never more than outstanding); stock changes on confirm."""
    result = ok_or_422(execute(svc, "propose_purchase_receipt", {"purchase_id": po_id} | body.model_dump()))
    await svc.hub.publish({"type": "state.changed", "reason": "proposed"})
    return result


class InvoiceRequest(BaseModel):
    order_id: str | None = Field(None, max_length=40)
    customer: str | None = Field(None, max_length=80)


@router.post("/invoices/drafts")
async def propose_invoice(body: InvoiceRequest, svc: Services = Depends(get_services)) -> ToolResult:
    """Step 1 of a draft invoice from an existing order; an existing live draft is returned instead."""
    result = ok_or_422(execute(svc, "propose_invoice_draft", body.model_dump()))
    await svc.hub.publish({"type": "state.changed", "reason": "proposed"})
    return result


@router.get("/invoices")
def list_invoices(svc: Services = Depends(get_services)) -> list[dict[str, Any]]:
    return [i.model_dump(mode="json") for i in svc.repo.list_invoices()]


@router.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: str, svc: Services = Depends(get_services)) -> dict[str, Any]:
    invoice = svc.repo.get_invoice(invoice_id.upper())
    if invoice is None:
        raise HTTPException(404, f"Unknown invoice '{invoice_id}'")
    return invoice.model_dump(mode="json")


@router.get("/invoices/{invoice_id}/pdf")
def get_invoice_pdf(invoice_id: str, svc: Services = Depends(get_services)) -> Response:
    invoice = svc.repo.get_invoice(invoice_id.upper())
    if invoice is None:
        raise HTTPException(404, f"Unknown invoice '{invoice_id}'")
    return Response(invoice_pdf(svc.repo, invoice), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{invoice.id}-draft.pdf"'})


@router.get("/insights/fulfilment")
def fulfilment_risk(
    fulfilment_date: str | None = None, what_if_order_id: str | None = None, what_if_order_quantity: int | None = None,
    what_if_ingredient_id: str | None = None, what_if_used_quantity: float | None = None, what_if_unit: str | None = None,
    svc: Services = Depends(get_services),
) -> ToolResult:
    """Read-only: a what-if never changes data."""
    args = {k: v for k, v in locals().items() if k != "svc" and v is not None}
    return ok_or_422(execute(svc, "assess_fulfilment_risk", args))


@router.post("/actions/{action_id}/confirm")
async def confirm_action(action_id: str, svc: Services = Depends(get_services)) -> dict:
    result = ok_or_422(execute(svc, "confirm_pending_action", {"pending_action_id": action_id}))
    alerts = await after_change(svc, "confirmed")
    return result.model_dump() | {"alerts": alerts}


@router.post("/actions/{action_id}/cancel")
async def cancel_action(action_id: str, svc: Services = Depends(get_services)) -> ToolResult:
    result = execute(svc, "cancel_pending_action", {"pending_action_id": action_id})
    await svc.hub.publish({"type": "state.changed", "reason": "cancelled"})
    return result


class MonitorRequest(BaseModel):
    purchase_id: str
    deadline: str | None = None
    note: str | None = None


@router.post("/monitoring/create")
async def create_monitor(body: MonitorRequest, svc: Services = Depends(get_services)) -> dict:
    result = ok_or_422(execute(svc, "create_monitoring_commitment", body.model_dump()))
    alerts = await after_change(svc, "commitment")
    return result.model_dump() | {"alerts": alerts}


@router.get("/records")
def records(svc: Services = Depends(get_services)) -> dict[str, Any]:
    """Everything the owner can look up, for the sidebar's Records tab. Read-only; numbers are the stored ones
    (amounts in the item's own unit come formatted by the engine), nothing is computed here beyond counts."""
    from ..agent.format import qty
    from ..agent.tools import item_amount

    repo = svc.repo
    orders = sorted(repo.list_sales_orders(), key=lambda o: (o.fulfilment_date, o.fulfilment_time or ""), reverse=True)
    products = {p.id: p.name for p in repo.list_products()}
    by_customer: dict[str, list] = {}
    for o in orders:
        by_customer.setdefault(o.customer_name.casefold(), []).append(o)
    customers = []
    for c in repo.list_customers():
        mine = [o for o in by_customer.get(c.name.casefold(), []) if o.status != "cancelled"]
        customers.append({"id": c.id, "name": c.name, "phone": c.phone, "contact": c.preferred_contact,
                          "orders": len(mine),
                          "next": next((o.fulfilment_date.isoformat() for o in reversed(mine)
                                        if o.status in ("confirmed", "ready")
                                        and o.fulfilment_date >= svc.clock.today()), None)})
    customers.sort(key=lambda c: (-c["orders"], c["name"]))
    return {
        "orders": [{"id": o.id, "customer": o.customer_name, "date": o.fulfilment_date.isoformat(),
                    "time": o.fulfilment_time, "status": o.status, "channel": o.channel,
                    "items": [{"product": products.get(l.product_id, l.product_id), "quantity": l.quantity,
                               "total": None if l.total is None else str(l.total)} for l in o.lines]}
                   for o in orders],
        "customers": customers,
        "invoices": [i.model_dump(mode="json") for i in repo.list_invoices()],
        "purchase_orders": [{"id": po.id, "supplier": po.supplier_name, "expected_at": po.expected_at.isoformat(),
                             "status": po.status, "total": None if po.total is None else str(po.total),
                             "lines": [{"item": l.item_id, "ordered": qty(repo, l.item_id, l.ordered_qty),
                                        "what": item_amount(repo, l.item_id, l.ordered_qty),
                                        "received": qty(repo, l.item_id, l.received_qty),
                                        "outstanding": qty(repo, l.item_id, max(0, l.ordered_qty - l.received_qty))
                                        if po.status not in ("received", "cancelled") else None}
                                       for l in po.lines]}
                            for po in sorted(repo.list_purchase_orders(), key=lambda p: p.expected_at, reverse=True)],
        "stock": [{"id": i.id, "name": i.name, "on_hand": qty(repo, i.id, i.on_hand)} for i in repo.list_ingredients()],
    }
