"""Keyless guided assistant: deterministic intent routing + templated replies over the real tools.

It does not pretend to understand arbitrary language. It handles the guided demo
actions and a few unambiguous English/Hinglish phrasings; everything else gets an
honest "needs live AI" answer.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from . import hinglish
from .quantities import parse_quantity
from .speech import to_speech
from .tools import ToolResult, execute

if TYPE_CHECKING:
    from ..deps import Services
    from ..storage.state import Conversation

INTENTS = (
    "ask_quantity", "briefing", "record_consumption", "confirm", "cancel", "explain_risk",
    "track_supplier", "record_receipt", "run_check", "create_order", "update_order", "cancel_order",
    "fulfilment_check", "what_if",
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
    language: str = hinglish.LANGUAGE
    speech: str = ""  # Devanagari rendering of `reply` for Hindi text-to-speech
    awaiting: dict[str, Any] | None = None  # a question Ceevaa asked and is waiting to be answered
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
    "egg": "eggs", "eggs": "eggs", "anda": "eggs", "ande": "eggs", "guddu": "eggs", "guddlu": "eggs",
    "milk": "milk", "doodh": "milk", "dudh": "milk", "paalu": "milk",
    "chocolate": "chocolate", "cocoa": "chocolate",
}
DEVANAGARI_INGREDIENTS = {"बटर": "butter", "मक्खन": "butter", "मैदा": "flour", "चीनी": "sugar", "अंडे": "eggs",
                          "दूध": "milk", "चॉकलेट": "chocolate"}
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
# Normalise common Hindi-script words to the Roman forms the matcher understands.
DEVANAGARI_WORDS = {
    "किलोग्राम": "kg", "किलो": "kg", "ग्राम": "g", "लीटर": "litre", "हाँ": "haan", "हां": "haan", "जी हाँ": "haan", "नहीं": "nahi",
    "नही": "nahi", "मॉनिटर": "monitor", "ट्रैक": "track", "याद": "yaad", "क्यों": "kyun", "अपडेट": "update",
    "ब्रीफिंग": "briefing", "आ गई": "aa gaya", "आ गया": "aa gaya", "यूज़": "use", "यूज": "use", "रिस्क": "risk",
    "केक": "cake", "कपकेक": "cupcake", "बल्क": "bulk", "चेक": "check", "डिलीवरी": "delivery",
}


def normalise(text: str) -> str:
    """Map Devanagari words/digits from speech recognition onto the Roman vocabulary."""
    out = text.translate(DEVANAGARI_DIGITS)
    for hindi, roman in sorted({**DEVANAGARI_WORDS, **DEVANAGARI_INGREDIENTS}.items(), key=lambda kv: -len(kv[0])):
        out = out.replace(hindi, f" {roman} ")
    return re.sub(r"\s+", " ", out).strip()


QTY = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|kgs|kilo|kilos|g|gm|gms|gram|grams|ml|l|litres?|liters?|ltr|"
                 r"pieces?|pcs|eggs?|ande|anda|trays?|packets?|packs?)\b")
YES = re.compile(r"^\s*(yes|yeah|yep|haan|haa|han|ha|ji|ji haan|confirm|confirmed|ok|okay|theek hai|thik hai|sure|avunu)\b")
NO = re.compile(r"^\s*(no|nope|nahi|nahin|nako|cancel|mat|vaddu)\b")
TIME = re.compile(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|baje|ki|ke)?\b")


REASONS = (  # most specific first
    (r"\bbulk\b.*\bcake|\bcake\b.*\bbulk\b", "bulk cake order"),
    (r"\bcupcakes?\b", "cupcake batch"),
    (r"\bcookies?\b", "cookie batch"),
    (r"\bcakes?\b", "cake order"),
)


def usage_reason(t: str) -> str:
    """What the stock was used for, taken from the owner's words; 'production' when unstated."""
    return next((reason for pattern, reason in REASONS if re.search(pattern, t)), "production")


USE_WORDS = r"\b(use|used|hua|hui|laga|lag gaya|lagi|consume|consumed|khatam|kharch|ayyindi)\b"


RECEIPT = re.compile(r"\b(arrived|received|delivered|aa gaya|aa gayi|aagaya|aagayi|aaya|aayi|aa chuka|aa chuki|"
                     r"pahunch gaya|pahunch gayi|pahuncha|pahunchi|mil gaya|mil gayi|vachindi|vachesindi)\b")
NEGATION = re.compile(r"\b(nahi|nahin|not|no|didn't|hasn't|ledu|raledu)\b")


WHAT_IF = re.compile(r"\b(what if|agar|suppose|kya hoga|instead)\b")


def detect(text: str) -> tuple[str | None, dict[str, Any]]:
    t = normalise(text).lower().strip()
    if NO.match(t):
        return "cancel", {}
    # "Haan aa gayi" / "Yes, the delivery arrived" is a delivery, not a bare yes ("nahi aayi" is not).
    if RECEIPT.search(t) and not NEGATION.search(t) and not re.search(r"\b(monitor|track|watch|remind|yaad)\b", t):
        return "record_receipt", {}
    if YES.match(t):
        return "confirm", {}
    ingredient = next((v for k, v in INGREDIENT_WORDS.items() if re.search(rf"\b{k}\b", t)), None)
    if re.search(r"\b(monitor|track|watch|remind|yaad|follow ?up)\b", t):
        args: dict[str, Any] = {}
        time = TIME.search(re.sub(QTY, " ", t))
        if time:
            args["deadline"] = f"{time.group(1)}:{time.group(2) or '00'}" + (
                f" {time.group(3)}" if time.group(3) in ("am", "pm") else "")
        return "track_supplier", args
    qty = parse_quantity(t)
    used = re.search(USE_WORDS, t)
    if qty and (ingredient or used):
        return "record_consumption", {"ingredient_id": ingredient or "butter",
                                      "quantity": qty[0], "unit": qty[1], "reason": usage_reason(t)}
    if ingredient and used:
        # Stock use without an amount (often a misheard number): ask instead of guessing.
        return "ask_quantity", {"ingredient_id": ingredient, "reason": usage_reason(t)}
    if WHAT_IF.search(t):
        number = re.search(r"\b(\d+(?:\.\d+)?)\b", t)
        if number:
            if ingredient:
                q = parse_quantity(t)
                return "what_if", {"ingredient_id": ingredient, "quantity": q[0] if q else float(number.group(1)),
                                   "unit": q[1] if q else None}
            return "what_if", {"order_quantity": int(float(number.group(1)))}
    if re.search(r"\b(check|status)\b", t) and re.search(r"\b(commit|monitor|delivery|alert|supplier)", t):
        return "run_check", {}
    if re.search(r"\b(why|kyun|kyon|worry|explain|forecast|risk|booked|short)\b", t):
        return "explain_risk", {}
    if re.search(r"\b(briefing|update|summary|good morning|business|aaj ka|today)\b", t):
        return "briefing", {}
    return None, {}


# ---- intent handlers ------------------------------------------------------------------------
def _pending_payload(result: ToolResult, text: str) -> dict[str, Any] | None:
    if result.ok and "pending_action_id" in result.data:
        return {"id": result.data["pending_action_id"], "readback": text, "expires_at": result.data["expires_at"]}
    return None


def _first_open_purchase(svc: "Services", ingredient_id: str | None = None) -> str | None:
    open_pos = svc.repo.list_purchases(ingredient_id=ingredient_id, open_only=True)
    return open_pos[0].id if open_pos else None


def _target_action(svc: "Services", args: dict[str, Any], conversation_id: str | None) -> str | None:
    """An explicit id (tapped chip), else the latest open proposal in THIS conversation."""
    if args.get("pending_action_id"):
        return args["pending_action_id"]
    latest = svc.actions.latest_pending(conversation_id)
    return latest.id if latest else None


def _in_context(svc: "Services", intent: str | None, conversation_id: str | None) -> str | None:
    """Read a short answer against what was just asked."""
    latest = svc.actions.latest_pending(conversation_id)
    if intent == "record_receipt" and latest and latest.kind == "record_receipt":
        return "confirm"  # "aa gayi" again while that receipt waits for a yes
    if intent == "confirm" and latest is None and conversation_id:
        messages = svc.conversations.messages(conversation_id)
        if messages and messages[-1]["speaker"] == "owner":
            messages = messages[:-1]  # this very answer is already logged
        if messages and messages[-1]["speaker"] == "alert":
            return "record_receipt"  # "Haan" to the alert's "Kya delivery aa gayi?"
    return intent


def _resolve_failed(summary: str) -> str:
    """Owner-facing text for a confirm/cancel that could not happen."""
    if any(word in summary for word in ("expired", "cancelled", "No such pending action")):
        return hinglish.EXPIRED
    return hinglish.failed(summary)


def _propose(turn: Turn, name: str, **call_args: Any) -> tuple[str, dict[str, Any] | None]:
    result = turn.run(name, **call_args)
    if not result.ok:
        return hinglish.failed(result.summary), None
    text = hinglish.readback(turn.svc.repo, result.data)
    return text, _pending_payload(result, text)


def _propose_order(turn: Turn, name: str, **call_args: Any) -> tuple[str, dict[str, Any] | None]:
    result = turn.run(name, **{k: v for k, v in call_args.items() if v is not None})
    if not result.ok:
        return hinglish.failed(result.summary), None
    text = hinglish.order_readback(turn.svc.repo, result.data, turn.svc.clock.today().isoformat())
    return text, _pending_payload(result, text)


def _latest_order(svc: "Services") -> str | None:
    """The most recently created confirmed order ("what if the school orders 150 instead")."""
    row = svc.db.one("SELECT id FROM sales_orders WHERE status = 'confirmed' ORDER BY created_at DESC, id DESC LIMIT 1")
    return row["id"] if row else None


def handle(
    svc: "Services",
    intent: str | None,
    args: dict[str, Any],
    text: str | None = None,
    conversation: "Conversation | None" = None,
) -> ChatReply:
    awaiting = conversation.awaiting if conversation else None
    conversation_id = conversation.id if conversation else None
    if intent is None and text:
        intent, detected = detect(text)
        args = {**detected, **args}
        # Answering Ceevaa's question: "1.2 kilo" completes the stock update it asked about.
        if awaiting and awaiting.get("intent") == "record_consumption" and intent in (None, "record_consumption"):
            quantity = parse_quantity(normalise(text))
            if quantity:
                intent = "record_consumption"
                args = {"ingredient_id": awaiting["ingredient_id"], "reason": awaiting["reason"],
                        "quantity": quantity[0], "unit": quantity[1], **{k: v for k, v in args.items()
                                                                          if k not in ("ingredient_id", "reason")}}
    intent = _in_context(svc, intent, conversation_id)
    turn = Turn(svc)
    repo = svc.repo
    pending = None
    next_awaiting: dict[str, Any] | None = None
    reply: str

    if intent == "ask_quantity":
        reply = hinglish.ask_quantity(repo, args["ingredient_id"])
        next_awaiting = {"intent": "record_consumption", "ingredient_id": args["ingredient_id"],
                         "reason": args.get("reason", "production")}
    elif intent == "briefing":
        result = turn.run("get_business_briefing")
        reply = hinglish.briefing(repo, result.data) if result.ok else hinglish.failed(result.summary)
    elif intent == "record_consumption":
        reply, pending = _propose(
            turn, "propose_inventory_consumption",
            ingredient_id=args.get("ingredient_id", "butter"),
            quantity=args.get("quantity", 1.2),
            unit=args.get("unit", "kg"),
            reason=args.get("reason", "bulk cake order"),
        )
    elif intent == "record_receipt":
        po = args.get("purchase_id") or _first_open_purchase(svc)
        if not po:
            reply = hinglish.NO_OPEN_PURCHASE
        else:
            extra = {"quantity": args["quantity"], "unit": args.get("unit")} if args.get("quantity") else {}
            reply, pending = _propose(turn, "propose_purchase_receipt", purchase_id=po, **extra)
    elif intent == "confirm":
        action_id = _target_action(svc, args, conversation_id)
        if not action_id:
            reply = hinglish.NOTHING_PENDING
        else:
            result = turn.run("confirm_pending_action", pending_action_id=action_id)
            reply = hinglish.confirmed(repo, result.data) if result.ok else _resolve_failed(result.summary)
    elif intent == "cancel":
        action_id = _target_action(svc, args, conversation_id)
        if not action_id:
            reply = hinglish.NOTHING_PENDING
        else:
            result = turn.run("cancel_pending_action", pending_action_id=action_id)
            reply = hinglish.cancelled(bool(result.data.get("cancelled")))
    elif intent == "explain_risk":
        result = turn.run("assess_inventory_impact", ingredient_id=args.get("ingredient_id", "butter"))
        reply = hinglish.explain_risk(repo, result.data) if result.ok else hinglish.failed(result.summary)
    elif intent == "track_supplier":
        po = args.get("purchase_id") or _first_open_purchase(svc, args.get("ingredient_id"))
        if not po:
            reply = hinglish.NO_OPEN_PURCHASE
        else:
            result = turn.run("create_monitoring_commitment", purchase_id=po, deadline=args.get("deadline"), note=text)
            reply = hinglish.commitment_created(result.data) if result.ok else hinglish.failed(result.summary)
    elif intent == "create_order":
        reply, pending = _propose_order(turn, "propose_sales_order", customer=args.get("customer", ""),
                                        product_id=args.get("product_id", "cupcake"), quantity=args.get("quantity", 0),
                                        fulfilment_date=args.get("fulfilment_date", "tomorrow"),
                                        fulfilment_time=args.get("fulfilment_time"))
    elif intent == "update_order":
        reply, pending = _propose_order(turn, "propose_order_update", order_id=args.get("order_id", ""),
                                        quantity=args.get("quantity"), fulfilment_date=args.get("fulfilment_date"))
    elif intent == "cancel_order":
        reply, pending = _propose_order(turn, "propose_order_cancellation", order_id=args.get("order_id", ""))
    elif intent in ("fulfilment_check", "what_if"):
        call: dict[str, Any] = {"fulfilment_date": args.get("fulfilment_date")}
        if intent == "what_if" and args.get("ingredient_id"):
            call |= {"what_if_ingredient_id": args["ingredient_id"], "what_if_used_quantity": args.get("quantity"),
                     "what_if_unit": args.get("unit")}
        elif intent == "what_if":
            order_id = args.get("order_id") or _latest_order(svc)
            if order_id:
                call |= {"what_if_order_id": order_id, "what_if_order_quantity": args.get("order_quantity")}
        result = turn.run("assess_fulfilment_risk", **{k: v for k, v in call.items() if v is not None})
        reply = hinglish.fulfilment(repo, result.data) if result.ok else hinglish.failed(result.summary)
    elif intent == "run_check":
        result = turn.run("check_due_commitments")
        reply = hinglish.check_report(result.data) if result.ok else hinglish.failed(result.summary)
    else:
        intent = None
        reply = hinglish.UNSUPPORTED
    return ChatReply(reply=reply, speech=to_speech(reply), intent=intent, tool_calls=turn.calls,
                     pending_action=pending, awaiting=next_awaiting)
