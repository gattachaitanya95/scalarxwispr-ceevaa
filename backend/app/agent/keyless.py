"""Keyless guided assistant: deterministic intent routing + templated replies over the real tools.

It does not pretend to understand arbitrary language. It handles the guided demo
actions and a few unambiguous English/Hinglish phrasings; everything else gets an
honest "needs live AI" answer.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from .format import grams, ingredient_name, product_name
from .tools import ToolResult, execute

if TYPE_CHECKING:
    from ..deps import Services

INTENTS = (
    "briefing", "record_consumption", "confirm", "cancel", "explain_risk",
    "track_supplier", "record_receipt", "run_check",
)


class ToolCallTrace(BaseModel):
    name: str
    args: dict[str, Any]
    ok: bool
    summary: str
    source_refs: list[str]


class ChatReply(BaseModel):
    reply: str
    intent: str | None
    mode: str = "keyless"
    tool_calls: list[ToolCallTrace] = Field(default_factory=list)
    pending_action: dict[str, Any] | None = None
    data: dict[str, Any] = Field(default_factory=dict)

    @property
    def source_refs(self) -> list[str]:
        refs: list[str] = []
        for call in self.tool_calls:
            refs += [r for r in call.source_refs if r not in refs]
        return refs


class Turn:
    """Collects tool calls for one reply."""

    def __init__(self, svc: "Services"):
        self.svc = svc
        self.calls: list[ToolCallTrace] = []

    def run(self, name: str, **args: Any) -> ToolResult:
        result = execute(self.svc, name, args)
        self.calls.append(ToolCallTrace(name=name, args=args, ok=result.ok, summary=result.summary,
                                        source_refs=result.source_refs))
        return result


# ---- free-text intent detection (deliberately narrow) ------------------------------------
INGREDIENT_WORDS = {
    "butter": "butter", "makhan": "butter", "makkhan": "butter", "venna": "butter",
    "flour": "flour", "maida": "flour", "sugar": "sugar", "cheeni": "sugar", "chini": "sugar",
    "egg": "eggs", "eggs": "eggs", "anda": "eggs", "ande": "eggs", "cocoa": "cocoa",
}
QTY = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|kgs|kilo|kilos|g|gm|gms|gram|grams)\b")
YES = re.compile(r"^\s*(yes|yeah|yep|haan|haa|han|ha|ji|ji haan|confirm|confirmed|ok|okay|theek hai|thik hai|sure|avunu)\b")
NO = re.compile(r"^\s*(no|nope|nahi|nahin|nako|cancel|mat|vaddu)\b")
TIME = re.compile(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|baje|ki|ke)?\b")


def detect(text: str) -> tuple[str | None, dict[str, Any]]:
    t = text.lower().strip()
    if YES.match(t):
        return "confirm", {}
    if NO.match(t):
        return "cancel", {}
    ingredient = next((v for k, v in INGREDIENT_WORDS.items() if re.search(rf"\b{k}\b", t)), None)
    if re.search(r"\b(monitor|track|watch|remind|yaad|follow ?up)\b", t):
        args: dict[str, Any] = {}
        time = TIME.search(re.sub(QTY, " ", t))
        if time:
            args["deadline"] = f"{time.group(1)}:{time.group(2) or '00'}" + (
                f" {time.group(3)}" if time.group(3) in ("am", "pm") else "")
        return "track_supplier", args
    if re.search(r"\b(arrived|received|delivered|aa gaya|aagaya|aaya|vachindi)\b", t):
        return "record_receipt", {}
    qty = QTY.search(t)
    if qty and (ingredient or "use" in t or "used" in t):
        unit = "kg" if qty.group(2).startswith("k") else "g"
        return "record_consumption", {"ingredient_id": ingredient or "butter",
                                      "quantity": float(qty.group(1)), "unit": unit}
    if re.search(r"\b(check|status)\b", t) and re.search(r"\b(commit|monitor|delivery|alert|supplier)", t):
        return "run_check", {}
    if re.search(r"\b(why|kyun|kyon|worry|explain|forecast|risk|booked|short)\b", t):
        return "explain_risk", {}
    if re.search(r"\b(briefing|update|summary|good morning|business|aaj ka|today)\b", t):
        return "briefing", {}
    return None, {}


# ---- intent handlers ------------------------------------------------------------------------
def _pending_payload(result: ToolResult) -> dict[str, Any] | None:
    if result.ok and "pending_action_id" in result.data:
        return {"id": result.data["pending_action_id"], "readback": result.data["readback"],
                "expires_at": result.data["expires_at"]}
    return None


def _first_open_purchase(svc: "Services", ingredient_id: str | None = None) -> str | None:
    open_pos = svc.repo.list_purchases(ingredient_id=ingredient_id, open_only=True)
    return open_pos[0].id if open_pos else None


def _explain_risk(svc: "Services", turn: Turn, ingredient_id: str = "butter") -> str:
    result = turn.run("assess_inventory_impact", ingredient_id=ingredient_id)
    if not result.ok:
        return result.summary
    data = result.data
    if not data["products"]:
        return f"There is no demand signal for tomorrow that depends on {ingredient_name(svc.repo, ingredient_id)}."
    p = max(data["products"], key=lambda x: x["gap_now"])
    name = product_name(svc.repo, p["product_id"], plural=True)
    samples = sorted(p["baseline"]["samples"], key=lambda s: s["date"])
    values = ", ".join(str(s["quantity"]) for s in samples)
    weekday = p["baseline"]["weekday"]
    parts = []
    if p["booked_covered"]:
        parts.append(f"Correct: the {p['booked_units']} booked {name} are confirmed and can be fulfilled "
                     f"(current capacity is {p['capacity_now']}).")
    else:
        parts.append(f"Careful: current capacity is {p['capacity_now']}, which does not cover the "
                     f"{p['booked_units']} booked {name}.")
    parts.append(f"The {p['baseline_units']} figure is the average of total {weekday} sales over the last "
                 f"{len(samples)} weeks ({values}), including walk-ins and pre-orders. It is not "
                 f"{p['baseline_units']} additional orders, and the booked {name} are already part of it.")
    if p["gap_now"] > 0 and data["pending_g"]:
        supplier = data["pending_purchases"][0]["supplier_name"] if data["pending_purchases"] else "the supplier"
        parts.append(f"{supplier}'s unreceived {grams(data['pending_g'])} would bring capacity to "
                     f"{p['capacity_if_pending_arrives']}, so extra buying may be unnecessary if that delivery arrives.")
    elif p["gap_now"] == 0:
        parts.append("Right now there is no gap against typical demand.")
    return " ".join(parts)


def handle(svc: "Services", intent: str | None, args: dict[str, Any], text: str | None = None) -> ChatReply:
    if intent is None and text:
        intent, detected = detect(text)
        args = {**detected, **args}
    turn = Turn(svc)
    pending = None
    reply: str

    if intent == "briefing":
        reply = turn.run("get_business_briefing").summary
    elif intent == "record_consumption":
        result = turn.run(
            "propose_inventory_consumption",
            ingredient_id=args.get("ingredient_id", "butter"),
            quantity=args.get("quantity", 1.2),
            unit=args.get("unit", "kg"),
            reason=args.get("reason", "bulk cake order"),
        )
        pending = _pending_payload(result)
        reply = (result.data["readback"] + " Please confirm (yes / no).") if pending else result.summary
    elif intent == "record_receipt":
        po = args.get("purchase_id") or _first_open_purchase(svc)
        if not po:
            reply = "There are no open purchases to receive."
        else:
            call_args = {"purchase_id": po} | ({"quantity": args["quantity"], "unit": args.get("unit", "g")}
                                                if args.get("quantity") else {})
            result = turn.run("propose_purchase_receipt", **call_args)
            pending = _pending_payload(result)
            reply = (result.data["readback"] + " Please confirm (yes / no).") if pending else result.summary
    elif intent == "confirm":
        action_id = args.get("pending_action_id")
        if not action_id:
            latest = svc.actions.latest_pending()
            action_id = latest.id if latest else None
        reply = turn.run("confirm_pending_action", pending_action_id=action_id).summary if action_id \
            else "There is nothing waiting for confirmation."
    elif intent == "cancel":
        action_id = args.get("pending_action_id")
        if not action_id:
            latest = svc.actions.latest_pending()
            action_id = latest.id if latest else None
        reply = turn.run("cancel_pending_action", pending_action_id=action_id).summary if action_id \
            else "There is nothing waiting for confirmation."
    elif intent == "explain_risk":
        reply = _explain_risk(svc, turn, args.get("ingredient_id", "butter"))
    elif intent == "track_supplier":
        po = args.get("purchase_id") or _first_open_purchase(svc, args.get("ingredient_id"))
        if not po:
            reply = "There is no open purchase to monitor."
        else:
            reply = turn.run("create_monitoring_commitment", purchase_id=po, deadline=args.get("deadline"),
                             note=text).summary
    elif intent == "run_check":
        reply = turn.run("check_due_commitments").summary
    else:
        intent = None
        reply = ("In no-key demo mode I can only handle the guided actions: morning briefing, recording "
                 "butter use, explaining tomorrow's risk, tracking the supplier delivery and running the "
                 "monitoring check. Add a Gemini API key to talk to Ceevaa freely in Hindi or English.")
    return ChatReply(reply=reply, intent=intent, tool_calls=turn.calls, pending_action=pending)
