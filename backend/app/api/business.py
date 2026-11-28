"""Chat (text fallback / guided demo) and direct, validated business endpoints."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..agent import keyless
from ..agent.tools import ToolResult, execute
from ..deps import Services, get_services
from .common import after_change, ok_or_422

router = APIRouter(prefix="/api", tags=["business"])


class ChatRequest(BaseModel):
    message: str | None = Field(None, max_length=1000)
    intent: Literal[keyless.INTENTS] | None = None  # type: ignore[valid-type]
    args: dict[str, Any] = Field(default_factory=dict)
    session_id: str = Field("keyless", max_length=64)


@router.post("/chat")
async def chat(body: ChatRequest, svc: Services = Depends(get_services)) -> dict:
    """Text channel. Without AI keys it runs the deterministic guided assistant."""
    now = svc.clock.now()
    user_text = body.message or f"[{body.intent}]"
    svc.messages.add(body.session_id, "owner", user_text, "text", now)
    reply = keyless.handle(svc, body.intent, body.args, body.message)
    svc.messages.add(body.session_id, "assistant", reply.reply, "text", now, reply.language, reply.source_refs)
    alerts = []
    if any(call.ok and call.name in WRITE_TOOLS for call in reply.tool_calls):
        alerts = await after_change(svc, f"chat:{reply.intent}")
    return reply.model_dump() | {"source_refs": reply.source_refs, "alerts": alerts}


WRITE_TOOLS = {"confirm_pending_action", "create_monitoring_commitment", "cancel_pending_action",
               "propose_inventory_consumption", "propose_purchase_receipt"}


class ConsumeRequest(BaseModel):
    ingredient_id: str
    quantity: float = Field(..., gt=0)
    unit: Literal["g", "kg"] = "g"
    reason: str = "production"


@router.post("/inventory/consume")
async def propose_consumption(body: ConsumeRequest, svc: Services = Depends(get_services)) -> ToolResult:
    """Step 1: returns a pending action. Nothing changes until /api/actions/{id}/confirm."""
    result = ok_or_422(execute(svc, "propose_inventory_consumption", body.model_dump()))
    await svc.hub.publish({"type": "state.changed", "reason": "proposed"})
    return result


class ReceiptRequest(BaseModel):
    quantity: float | None = Field(None, gt=0)
    unit: Literal["g", "kg"] = "g"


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
