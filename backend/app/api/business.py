"""Chat (text fallback / guided demo) and direct, validated business endpoints."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..agent import keyless
from ..agent.tools import ToolResult, execute
from ..deps import Services, get_services
from ..storage.actions import current_conversation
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
    try:
        reply = keyless.handle(svc, body.intent, body.args, body.message, conversation=conv)
    finally:
        current_conversation.reset(token)
    svc.messages.add(conv.id, "assistant", reply.reply, "text", now, reply.language, reply.source_refs)
    svc.conversations.set_awaiting(conv.id, reply.awaiting)
    svc.conversations.touch(conv.id, svc.clock.now_fn(), first_text=user_text)

    alerts = []
    if any(call.ok and call.name in WRITE_TOOLS for call in reply.tool_calls):
        alerts = await after_change(svc, f"chat:{reply.intent}")
    await svc.hub.publish({"type": "conversations.changed", "id": conv.id})
    return reply.model_dump() | {
        "source_refs": reply.source_refs,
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
               "propose_inventory_consumption", "propose_purchase_receipt"}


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
