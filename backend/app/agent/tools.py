"""Typed business tools shared by the keyless guided demo and the live voice agent.

Safety boundary: the model only *selects* tools and phrases results. Every argument
is validated here, every number is computed by domain code, and any state change
goes through propose -> explicit owner confirmation -> idempotent commit.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field, ValidationError

from ..business_data.base import BusinessDataError, NeedsClarification

BRIEF_ALL = 4  # up to this many orders today, each is read out; beyond, only the ones still to hand over
STATUS_WORDS = {"fulfilled": "completed", "ready": "ready for collection", "confirmed": "confirmed"}
from ..domain.briefing import build_briefing
from ..domain.capacity import ingredient_requirements, plain_number, production_capacity
from ..domain.forecast import weekday_baseline
from ..domain.fulfilment import FulfilmentRisk, Hypothetical, assess_fulfilment
from ..domain.impact import ImpactAssessment, assess_inventory_impact
from ..domain.inventory import record_consumption
from ..domain import invoicing
from ..domain import orders as orders_service
from ..domain import procurement
from ..domain.events import BusinessEvent, record as record_event
from ..domain.units import normalize_quantity
from ..storage.state import IST
from ..monitoring.checks import check_due_commitments, create_purchase_watch
from .format import clock_time, counted, day_name, due_phrase, ingredient_name, join_list, product_name, qty
from .situation import render, situation

if TYPE_CHECKING:
    from ..deps import Services


class ToolResult(BaseModel):
    ok: bool = True
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)
    source_refs: list[str] = Field(default_factory=list)
    error: str | None = None


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[["Services", Any], ToolResult]
    writes: bool = False


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, args_model: type[BaseModel], writes: bool = False):
    def register(fn: Callable[["Services", Any], ToolResult]):
        REGISTRY[name] = Tool(name, description, args_model, fn, writes)
        return fn
    return register


def execute(svc: "Services", name: str, raw_args: dict[str, Any] | None) -> ToolResult:
    """Validate and run a tool. Never raises for user/model errors: returns ok=False instead."""
    spec = REGISTRY.get(name)
    if spec is None:
        return ToolResult(ok=False, summary=f"Unknown tool '{name}'", error="unknown_tool")
    try:
        args = spec.args_model.model_validate(raw_args or {})
        return spec.handler(svc, args)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        return ToolResult(ok=False, summary=f"Invalid arguments: {problems}", error="invalid_arguments")
    except NeedsClarification as exc:
        return ToolResult(ok=False, summary="Ask the owner: " + str(exc), error="needs_clarification")
    except BusinessDataError as exc:
        return ToolResult(ok=False, summary=str(exc), error="business_rule")


def declarations() -> list[dict[str, Any]]:
    """Provider-neutral function declarations (JSON Schema parameters)."""
    return [
        {"name": t.name, "description": t.description, "parameters": t.args_model.model_json_schema(), "writes": t.writes}
        for t in REGISTRY.values()
    ]


# ---- shared argument helpers --------------------------------------------------------
DateText = str | None
DATE_HELP = "YYYY-MM-DD, or 'today' / 'tomorrow'. Defaults depend on the tool."


def resolve_date(svc: "Services", value: str | None, default_offset_days: int = 0) -> date:
    today = svc.clock.today()
    if value is None or not value.strip():
        return today + timedelta(days=default_offset_days)
    text = value.strip().lower()
    if text in ("today", "aaj"):
        return today
    if text in ("tomorrow", "kal"):
        return today + timedelta(days=1)
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise BusinessDataError(f"Could not understand the date '{value}'. Use YYYY-MM-DD.") from exc


UNIT_HELP = ("Unit the owner used: g, kg, ml, l/litre, pieces (or the item's name, e.g. eggs), or a pack word "
             "like tray. Packs without a configured size make the tool ask instead of guessing.")


def require_ingredient(svc: "Services", ingredient_id: str):
    """By id or by a known alias ('makhan' -> butter, 'anda' -> eggs)."""
    key = ingredient_id.strip().lower()
    ingredient = svc.repo.get_ingredient(key) or svc.repo.get_ingredient(svc.repo.resolve_alias("item", key) or "")
    if ingredient is None:
        known = ", ".join(i.id for i in svc.repo.list_ingredients())
        raise BusinessDataError(f"Unknown ingredient '{ingredient_id}'. Known: {known}")
    return ingredient


def require_product(svc: "Services", product_id: str):
    key = product_id.strip().lower()
    product = svc.repo.get_product(key) or svc.repo.get_product(svc.repo.resolve_alias("product", key) or "")
    if product is None:
        known = ", ".join(p.id for p in svc.repo.list_products())
        raise BusinessDataError(f"Unknown product '{product_id}'. Known: {known}")
    return product


def pack_phrase(repo, item_id: str, size: int) -> str:
    """'500 g packs', but 'packs of 30 eggs' for counted items (never '30 eggs packs')."""
    amount = qty(repo, item_id, size)
    item = repo.get_ingredient(item_id)
    return f"packs of {amount}" if item and item.base_unit == "piece" else f"{amount} packs"


def item_amount(repo, item_id: str, amount: int) -> str:
    """'3 kg butter', but '180 eggs' (a counted amount already names the item)."""
    item = repo.get_ingredient(item_id)
    text = qty(repo, item_id, amount)
    return text if item and item.base_unit == "piece" else f"{text} {ingredient_name(repo, item_id)}"


def deliveries_phrase(svc: "Services", purchases: list[Any]) -> str:
    """"Lakshmi Dairy's 1 kg butter delivery due 6:00 PM today (not yet received)"."""
    repo, today = svc.repo, svc.clock.today()
    return join_list([
        f"{p.supplier_name}'s {item_amount(repo, p.ingredient_id, p.outstanding_g)} "
        f"delivery due {clock_time(p.expected_at)} {day_name(p.expected_at.date(), today)} (not yet received)"
        for p in purchases
    ])


def shortfall_summary(svc: "Services", target: date, risk: FulfilmentRisk | None = None) -> tuple[str, str]:
    """(urgent line for today's orders, the rest): every ingredient against today's unmade orders plus the
    next day's demand; only short items are named."""
    repo = svc.repo
    check = risk or assess_fulfilment(repo, svc.clock.today(), target)
    if not check.demand and not check.today_orders:
        return "", ""
    day = day_name(target, svc.clock.today())
    scope = f"today's orders and {day}'s demand" if check.today_orders else f"{day}'s demand"
    if not check.shortfalls:
        return "", (f"Every ingredient covers today's orders and {day}'s demand." if check.today_orders
                    else f"Every ingredient covers the demand for {day}.")
    urgent_line = ""
    urgent = [s for s in check.shortfalls if s.short_today]
    if urgent:
        urgent_line = "URGENT: not enough for today's orders still to be made: " + join_list([
            f"{ingredient_name(repo, s.ingredient_id)} {qty(repo, s.ingredient_id, s.short_today)} short"
            for s in urgent]) + "."
    lines: list[str] = []
    lines.append(f"Short for {scope}: " + join_list([
        f"{ingredient_name(repo, s.ingredient_id)} ({qty(repo, s.ingredient_id, s.short)} short: needs "
        f"{qty(repo, s.ingredient_id, s.required)}"
        + (f", {qty(repo, s.ingredient_id, s.required_today)} of it for today's orders" if s.required_today else "")
        + f", has {qty(repo, s.ingredient_id, s.on_hand)})"
        for s in check.shortfalls
    ]) + ". Every other ingredient is enough.")
    for s in check.shortfalls:
        item = ingredient_name(repo, s.ingredient_id)
        if not s.pending_purchases:
            lines.append(f"No {item} delivery is expected.")
            continue
        covered = (f"{item} is covered" if s.short_if_pending_arrives == 0
                   else f"{item} is still {qty(repo, s.ingredient_id, s.short_if_pending_arrives)} short")
        verb = "arrive" if len(s.pending_purchases) > 1 else "arrives"
        lines.append(f"If {deliveries_phrase(svc, s.pending_purchases)} {verb}, {covered}.")
    if any(s.pending for s in check.shortfalls):
        lines.append("With the expected deliveries in, you can make " + join_list([
            f"{n} {product_name(repo, pid, plural=True)}" for pid, n in check.capacity_if_pending_arrives.items()
        ]) + ".")
    return urgent_line, " ".join(lines)


def impact_summary(svc: "Services", assessment: ImpactAssessment, include_stock: bool = True) -> str:
    """Booked / typical / can make for the products that use the item, then the ingredient shortfalls."""
    repo = svc.repo
    item = ingredient_name(repo, assessment.ingredient_id)
    urgent, shortfalls = shortfall_summary(svc, assessment.target_date)
    lines = [f"{item.capitalize()} stock is {qty(repo, assessment.ingredient_id, assessment.stock)}."] if include_stock else []
    lines.append(urgent)  # today's orders come before tomorrow
    for p in assessment.products:
        name_pl = product_name(repo, p.product_id, plural=True)
        lines.append(
            f"Over the past {p.baseline.weeks_found} {p.baseline.weekday}s, total {product_name(repo, p.product_id)} "
            f"sales averaged {p.baseline_units}; you can make {p.capacity_now} now."
        )
        if not p.booked_covered:
            lines.append(
                f"URGENT: only {p.capacity_now} of the {p.booked_units} booked {name_pl} can be made "
                f"({p.booked_shortfall} short), and about {p.gap_now} short of typical demand."
            )
        elif p.gap_now > 0:
            lines.append(
                f"The {p.booked_units} booked {name_pl} are covered, but if demand follows the usual pattern "
                f"you could be about {p.gap_now} {name_pl} short."
            )
        else:
            lines.append(f"That covers the {p.booked_units} booked and typical demand.")
    lines.append(shortfalls)
    return " ".join(line for line in lines if line)


def impact_refs(assessment: ImpactAssessment) -> list[str]:
    refs = [f"inventory_items:{assessment.ingredient_id}"]
    for p in assessment.products:
        refs += [f"product_requirements:{p.product_id}", f"sales_history:{p.product_id}@{p.baseline.weekday}x{p.baseline.weeks_found}",
                 f"orders:{p.product_id}@{p.target_date.isoformat()}"]
    refs += [f"purchases:{po.id}" for po in assessment.pending_purchases]
    return refs


# ---- read tools -----------------------------------------------------------------------
class BriefingArgs(BaseModel):
    date: DateText = Field(None, description="Briefing day. " + DATE_HELP + " Default today.")


@tool("get_business_briefing", "Today's confirmed orders, tomorrow's bookings, stock, incoming purchases and any risk.", BriefingArgs)
def get_business_briefing(svc: "Services", args: BriefingArgs) -> ToolResult:
    repo = svc.repo
    day = resolve_date(svc, args.date)
    b = build_briefing(repo, day)
    today_word = day_name(day, svc.clock.today())
    parts = []
    if b.today_orders:
        # A busy day reads out only what is still to hand over; completed orders are a count.
        listed = b.today_orders if len(b.today_orders) <= BRIEF_ALL else [o for o in b.today_orders
                                                                           if o.status != "fulfilled"]
        # Name each customer: two orders of the same size must not read like a repetition.
        items = join_list([f"{counted(repo, o.product_id, o.quantity)} for {o.customer}"
                           + ("" if o.status == "confirmed" else f" ({STATUS_WORDS.get(o.status, o.status)})")
                           for o in listed])
        status = join_list([f"{n} {STATUS_WORDS.get(k, k)}" for k, n in b.today_status.items()])
        lead = "" if listed is b.today_orders else "Still to hand over: "
        text = (lead + items) if lead else (items[0].upper() + items[1:])
        parts.append(f"You have {len(b.today_orders)} orders {today_word}: {status}." + (f" {text}." if listed else ""))
        per_product: dict[str, int] = {}
        for o in listed:
            per_product[o.product_id] = per_product.get(o.product_id, 0) + o.quantity
        repeated = [pid for pid in per_product if sum(1 for o in listed if o.product_id == pid) > 1]
        if repeated:
            parts.append("In total: " + join_list([counted(repo, pid, per_product[pid]) for pid in repeated]) + ".")
    else:
        parts.append(f"No orders {today_word}.")
    if b.tomorrow_booked:
        booked = join_list([counted(repo, pid, n) for pid, n in b.tomorrow_booked.items()])
        parts.append(f"{day_name(day + timedelta(days=1), svc.clock.today()).capitalize()}, {booked} are booked.")
    # Owner's rule (11 Dec, revised 12 Dec): customer orders only, plus ONE offer sentence when a real
    # shortfall exists. Never stock levels or reorder warnings.
    refs = [f"orders:{o.id}" for o in b.today_orders]
    if day == svc.clock.today() and (line := shortfall_line(svc)):
        parts.append(line)
        refs.append("inventory_items:*")
    return ToolResult(summary=" ".join(parts), data=b.model_dump(mode="json"), source_refs=refs)


class InventoryArgs(BaseModel):
    item_id: str = Field(..., description="Ingredient id, e.g. butter, flour, sugar, eggs, milk, chocolate")


@tool("get_inventory", "Current on-hand stock for one ingredient (pending purchases excluded).", InventoryArgs)
def get_inventory(svc: "Services", args: InventoryArgs) -> ToolResult:
    ing = require_ingredient(svc, args.item_id)
    return ToolResult(
        summary=f"{ing.name} on hand: {qty(svc.repo, ing.id, ing.on_hand)} (updated {ing.updated_at.isoformat()}).",
        data=ing.model_dump(mode="json"),
        source_refs=[f"inventory_items:{ing.id}"],
    )


class RecipeArgs(BaseModel):
    product_id: str = Field(..., description="Product id from the PRODUCTS list in the instructions, e.g. cupcake")
    units: int = Field(..., ge=0, le=10000, description="Number of units to make")


@tool("get_recipe_requirements", "Exact ingredient amounts (each in its own unit) required to make a number of units of a product.", RecipeArgs)
def get_recipe_requirements(svc: "Services", args: RecipeArgs) -> ToolResult:
    product = require_product(svc, args.product_id)
    needs = ingredient_requirements(svc.repo, product.id, args.units)
    text = join_list([f"{qty(svc.repo, i, amount)} {ingredient_name(svc.repo, i)}"
                      if svc.repo.get_ingredient(i).base_unit != "piece" else qty(svc.repo, i, amount)  # type: ignore[union-attr]
                      for i, amount in needs.items()])
    return ToolResult(
        summary=f"{counted(svc.repo, product.id, args.units)} need {text}.",
        data={"product_id": product.id, "units": args.units,
              "requirements": {i: plain_number(a) for i, a in needs.items()},
              "units_by_ingredient": {i: svc.repo.get_ingredient(i).base_unit for i in needs}},  # type: ignore[union-attr]
        source_refs=[f"product_requirements:{product.id}"],
    )


class HistoryArgs(BaseModel):
    product_id: str = Field(..., description="Product id, e.g. cupcake")
    weekday: Literal["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"] | None = Field(
        None, description="Weekday to average. Default: tomorrow's weekday."
    )
    weeks: int = Field(8, ge=1, le=26, description="How many past same-weekdays to use")


@tool("get_historical_sales", "Completed total sales on past same weekdays (includes walk-ins and pre-orders).", HistoryArgs)
def get_historical_sales(svc: "Services", args: HistoryArgs) -> ToolResult:
    product = require_product(svc, args.product_id)
    today = svc.clock.today()
    target = today + timedelta(days=1)
    if args.weekday:
        names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        offset = (names.index(args.weekday) - today.weekday()) % 7 or 7
        target = today + timedelta(days=offset)
    base = weekday_baseline(svc.repo, product.id, target, args.weeks)
    values = ", ".join(str(r.quantity) for r in sorted(base.samples, key=lambda r: r.date))
    return ToolResult(
        summary=(
            f"Last {base.weeks_found} {base.weekday}s of {product_name(svc.repo, product.id)} sales: {values}. "
            f"Average {base.mean_units:g}. These totals already include walk-ins and pre-orders."
        ),
        data=base.model_dump(mode="json"),
        source_refs=[f"sales_history:{product.id}@{base.weekday}x{base.weeks_found}"],
    )


class CapacityArgs(BaseModel):
    product_id: str = Field(..., description="Product id, e.g. cupcake")


@tool("calculate_production_capacity", "Maximum units makeable from current stock; names the limiting ingredient.", CapacityArgs)
def calculate_production_capacity(svc: "Services", args: CapacityArgs) -> ToolResult:
    product = require_product(svc, args.product_id)
    cap = production_capacity(svc.repo, product.id)
    return ToolResult(
        summary=f"You can make {counted(svc.repo, product.id, cap.units)} with current stock; "
                f"{ingredient_name(svc.repo, cap.binding_ingredient)} is the limit.",
        data=cap.model_dump(mode="json"),
        source_refs=[f"product_requirements:{product.id}"] + [f"inventory_items:{c.ingredient_id}" for c in cap.ingredients],
    )


class PendingPurchasesArgs(BaseModel):
    ingredient_id: str | None = Field(None, description="Filter by ingredient id; omit for all open purchases")


@tool("get_pending_purchases", "Open purchase orders not yet fully received, with promised delivery time.", PendingPurchasesArgs)
def get_pending_purchases(svc: "Services", args: PendingPurchasesArgs) -> ToolResult:
    ingredient_id = require_ingredient(svc, args.ingredient_id).id if args.ingredient_id else None
    pos = svc.repo.list_purchases(ingredient_id=ingredient_id, open_only=True)
    if not pos:
        return ToolResult(summary="No open purchases.", data={"purchases": []})
    text = " ".join(
        f"{p.id}: {qty(svc.repo, p.ingredient_id, p.outstanding_g)} {ingredient_name(svc.repo, p.ingredient_id)} from {p.supplier_name}, "
        f"expected {clock_time(p.expected_at)} {day_name(p.expected_at.date(), svc.clock.today())} ({p.status})."
        for p in pos
    )
    return ToolResult(
        summary=text + " Pending purchases are not counted as stock until received.",
        data={"purchases": [p.model_dump(mode="json") for p in pos]},
        source_refs=[f"purchases:{p.id}" for p in pos],
    )


class ImpactArgs(BaseModel):
    ingredient_id: str = Field(..., description="Ingredient id, e.g. butter")
    date: DateText = Field(None, description="Day to assess. " + DATE_HELP + " Default tomorrow.")


@tool("assess_inventory_impact", "Typical demand vs current capacity for products using an ingredient, with pending-delivery contingency.", ImpactArgs)
def assess_inventory_impact_tool(svc: "Services", args: ImpactArgs) -> ToolResult:
    ing = require_ingredient(svc, args.ingredient_id)
    target = resolve_date(svc, args.date, default_offset_days=1)
    assessment = assess_inventory_impact(svc.repo, ing.id, target)
    risk = assess_fulfilment(svc.repo, svc.clock.today(), max(target, svc.clock.today() + timedelta(days=1)))
    return ToolResult(
        summary=risk_summary(svc, risk, lead=f"{ingredient_name(svc.repo, ing.id).capitalize()} stock is "
                                              f"{qty(svc.repo, ing.id, ing.on_hand)}."),
        data=assessment.model_dump(mode="json") | {"at_risk": assessment.at_risk},
        source_refs=impact_refs(assessment),
    )


# ---- write tools (propose -> confirm) ------------------------------------------------
class ProposeConsumptionArgs(BaseModel):
    ingredient_id: str = Field(..., description="Ingredient id, e.g. butter, eggs, milk")
    quantity: float = Field(..., gt=0, description="Amount used, in `unit`")
    unit: str | None = Field(None, max_length=20, description=UNIT_HELP + " Default: the item's base unit.")
    reason: str = Field("production", max_length=120, description="Short reason, e.g. 'bulk cake order'")


ASK_OWNER = ("Proposed, NOT recorded yet. In the owner's language, read back the item and amount below and "
             "ask them to confirm. Facts:")


def parse_day(svc: "Services", value: str | None, default: date | None = None) -> date:
    """'today' / 'tomorrow' / a weekday name / YYYY-MM-DD -> a date (business clock)."""
    today = svc.clock.today()
    if not value:
        return default or today + timedelta(days=1)
    text = value.strip().lower()
    if text in ("today", "aaj", "ivvala", "indru"):
        return today
    if text in ("tomorrow", "kal", "repu", "naalai"):
        return today + timedelta(days=1)
    names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    if text in names:
        return today + timedelta(days=(names.index(text) - today.weekday()) % 7 or 7)
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        raise BusinessDataError(f"Could not read the date '{value}'. Use today, tomorrow, a weekday or YYYY-MM-DD.")


def fulfilment_summary(svc: "Services", risk: FulfilmentRisk) -> str:
    """Facts for the voice model: demand vs capacity per product, then the ingredient shortfalls."""
    repo = svc.repo
    day = day_name(risk.target_date, svc.clock.today())
    lines: list[str] = []
    if risk.hypothetical:
        lines.append(f"WHAT-IF ONLY ({risk.hypothetical}); nothing was recorded or changed.")
    urgent, shortfalls = shortfall_summary(svc, risk.target_date, risk)
    lines.append(urgent)
    for p in risk.products:
        pl = product_name(repo, p.product_id, plural=True)
        typical = (f"typical {risk.target_date:%A} sales {p.typical} (already include pre-orders)"
                   if p.weeks_found else "no sales history")
        limit = f" (the limit is {ingredient_name(repo, p.binding_ingredient)})" if p.binding_ingredient else ""
        if risk.hypothetical and p.booked != p.booked_actual:
            # Keep the real and the scenario figures apart: the scenario number is NOT already booked.
            line = (f"{day.capitalize()}, {pl}: {p.booked_actual} confirmed now (real). In this scenario {p.booked} "
                    f"would be booked in total (already including the scenario change; do not add it again), "
                    f"{typical}, so scenario demand is {p.demand}. You can make {p.capacity_now} now{limit}")
        else:
            line = (f"{day.capitalize()}, {pl}: {p.booked} confirmed, {typical}, so demand is {p.demand}. "
                    f"You can make {p.capacity_now} now{limit}")
        if p.gap_now == 0:
            line += ", which covers it."
        elif not p.booked_covered:
            whose = "the scenario's booked" if risk.hypothetical else "the confirmed"
            line += f": URGENT, {p.booked - p.capacity_now} of {whose} {pl} cannot be made."
            if p.gap_now > p.booked - p.capacity_now:
                line = line[:-1] + f", {p.gap_now} short of demand in all."
        else:
            line += f": {p.gap_now} short."
        lines.append(line)
    lines.append(shortfalls)
    for product_id in risk.needs_config:
        lines.append(f"No recipe is set up for {product_name(repo, product_id)}, so its ingredient needs are unknown "
                     "and this check leaves it out; ask the owner to add its recipe.")
    return " ".join(line for line in lines if line)


def risk_summary(svc: "Services", risk: FulfilmentRisk, done: str | None = None, lead: str = "") -> str:
    """DONE / SAY FIRST / NEXT STEP / DETAILS, decided by the engine (see agent/situation.py)."""
    s = situation(svc, risk, details=fulfilment_summary(svc, risk))
    if lead:
        s.say_first = f"{lead} {s.say_first}"
    if not risk.hypothetical and s.next_step and "call recommend_purchase" in s.next_step:
        s.next_step += _prepare_draft(svc, risk)
    return render(s, done)


def _prepare_draft(svc: "Services", risk: FulfilmentRisk) -> str:
    """Whenever a backup order is offered, its WhatsApp draft is put on the owner's screen at once, so "the
    message is on your screen" is always true (seen live: Ceevaa said so without ever drafting it)."""
    now = svc.clock.now()
    items = [x.ingredient_id for x in risk.shortfalls
             if x.short_if_pending_arrives or any(p.expected_at <= now for p in x.pending_purchases)]
    if not items:
        return ""
    try:
        result = recommend_purchase(svc, PurchaseArgs(ingredient_id=items[0]))
    except BusinessDataError:
        return ""
    plan = result.data["plan"]["chosen"]
    others = f" For {join_list(items[1:])}, call recommend_purchase." if items[1:] else ""
    return (f" A WhatsApp message to {plan['supplier_name']} for {ingredient_name(svc.repo, items[0])} is already on the "
            f"owner's screen: say so; they send it themselves.{others}")


def tomorrow_risk(svc: "Services") -> FulfilmentRisk:
    return assess_fulfilment(svc.repo, svc.clock.today(), svc.clock.today() + timedelta(days=1))


def shortfall_line(svc: "Services") -> str:
    """Decision 14: one sentence naming a real shortfall (today's or tomorrow's orders or typical demand) and
    offering details; "" when nothing is short. Used by the business update and the session opener."""
    risk = tomorrow_risk(svc)
    if not risk.shortfalls:
        return ""
    items = join_list([f"{ingredient_name(svc.repo, s.ingredient_id)} ({qty(svc.repo, s.ingredient_id, s.short)} "
                       "short)" for s in risk.shortfalls])
    when = "today's orders" if situation(svc, risk).level == "urgent" else f"{day_name(risk.target_date, svc.clock.today())}'s orders"
    return f"One thing: for {when}, {items}. Offer the details; do not give them unless asked."


class SalesOrdersArgs(BaseModel):
    fulfilment_date: str | None = Field(None, description="today, tomorrow, a weekday or YYYY-MM-DD. Default: all open")
    status: Literal["confirmed", "ready", "fulfilled", "cancelled"] | None = Field(None, description="Filter by status")


@tool("get_sales_orders", "Customer orders with their lines, due date and time, status and price.", SalesOrdersArgs)
def get_sales_orders(svc: "Services", args: SalesOrdersArgs) -> ToolResult:
    day = parse_day(svc, args.fulfilment_date) if args.fulfilment_date else None
    orders = svc.repo.list_sales_orders(fulfilment_date=day, status=args.status)
    if day is None and args.status is None:
        orders = [o for o in orders if o.status == "confirmed"]
    if not orders:
        return ToolResult(summary="No matching orders.", data={"orders": []})
    parts = [f"{o.id}: {join_list([counted(svc.repo, line.product_id, line.quantity) for line in o.lines])} for "
             f"{o.customer_name}, due {due_phrase(o.fulfilment_date, o.fulfilment_time, svc.clock.today())}"
             + f" ({STATUS_WORDS.get(o.status, o.status)})"
             for o in orders]
    # Totals per day and product, so a "how many" question is answered from the engine, never added up by the model.
    totals: dict[tuple[date, str], int] = {}
    active = [o for o in orders if o.status != "cancelled"]
    for o in active:
        for line in o.lines:
            totals[(o.fulfilment_date, line.product_id)] = totals.get((o.fulfilment_date, line.product_id), 0) + line.quantity
    by_day: dict[date, list[str]] = {}
    for (d, pid), n in totals.items():  # only products on more than one order need adding up
        if sum(1 for o in active if o.fulfilment_date == d for l in o.lines if l.product_id == pid) > 1:
            by_day.setdefault(d, []).append(counted(svc.repo, pid, n))
    total_text = "; ".join(f"{day_name(d, svc.clock.today())}: {len([o for o in active if o.fulfilment_date == d])} "
                           f"active orders, {join_list(items)} in total" for d, items in by_day.items())
    return ToolResult(summary="; ".join(parts) + "." + (f" Totals: {total_text}." if total_text else ""), data={"orders": [o.model_dump(mode="json") for o in orders]},
                      source_refs=[f"sales_orders:{o.id}" for o in orders])


class ProposeOrderArgs(BaseModel):
    customer: str = Field(..., max_length=80, description="Customer name as the owner said it")
    product_id: str = Field(..., description="Product id or name, e.g. cupcake")
    quantity: int = Field(..., gt=0, le=10000)
    fulfilment_date: str = Field(..., description="today, tomorrow, a weekday or YYYY-MM-DD")
    fulfilment_time: str | None = Field(None, max_length=10, description="HH:MM, 24-hour, if given")
    notes: str | None = Field(None, max_length=200)


@tool("propose_sales_order",
      "Step 1 of adding a customer order. Returns a pending_action_id; confirm only after the owner says yes.",
      ProposeOrderArgs, writes=True)
def propose_sales_order(svc: "Services", args: ProposeOrderArgs) -> ToolResult:
    product = require_product(svc, args.product_id)
    payload = orders_service.propose_create(
        svc.repo, svc.clock.today(), args.customer, product.id, args.quantity,
        parse_day(svc, args.fulfilment_date), args.fulfilment_time, notes=args.notes)
    due = day_name(date.fromisoformat(payload["fulfilment_date"]), svc.clock.today())
    what = counted(svc.repo, product.id, args.quantity)
    readback = f"Add an order: {what} for {payload['customer_name']}, due {due}?"
    action = svc.actions.propose("create_order", payload, readback)
    facts = [f"Customer: {payload['customer_name']}" + (" (new customer)" if payload["new_customer"] else ""),
             f"Order: {what}", f"Due: {due_phrase(date.fromisoformat(payload['fulfilment_date']), args.fulfilment_time, svc.clock.today())}"]
    if payload["possible_duplicate"]:
        facts.append(f"WARNING: {payload['possible_duplicate']} already has the same order; ask if this is a repeat")
    return ToolResult(summary=f"{ASK_OWNER} " + ". ".join(facts) + ".",
                      data={"pending_action_id": action.id, "readback": readback, "kind": "create_order",
                            "expires_at": action.expires_at.isoformat()} | payload)


class ProposeOrderUpdateArgs(BaseModel):
    order_id: str = Field(..., description="Order id, e.g. SO-SUN-001")
    product_id: str | None = Field(None, description="The right product, when the order has the wrong one (e.g. "
                                   "the owner says it is cupcakes, not cake). Never cancel and re-add for this")
    quantity: int | None = Field(None, gt=0, le=10000, description="New total quantity")
    fulfilment_date: str | None = Field(None, description="New due date: today, tomorrow, a weekday or YYYY-MM-DD")
    fulfilment_time: str | None = Field(None, max_length=10, description="New due time, HH:MM")


@tool("propose_order_update",
      "Step 1 of changing a confirmed order's quantity, date or time. Confirm only after the owner says yes.",
      ProposeOrderUpdateArgs, writes=True)
def propose_order_update(svc: "Services", args: ProposeOrderUpdateArgs) -> ToolResult:
    payload = orders_service.propose_update(
        svc.repo, svc.clock.today(), args.order_id, args.quantity,
        parse_day(svc, args.fulfilment_date) if args.fulfilment_date else None, args.fulfilment_time,
        product_id=args.product_id)
    changes = []
    if payload["new_product_id"]:
        units = payload["quantity"] or payload["old_quantity"]
        changes.append(f"{counted(svc.repo, payload['product_id'], payload['old_quantity'])} to "
                       f"{counted(svc.repo, payload['new_product_id'], units)}")
    if payload["quantity"] is not None and not payload["new_product_id"]:
        changes.append(f"quantity {payload['old_quantity']} to {payload['quantity']}")
    if payload["fulfilment_date"]:
        changes.append(f"due date to {day_name(date.fromisoformat(payload['fulfilment_date']), svc.clock.today())}")
    if payload["fulfilment_time"]:
        changes.append(f"due time to {payload['fulfilment_time']}")
    readback = f"Change {payload['order_id']} ({payload['customer_name']}): {join_list(changes)}?"
    action = svc.actions.propose("update_order", payload, readback)
    return ToolResult(summary=f"{ASK_OWNER} Order {payload['order_id']} for {payload['customer_name']}. "
                              f"Change: {join_list(changes)}.",
                      data={"pending_action_id": action.id, "readback": readback, "kind": "update_order",
                            "expires_at": action.expires_at.isoformat()} | payload)


class ProposeOrderCancelArgs(BaseModel):
    order_id: str = Field(..., description="Order id, e.g. SO-SUN-001")


@tool("propose_order_cancellation",
      "Step 1 of cancelling a confirmed order. Stock already used is not given back. Confirm only after a yes.",
      ProposeOrderCancelArgs, writes=True)
def propose_order_cancellation(svc: "Services", args: ProposeOrderCancelArgs) -> ToolResult:
    payload = orders_service.propose_cancel(svc.repo, args.order_id)
    what = join_list([counted(svc.repo, line["product_id"], line["quantity"]) for line in payload["lines"]])
    readback = f"Cancel {payload['order_id']}: {what} for {payload['customer_name']}?"
    action = svc.actions.propose("cancel_order", payload, readback)
    return ToolResult(summary=f"{ASK_OWNER} Cancel order {payload['order_id']}: {what} for {payload['customer_name']}.",
                      data={"pending_action_id": action.id, "readback": readback, "kind": "cancel_order",
                            "expires_at": action.expires_at.isoformat()} | payload)


class FulfilmentArgs(BaseModel):
    fulfilment_date: str | None = Field(None, description="Day to check: tomorrow (default), today, a weekday or YYYY-MM-DD")
    what_if_order_id: str | None = Field(None, description="What-if: an existing order whose quantity changes")
    what_if_order_quantity: int | None = Field(None, gt=0, le=10000, description="What-if: that order's new quantity")
    what_if_product_id: str | None = Field(None, description="What-if: a new order for this product")
    what_if_extra_quantity: int | None = Field(None, gt=0, le=10000, description="What-if: units of that new order")
    what_if_ingredient_id: str | None = Field(None, description="What-if: an ingredient used")
    what_if_used_quantity: float | None = Field(None, gt=0, description="What-if: amount of that ingredient used")
    what_if_use_all: bool | None = Field(None, description="What-if: ALL of that ingredient's stock is used "
                                                           "(\"what if all the eggs are used\"); no amount needed")
    what_if_unit: str | None = Field(None, max_length=20, description=UNIT_HELP)


# The last fulfilment check per conversation, so "explain that" right after a what-if explains the what-if.
# Kept on the services object (one per database), never shared across sessions or tests.
def _last_checks(svc: "Services") -> dict[str | None, FulfilmentArgs]:
    return svc.__dict__.setdefault("_last_fulfilment_checks", {})


_WHAT_IF_FIELDS = ("what_if_order_id", "what_if_order_quantity", "what_if_product_id", "what_if_extra_quantity",
                   "what_if_ingredient_id", "what_if_used_quantity", "what_if_use_all", "what_if_unit")


def _is_what_if(args: FulfilmentArgs) -> bool:
    return any(getattr(args, f) for f in _WHAT_IF_FIELDS)


def _conversation() -> str | None:
    from ..storage.actions import current_conversation
    return current_conversation.get()


@tool("assess_fulfilment_risk",
      "Can every order and typical demand for a day be made? Checks all ingredients across all products, "
      "today's unmade orders first. With what_if_* fields it answers a hypothetical WITHOUT changing anything: "
      "an order at another quantity, a new order, or an ingredient used (an amount, or all of it).",
      FulfilmentArgs)
def assess_fulfilment_risk(svc: "Services", args: FulfilmentArgs) -> ToolResult:
    _last_checks(svc)[_conversation()] = args
    risk, target = _risk_for(svc, args)
    refs = ["inventory_items:*", "product_requirements:*", f"sales_orders@{target.isoformat()}", "sales_history:*"]
    before = svc.supplier_draft
    summary = risk_summary(svc, risk)
    return ToolResult(summary=summary, data=risk.model_dump(mode="json") | {"at_risk": risk.at_risk,
                                                                          "refresh_screen": svc.supplier_draft is not before},
                      source_refs=refs)


@tool("explain_calculation",
      "Use WHENEVER the owner asks how a number was worked out ('kaise', 'how', 'why only 68', 'calculation "
      "samjhao', 'where did that come from'). Pass the same day and what_if_* fields as the question it explains. "
      "Returns the engine's own working: how many can be made and the limiting ingredient, and what each short "
      "item needs. Never explain a calculation from memory.",
      FulfilmentArgs)
def explain_calculation(svc: "Services", args: FulfilmentArgs) -> ToolResult:
    from .situation import how_lines

    previous = _last_checks(svc).get(_conversation())
    if not _is_what_if(args) and args.fulfilment_date is None and previous is not None and _is_what_if(previous):
        args = previous  # "explain that" right after a what-if: the scenario just discussed, not the real day
    risk, target = _risk_for(svc, args)
    how = how_lines(svc, risk)
    head = f"WHAT-IF ONLY ({risk.hypothetical}); nothing was recorded. " if risk.hypothetical else ""
    if not how:
        how = (f"Nothing is short for {day_name(target, svc.clock.today())}: every booked order and a typical "
               f"{target:%A} can be made, so there is no shortage to explain.")
    refs = ["inventory_items:*", "product_requirements:*", f"sales_orders@{target.isoformat()}", "sales_history:*"]
    return ToolResult(
        summary=(f"{head}Explain step by step, starting with the number the owner asked about; these are the engine's "
                 f"own figures. HOW (only when asked to explain a number; use these figures, never work one out): {how}"),
        data={"target_date": target.isoformat(), "hypothetical": risk.hypothetical}, source_refs=refs)


def _risk_for(svc: "Services", args: FulfilmentArgs):
    """The fulfilment check for a day, with the what-if applied in memory (shared by the check and its working)."""
    target = parse_day(svc, args.fulfilment_date)
    what_if: Hypothetical | None = None
    labels: list[str] = []
    patch = Hypothetical(label="")
    if args.what_if_order_id and args.what_if_order_quantity:
        order = svc.repo.get_sales_order(args.what_if_order_id.strip().upper())
        if order is None:
            raise BusinessDataError(f"Unknown order '{args.what_if_order_id}'")
        patch.order_quantity[order.id] = args.what_if_order_quantity
        labels.append(f"{order.id} at {args.what_if_order_quantity} instead of {order.lines[0].quantity}")
    if args.what_if_product_id and args.what_if_extra_quantity:
        product = require_product(svc, args.what_if_product_id)
        patch.extra_demand[product.id] = args.what_if_extra_quantity
        labels.append(f"a new order of {counted(svc.repo, product.id, args.what_if_extra_quantity)}")
    if args.what_if_ingredient_id and (args.what_if_used_quantity or args.what_if_use_all):
        item = require_ingredient(svc, args.what_if_ingredient_id)
        used = (item.on_hand if args.what_if_use_all
                else normalize_quantity(svc.repo, item, args.what_if_used_quantity, args.what_if_unit))
        patch.stock_delta[item.id] = -used
        labels.append(f"{qty(svc.repo, item.id, used)}" + ("" if item.base_unit == "piece"
                      else f" of {ingredient_name(svc.repo, item.id)}") + " used")
    if labels:
        what_if = patch.model_copy(update={"label": join_list(labels)})
    return assess_fulfilment(svc.repo, svc.clock.today(), target, what_if), target


class TrendArgs(BaseModel):
    product_id: str = Field(..., description="Product id, e.g. cupcake")
    days: int = Field(10, ge=2, le=60, description="How many recent days")


@tool("get_recent_sales_trend", "Daily total sales over the last N days, with the average.", TrendArgs)
def get_recent_sales_trend(svc: "Services", args: TrendArgs) -> ToolResult:
    product = require_product(svc, args.product_id)
    today = svc.clock.today()
    start = today - timedelta(days=args.days)
    records = sorted((r for r in svc.repo.list_sales(product.id, before=today) if r.date >= start), key=lambda r: r.date)
    if not records:
        return ToolResult(summary=f"No {product_name(svc.repo, product.id)} sales recorded in the last {args.days} days.")
    mean = sum(r.quantity for r in records) / len(records)
    values = ", ".join(f"{r.date:%A %d %b} {r.quantity}" for r in records)
    return ToolResult(
        summary=(f"{product_name(svc.repo, product.id).capitalize()} sales over the last {len(records)} days: {values}. "
                 f"Average {mean:g} a day."),
        data={"product_id": product.id, "days": [r.model_dump(mode="json") for r in records], "mean": mean},
        source_refs=[f"sales_history:{product.id}@last{len(records)}d"],
    )


@tool(
    "propose_inventory_consumption",
    "Step 1 of recording stock used. Returns a pending_action_id and a read-back sentence. Nothing changes until "
    "the owner explicitly says yes and confirm_pending_action is called.",
    ProposeConsumptionArgs,
    writes=True,
)
def propose_inventory_consumption(svc: "Services", args: ProposeConsumptionArgs) -> ToolResult:
    ing = require_ingredient(svc, args.ingredient_id)
    amount = normalize_quantity(svc.repo, ing, args.quantity, args.unit)
    q = lambda value: qty(svc.repo, ing.id, value)  # noqa: E731
    what = q(amount) if ing.base_unit == "piece" else f"{q(amount)} of {ing.name.lower()}"
    if amount > ing.on_hand:
        raise BusinessDataError(f"Only {q(ing.on_hand)} of {ing.name.lower()} is in stock; cannot record {q(amount)} used.")
    readback = (
        f"Record {what} used for {args.reason}? "
        f"Stock would go from {q(ing.on_hand)} to {q(ing.on_hand - amount)}."
    )
    action = svc.actions.propose(
        "consume_inventory", {"ingredient_id": ing.id, "amount": amount, "reason": args.reason}, readback
    )
    return ToolResult(
        # Facts plus an instruction, not a ready-made English question the voice model would read out.
        summary=(f"{ASK_OWNER} Item: {ing.name.lower()}. Used: {q(amount)}. Reason: {args.reason}. "
                 f"Stock would go from {q(ing.on_hand)} to {q(ing.on_hand - amount)}."),
        data={"pending_action_id": action.id, "readback": readback, "expires_at": action.expires_at.isoformat(),
              "kind": "consume_inventory", "ingredient_id": ing.id, "amount": amount, "base_unit": ing.base_unit,
              "reason": args.reason, "stock_before": ing.on_hand, "stock_after": ing.on_hand - amount},
        source_refs=[f"inventory_items:{ing.id}"],
    )


class ProposeReceiptArgs(BaseModel):
    purchase_id: str = Field(..., description="Purchase order id, e.g. PO-501")
    quantity: float | None = Field(None, gt=0, description="Amount received; omit for the full outstanding amount")
    unit: str | None = Field(None, max_length=20, description=UNIT_HELP + " Default: the item's base unit.")


@tool(
    "propose_purchase_receipt",
    "Step 1 of recording a supplier delivery. Returns a pending_action_id; confirm only after the owner says yes.",
    ProposeReceiptArgs,
    writes=True,
)
def propose_purchase_receipt(svc: "Services", args: ProposeReceiptArgs) -> ToolResult:
    po = svc.repo.get_purchase(args.purchase_id.strip().upper())
    if po is None:
        raise BusinessDataError(f"Unknown purchase '{args.purchase_id}'")
    if po.outstanding_g == 0:
        raise BusinessDataError(f"{po.id} is already fully received")
    item = require_ingredient(svc, po.ingredient_id)
    amount = normalize_quantity(svc.repo, item, args.quantity, args.unit) if args.quantity else po.outstanding_g
    q = lambda value: qty(svc.repo, item.id, value)  # noqa: E731
    if amount > po.outstanding_g:
        raise BusinessDataError(f"Only {q(po.outstanding_g)} is outstanding on {po.id}")
    readback = f"Record {q(amount)} of {item.name.lower()} received from {po.supplier_name} ({po.id})?"
    action = svc.actions.propose("record_receipt", {"purchase_id": po.id, "amount": amount}, readback)
    return ToolResult(
        summary=(f"{ASK_OWNER} Delivery received from {po.supplier_name} ({po.id}). Item: {item.name.lower()}. "
                 f"Amount: {q(amount)}."),
        data={"pending_action_id": action.id, "readback": readback, "expires_at": action.expires_at.isoformat(),
              "kind": "record_receipt", "purchase_id": po.id, "supplier_name": po.supplier_name,
              "ingredient_id": po.ingredient_id, "amount": amount, "base_unit": item.base_unit},
        source_refs=[f"purchases:{po.id}"],
    )


def money(value: Any) -> str:
    """Decimal or string rupees -> '₹8,000' / '₹250.50'; None -> 'price unknown'."""
    if value is None:
        return "price unknown"
    amount = Decimal(str(value))
    return f"₹{amount.quantize(Decimal(1)) if amount == amount.to_integral() else amount.quantize(Decimal('0.01')):,}"


def require_supplier(svc: "Services", name: str) -> str:
    key = name.strip().lower()
    for supplier in svc.repo.list_suppliers():
        if key in (supplier.id, supplier.name.lower()) or key in supplier.name.lower():
            return supplier.id
    raise BusinessDataError(f"Unknown supplier '{name}'")


def at_time(day: date, hhmm: str) -> datetime:
    try:
        hour, minute = (int(part) for part in hhmm.strip().split(":"))
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST)
    except ValueError as exc:
        raise BusinessDataError(f"Time '{hhmm}' should be HH:MM, 24-hour") from exc


SUPPLIER_PACK_WORDS = {"pack", "packet", "pkt", "packe"}


class PurchaseArgs(BaseModel):
    ingredient_id: str = Field(..., description="Item to buy, e.g. butter")
    quantity: float | None = Field(None, gt=0, description="Only if the owner names an amount; otherwise the "
                                   "shortfall left after open purchase orders is bought, in whole supplier packs")
    unit: str | None = Field(None, description="Unit of quantity: g, kg, ml, l, eggs, or pack (= the supplier's pack)")
    supplier: str | None = Field(None, description="Only if the owner names a supplier; else the best-fitting one")
    for_day: str | None = Field(None, description="Day whose demand it is for: tomorrow (default), a weekday or YYYY-MM-DD")
    expected_date: str | None = Field(None, description="Delivery day the supplier promised, if said")
    expected_time: str | None = Field(None, max_length=10, description="Delivery time HH:MM the supplier promised, if said")


def _purchase_plan(svc: "Services", args: PurchaseArgs):
    repo, today = svc.repo, svc.clock.today()
    item = require_ingredient(svc, args.ingredient_id)
    target = parse_day(svc, args.for_day, today + timedelta(days=1))
    supplier_id = require_supplier(svc, args.supplier) if args.supplier else None
    if args.quantity and (args.unit or "").strip().lower().rstrip("s") in SUPPLIER_PACK_WORDS:
        # "1 pack" means the SUPPLIER's pack (supplier_items), not a kitchen pack conversion.
        offers = [o for o in repo.list_supplier_items(item.id) if supplier_id in (None, o.supplier_id)]
        if not offers:
            raise BusinessDataError(f"No supplier pack is set up for {item.name.lower()}")
        if supplier_id is None and len({o.pack_size for o in offers}) > 1:
            raise NeedsClarification("Which supplier's pack? " + ", ".join(
                f"{o.supplier_id.replace('_', ' ').title()} {qty(repo, item.id, o.pack_size)}" for o in offers))
        amount = round(args.quantity * offers[0].pack_size)
        supplier_id = supplier_id or offers[0].supplier_id
    else:
        amount = normalize_quantity(repo, item, args.quantity, args.unit) if args.quantity else None
    expected = None
    if args.expected_time or args.expected_date:
        expected = at_time(parse_day(svc, args.expected_date, target if args.expected_time is None else today),
                           args.expected_time or "07:00")
    plan = procurement.plan_purchase(repo, today, target, item.id, svc.clock.now(), supplier_id, amount, expected)
    return item, plan, expected is not None


def _purchase_facts(svc: "Services", item, plan, promised: bool) -> list[str]:
    repo, today = svc.repo, svc.clock.today()
    q = lambda value: qty(repo, item.id, value)  # noqa: E731
    c, name, day = plan.chosen, item.name.lower(), day_name(plan.target_date, today)
    open_pos = [p for p in repo.list_purchases(item.id, open_only=True) if p.id not in plan.overdue_ids]
    late = [p for p in repo.list_purchases(item.id, open_only=True) if p.id in plan.overdue_ids]
    facts = [f"Item: {name}"]
    if late:
        facts.append(f"Not counted: {deliveries_phrase(svc, late)} is past its due time and not received, so this "
                     f"backup does not rely on it; if it still comes, the extra is spare")
    if plan.requested is None:
        facts.append(f"For today's orders and {day}'s demand it needs {q(plan.required)}; on hand {q(plan.on_hand)}"
                     + (f"; still to arrive on open orders {q(plan.outstanding)} ({deliveries_phrase(svc, open_pos)})"
                        if plan.outstanding else "")
                     + f". Short {'even if that arrives' if plan.outstanding else 'by'}: {q(plan.residual)}")
    else:
        facts.append(f"Amount the owner asked for: {q(plan.requested)}")
    pack = f"{c.packs} pack{'s' if c.packs > 1 else ''} of {q(c.pack_size)}"
    facts.append(f"Supplier: {c.supplier_name}, sells {name} in {pack_phrase(repo, item.id, c.pack_size)}, so the order is {pack} = "
                 f"{q(c.quantity)}" + (f" ({q(c.quantity - plan.residual)} spare)"
                                      if plan.requested is None and c.quantity > plan.residual else ""))
    facts.append(f"Price: {money(c.total)}" + (f" ({money(c.price_per_pack)} per pack)" if c.price_per_pack and c.packs > 1
                                                else "" if c.price_per_pack else " (no price set up for this supplier)"))
    if c.terms:
        facts.append(f"Terms: {c.terms}")
    when = f"{clock_time(plan.expected_at)} {day_name(plan.expected_at.date(), today)}"
    facts.append(f"Delivery: {when}" + (" (as the supplier promised)" if promised else
                                        " (needed before baking; the supplier has not promised a time)"))
    others = [o for o in plan.options if o.supplier_id != c.supplier_id]
    if others:
        facts.append("Other option: " + join_list([f"{o.supplier_name} {q(o.quantity)} for {money(o.total)}"
                                                   for o in others]))
    return facts


@tool("recommend_purchase",
      "Should we buy more, how much and from whom? Use it also for 'what should we do about <item>' when it is "
      "short. Works out what is still short after open supplier orders, "
      "in whole supplier packs, and drafts a WhatsApp message for the OWNER to send (shown on screen). "
      "Records nothing and contacts no one.",
      PurchaseArgs)
def recommend_purchase(svc: "Services", args: PurchaseArgs) -> ToolResult:
    item, plan, promised = _purchase_plan(svc, args)
    business = svc.repo.get_setting("business_name", "the bakery") or "the bakery"
    draft = procurement.supplier_message(plan, item.name.lower(), business, svc.clock.today(),
                                         qty(svc.repo, item.id, plan.chosen.quantity))
    svc.supplier_draft = draft | {"item_id": item.id, "quantity": plan.chosen.quantity,
                                  "supplier_id": plan.chosen.supplier_id}
    facts = _purchase_facts(svc, item, plan, promised)
    return ToolResult(
        summary=("Recommendation only; nothing is recorded and Ceevaa does not contact suppliers. Facts: "
                 + ". ".join(facts) + f". A WhatsApp message for {plan.chosen.supplier_name} is on the owner's "
                 "screen to send themselves. Do not offer to order or confirm anything: ask the owner to send it "
                 "(or call) and tell you what the supplier promises; then record it with propose_purchase_order."),
        data={"plan": plan.model_dump(mode="json"), "supplier_message": draft, "refresh_screen": True},
        source_refs=[f"supplier_items:{plan.chosen.supplier_id}:{item.id}"])


@tool("propose_purchase_order",
      "Step 1 of RECORDING an order the owner has placed with a supplier (they called or messaged them). Pass the "
      "delivery time the supplier promised. An order is never stock. Confirm only after a yes.",
      PurchaseArgs, writes=True)
def propose_purchase_order(svc: "Services", args: PurchaseArgs) -> ToolResult:
    repo, today = svc.repo, svc.clock.today()
    item, plan, promised = _purchase_plan(svc, args)
    payload = procurement.proposal_payload(plan, today) | {"promised": promised}
    c = plan.chosen
    when = f"{clock_time(plan.expected_at)} {day_name(plan.expected_at.date(), today)}"
    readback = (f"Record {c.supplier_name}'s order: {qty(repo, item.id, c.quantity)} of {item.name.lower()}, "
                f"{money(c.total)}, due {when}?")
    action = svc.actions.propose("create_purchase_order", payload, readback)
    facts = _purchase_facts(svc, item, plan, promised)
    facts.append("This records the order the owner placed; Ceevaa did not contact the supplier. It is not stock "
                 "until the delivery is received")
    if not promised:
        facts.append("If the owner knows the supplier's promised time, propose again with it")
    return ToolResult(summary=f"{ASK_OWNER} " + ". ".join(facts) + ".",
                      data={"pending_action_id": action.id, "readback": readback, "kind": "create_purchase_order",
                            "expires_at": action.expires_at.isoformat(), "plan": plan.model_dump(mode="json")} | payload,
                      source_refs=[f"supplier_items:{c.supplier_id}:{item.id}"]
                      + [f"purchases:{p.id}" for p in repo.list_purchases(item.id, open_only=True)])


class ProposeInvoiceArgs(BaseModel):
    order_id: str | None = Field(None, description="Order id, e.g. SO-SUN-001, if known")
    customer: str | None = Field(None, max_length=80, description="Customer name, if no order id")


@tool("propose_invoice_draft",
      "Step 1 of a customer invoice: a DRAFT built from an existing order (never sent, never taxed by guess). "
      "One draft per order; an existing one is returned instead. Confirm only after a yes.",
      ProposeInvoiceArgs, writes=True)
def propose_invoice_draft(svc: "Services", args: ProposeInvoiceArgs) -> ToolResult:
    repo = svc.repo
    order = invoicing.resolve_order(repo, args.order_id, args.customer)
    payload = invoicing.propose_invoice(repo, order)
    if "existing_invoice_id" in payload:
        invoice = repo.get_invoice(payload["existing_invoice_id"])
        assert invoice is not None
        return ToolResult(
            summary=(f"{order.id} already has draft invoice {invoice.id} for {invoice.customer_name}, subtotal "
                     f"{money(invoice.subtotal)}. No second invoice was made. Its PDF is ready."),
            data={"invoice": invoice.model_dump(mode="json"), "pdf_url": f"/api/invoices/{invoice.id}/pdf"},
            source_refs=[f"invoices:{invoice.id}", f"sales_orders:{order.id}"])
    lines = join_list([f"{counted(repo, l['product_id'], l['quantity'])} × {money(l['unit_price'])} = {money(l['amount'])}"
                       for l in payload["lines"]])
    readback = f"Make a draft invoice for {order.customer_name} ({order.id}): {money(payload['subtotal'])}?"
    action = svc.actions.propose("create_invoice", payload, readback)
    return ToolResult(
        summary=(f"{ASK_OWNER} Draft invoice for {order.customer_name}, order {order.id}. Lines: {lines}. "
                 f"Subtotal: {money(payload['subtotal'])}. Tax not configured, so no GST is added. It stays a "
                 "draft: not issued and not sent."),
        data={"pending_action_id": action.id, "readback": readback, "kind": "create_invoice",
              "expires_at": action.expires_at.isoformat()} | payload,
        source_refs=[f"sales_orders:{order.id}"])


class InvoicesArgs(BaseModel):
    order_id: str | None = Field(None, description="Only the invoice for this order")


@tool("get_invoices", "Draft invoices made so far, with order, customer and subtotal.", InvoicesArgs)
def get_invoices(svc: "Services", args: InvoicesArgs) -> ToolResult:
    invoices = svc.repo.list_invoices()
    if args.order_id:
        invoices = [i for i in invoices if i.sales_order_id == args.order_id.strip().upper()]
    if not invoices:
        return ToolResult(summary="No invoices yet.", data={"invoices": []})
    text = " ".join(f"{i.id}: {i.customer_name}, order {i.sales_order_id}, {money(i.subtotal)}, {i.status} "
                    f"(tax not configured)." for i in invoices)
    return ToolResult(summary=text, data={"invoices": [i.model_dump(mode="json") for i in invoices]},
                      source_refs=[f"invoices:{i.id}" for i in invoices])


# ---- general read-only questions (M4b): every answer from data, "no data" when we do not hold it ----------------

NO_DATA = "I don't have that data"


class NoArgs(BaseModel):
    pass


@tool("get_all_stock", "Stock on hand of every item, with any open delivery for it.", NoArgs)
def get_all_stock(svc: "Services", args: NoArgs) -> ToolResult:
    open_by_item: dict[str, int] = {}
    for p in svc.repo.list_purchases(open_only=True):
        if p.outstanding_g:
            open_by_item[p.ingredient_id] = open_by_item.get(p.ingredient_id, 0) + p.outstanding_g
    parts = []
    for ing in svc.repo.list_ingredients():
        text = f"{ing.name} {qty(svc.repo, ing.id, ing.on_hand)}"
        if open_by_item.get(ing.id):
            text += f" (plus {qty(svc.repo, ing.id, open_by_item[ing.id])} expected)"
        parts.append(text)
    return ToolResult(summary="On hand now: " + "; ".join(parts) + ".",
                      data={"items": [i.model_dump(mode="json") for i in svc.repo.list_ingredients()],
                            "expected": open_by_item},
                      source_refs=["inventory_items:*", "purchase_orders:open"])


class SalesSummaryArgs(BaseModel):
    product_id: str | None = Field(None, description="Product id; default every product")
    days: int = Field(7, ge=1, le=120, description="How many past days, ending yesterday")


@tool("get_sales_summary",
      "Completed sales and takings (units x current price) over past days. Today's till is not recorded.",
      SalesSummaryArgs)
def get_sales_summary(svc: "Services", args: SalesSummaryArgs) -> ToolResult:
    today = svc.clock.today()
    start = today - timedelta(days=args.days)
    products = [require_product(svc, args.product_id)] if args.product_id else svc.repo.list_products()
    parts, refs, total, priced = [], [], Decimal(0), True
    for product in products:
        rows = [r for r in svc.repo.list_sales(product.id, today) if r.date >= start]
        if not rows:
            continue
        units = sum(r.quantity for r in rows)
        line = f"{counted(svc.repo, product.id, units)} on {len(rows)} day{'s' if len(rows) != 1 else ''}"
        if product.price is None:
            priced = False
        else:
            line += f" at {money(product.price)} each, {money(product.price * units)}"
            total += product.price * units
        parts.append(line)
        refs.append(f"sales_history:{product.id}@{start.isoformat()}..{(today - timedelta(days=1)).isoformat()}")
    if not parts:
        return ToolResult(summary=f"{NO_DATA}: no sales recorded in the last {args.days} days.",
                          data={"products": []})
    note = (" Sales are recorded for past days only; today's walk-in sales are not recorded, so I don't have "
            "today's takings.")
    takings = (f" Takings {money(total)} at today's prices." if priced and len(parts) > 1
               else "" if priced else " Some prices are not set, so no total.")
    return ToolResult(summary=f"Last {args.days} days: " + "; ".join(parts) + "." + takings + note,
                      data={"days": args.days, "total": str(total) if priced else None}, source_refs=refs)


TOP_CUSTOMERS = 8  # "all customers" names the biggest eight, then a count


class CustomerArgs(BaseModel):
    customer: str | None = Field(None, description="One customer's name; default all customers ranked by value")


@tool("get_customer_summary", "Orders by customer: count, units and value, biggest first; or one customer's orders.",
      CustomerArgs)
def get_customer_summary(svc: "Services", args: CustomerArgs) -> ToolResult:
    orders = [o for o in svc.repo.list_sales_orders() if o.status != "cancelled"]
    if args.customer:
        wanted = args.customer.strip().lower()
        orders = [o for o in orders if wanted in o.customer_name.lower()]
        if not orders:
            return ToolResult(summary=f"{NO_DATA}: no orders from {args.customer}.", data={"customers": []})
    by: dict[str, dict[str, Any]] = {}
    for o in orders:
        c = by.setdefault(o.customer_name, {"orders": 0, "value": Decimal(0), "priced": True, "ids": [], "units": {}})
        c["orders"] += 1
        c["ids"].append(o.id)
        for line in o.lines:
            c["units"][line.product_id] = c["units"].get(line.product_id, 0) + line.quantity
            if line.total is None:
                c["priced"] = False
            else:
                c["value"] += line.total
    ranked = sorted(by.items(), key=lambda kv: kv[1]["value"], reverse=True)
    shown = ranked if args.customer else ranked[:TOP_CUSTOMERS]
    parts = [f"{name}: {c['orders']} order{'s' if c['orders'] != 1 else ''} ("
             + join_list([counted(svc.repo, p, n) for p, n in sorted(c["units"].items(), key=lambda kv: -kv[1])])
             + ")" + (f", {money(c['value'])}" if c["priced"] else ", price not set") for name, c in shown]
    more = len(ranked) - len(shown)
    return ToolResult(summary="Customers by order value: " + "; ".join(parts)
                      + (f"; and {more} more customers" if more else "") + ". Orders on record only.",
                      data={"customers": [{"name": n, "orders": c["orders"], "value": str(c["value"])}
                                          for n, c in ranked]},
                      source_refs=[f"sales_orders:{i}" for _, c in ranked for i in c["ids"]])


class SupplierArgs(BaseModel):
    supplier: str | None = Field(None, description="One supplier's name; default all")


@tool("get_supplier_summary",
      "Suppliers: what each sells (pack, price), purchase orders open and received, and spend on them.", SupplierArgs)
def get_supplier_summary(svc: "Services", args: SupplierArgs) -> ToolResult:
    suppliers = svc.repo.list_suppliers()
    if args.supplier:
        wanted = args.supplier.strip().lower()
        suppliers = [s for s in suppliers if wanted in s.name.lower()]
        if not suppliers:
            return ToolResult(summary=f"{NO_DATA}: no supplier called {args.supplier}.", data={"suppliers": []})
    pos = svc.repo.list_purchase_orders()
    today = svc.clock.today()
    parts, refs = [], []
    for s in suppliers:
        sells = [f"{ingredient_name(svc.repo, i.ingredient_id)} in {pack_phrase(svc.repo, i.ingredient_id, i.pack_size)}"
                 + (f" at {money(i.price_per_pack)}" if i.price_per_pack is not None else " (price unknown)")
                 for i in svc.repo.list_supplier_items() if i.supplier_id == s.id]
        mine = [po for po in pos if po.supplier_id == s.id and po.status != "cancelled"]
        open_ = [f"{po.id} due {clock_time(po.expected_at)} {day_name(po.expected_at.date(), today)}"
                 for po in mine if po.status in ("open", "partial")]
        totals = [po.total for po in mine]
        spend = (money(sum(totals, Decimal(0))) if totals and all(t is not None for t in totals)
                 else "spend unknown (a price is missing)" if totals else "no orders yet")
        text = f"{s.name} sells {join_list(sells) or 'nothing on record'}; {len(mine)} order{'s' if len(mine) != 1 else ''}"
        text += f", open: {join_list(open_)}" if open_ else ", none open"
        text += f"; ordered value {spend}" if totals else ""
        parts.append(text)
        refs += [f"suppliers:{s.id}"] + [f"purchase_orders:{po.id}" for po in mine]
    return ToolResult(summary=". ".join(parts) + ".", data={"suppliers": [s.model_dump(mode="json") for s in suppliers]},
                      source_refs=refs)


# ---- scanned order notes (M5): read back, checked and confirmed by voice ----------------------------------

class DocumentArgs(BaseModel):
    document_id: str | None = Field(None, description="Document id, e.g. DOC-1A2B3C4D. Default: the latest note to review")


@tool("get_scanned_note", "The latest scanned order note (or one by id): the order it would create and any field "
      "the owner must check (low confidence, missing, unknown product, past date, possible duplicate).", DocumentArgs)
def get_scanned_note(svc: "Services", args: DocumentArgs) -> ToolResult:
    from ..documents import service as documents

    doc = documents.get(svc, args.document_id) if args.document_id else documents.latest(svc)
    if doc is None:
        return ToolResult(summary="No scanned note is waiting for review.", data={})
    return ToolResult(summary=documents.facts(svc, doc), data=doc.model_dump(mode="json"),
                      source_refs=[f"documents:{doc.id}"])


class ProposeNoteArgs(BaseModel):
    document_id: str | None = Field(None, description="Document id. Default: the latest note to review")
    customer: str | None = Field(None, max_length=80, description="Only if the owner corrected or confirmed it")
    product_id: str | None = Field(None, description="Only if the owner corrected or confirmed it")
    quantity: int | None = Field(None, gt=0, le=10000, description="Only if the owner corrected or confirmed it")
    fulfilment_date: str | None = Field(None, description="today, tomorrow, a weekday or YYYY-MM-DD; only if corrected")
    fulfilment_time: str | None = Field(None, max_length=10, description="HH:MM; only if corrected or confirmed")
    product_confirmed: bool = Field(False, description="True only after the owner explicitly said they want a "
                                    "product that is NOT one of the options the note's check offered")


@tool("propose_order_from_note",
      "Step 1 of adding the order a scanned note describes. Pass any field the owner corrected or confirmed by voice. "
      "Returns a pending_action_id; confirm only after the owner says yes.", ProposeNoteArgs, writes=True)
def propose_order_from_note(svc: "Services", args: ProposeNoteArgs) -> ToolResult:
    from ..documents import service as documents

    doc = documents.get(svc, args.document_id) if args.document_id else documents.latest(svc)
    if doc is None:
        raise BusinessDataError("No scanned note is waiting for review")
    changes = {k: v for k, v in {"customer_name": args.customer, "product_description": args.product_id,
                                 "quantity": args.quantity, "fulfilment_day": args.fulfilment_date,
                                 "fulfilment_time": args.fulfilment_time}.items() if v is not None}
    if args.product_id and doc.status != "imported" and not args.product_confirmed:
        offered = documents.offered_products(svc, doc)
        if offered and args.product_id not in {p.id for p in offered}:
            picked = svc.repo.get_product(args.product_id)
            names = " or ".join(product_name(svc.repo, p.id) for p in offered)
            raise NeedsClarification(
                f"The note says '{doc.fields['product_description'].value}', so the choice is {names}; "
                f"{product_name(svc.repo, picked.id) if picked else args.product_id} is not one of them. Ask the owner "
                f"which one they meant. Only if they say they really want that other product, propose again with "
                f"product_confirmed=true.")
    if changes and doc.status != "imported":
        doc = documents.review(svc, doc.id, changes)
    doc, payload = documents.propose_import(svc, doc.id)
    if payload is None:
        return ToolResult(summary=f"Nothing to add: {doc.id} is already imported as order {doc.order_id}.",
                          data={"order_id": doc.order_id}, source_refs=[f"documents:{doc.id}"])
    due = day_name(date.fromisoformat(payload["fulfilment_date"]), svc.clock.today())
    what = counted(svc.repo, payload["product_id"], payload["quantity"])
    readback = f"Add the order from the scanned note: {what} for {payload['customer_name']}, due {due}?"
    action = svc.actions.propose("create_order", payload, readback)
    facts = [f"From scanned note {doc.id}" + (" (sample extraction, not OCR)" if doc.sample else ""),
             f"Customer: {payload['customer_name']}" + (" (new customer)" if payload["new_customer"] else ""),
             f"Order: {what}", f"Due: {due_phrase(date.fromisoformat(payload['fulfilment_date']), payload['fulfilment_time'], svc.clock.today())}"]
    if payload["possible_duplicate"]:
        facts.append(f"WARNING: this looks like a duplicate of {payload['possible_duplicate']}; ask if it is a repeat")
    return ToolResult(summary=f"{ASK_OWNER} " + ". ".join(facts) + ".",
                      data={"pending_action_id": action.id, "readback": readback, "kind": "create_order",
                            "expires_at": action.expires_at.isoformat()} | payload,
                      source_refs=[f"documents:{doc.id}"])


class ConfirmArgs(BaseModel):
    pending_action_id: str = Field(..., description="The id returned by a propose_* tool")


@tool(
    "confirm_pending_action",
    "Step 2: commit a proposed change. Call ONLY right after the owner explicitly confirms (yes / haan / theek hai). "
    "Safe to retry: a repeated confirmation never applies the change twice. Returns the refreshed impact assessment.",
    ConfirmArgs,
    writes=True,
)
def confirm_pending_action(svc: "Services", args: ConfirmArgs) -> ToolResult:
    with svc.db.lock:  # serialise concurrent confirmations of the same action
        action = svc.actions.get(args.pending_action_id.strip())
        if action is None:
            raise BusinessDataError("No such pending action. Propose the change again.")
        if action.status == "committed":
            result = ToolResult.model_validate(action.result)
            result.data["already_committed"] = True
            result.summary = "Already recorded earlier; nothing changed again. " + result.summary
            return result
        if action.status != "pending":
            why = {"cancelled": "was cancelled or replaced by a newer proposal", "expired": "expired"}.get(
                action.status, f"is {action.status}")
            raise BusinessDataError(f"Not recorded: that proposal {why}. Nothing changed. Propose it again if "
                                    "still needed.")

        now = svc.clock.now()
        key = f"action:{action.id}"
        if action.kind in ORDER_KINDS:
            result = _confirm_order(svc, action, now)
            svc.actions.mark_committed(action.id, result.model_dump(mode="json"))
            return result
        if action.kind in ("create_purchase_order", "create_invoice"):
            result = (_confirm_purchase_order if action.kind == "create_purchase_order" else _confirm_invoice)(
                svc, action, now)
            svc.actions.mark_committed(action.id, result.model_dump(mode="json"))
            return result
        if action.kind == "consume_inventory":
            p = action.payload
            consumed = record_consumption(svc.repo, p["ingredient_id"], p["amount"], p["reason"], action.id, key, now)
            ingredient_id = p["ingredient_id"]
            used = qty(svc.repo, ingredient_id, consumed.consumed)
            item = svc.repo.get_ingredient(ingredient_id)
            what = used if item and item.base_unit == "piece" else f"{used} of {ingredient_name(svc.repo, ingredient_id)}"
            done = (f"Recorded {what} "
                    f"used. Stock is now {qty(svc.repo, ingredient_id, consumed.stock_after)}.")
            change = consumed.model_dump() | {"kind": action.kind}
        elif action.kind == "record_receipt":
            p = action.payload
            po = svc.repo.record_receipt(p["purchase_id"], p["amount"], now, idempotency_key=key)
            ingredient_id = po.ingredient_id
            stock = svc.repo.get_ingredient(ingredient_id).on_hand  # type: ignore[union-attr]
            done = (f"Recorded {qty(svc.repo, ingredient_id, p['amount'])} received from {po.supplier_name}. "
                    f"{ingredient_name(svc.repo, ingredient_id).capitalize()} stock is now {qty(svc.repo, ingredient_id, stock)}.")
            change = po.model_dump(mode="json") | {"kind": action.kind, "received_now": p["amount"],
                                                   "stock_after": stock}
        else:
            raise BusinessDataError(f"Unsupported action kind '{action.kind}'")

        record_event(svc.repo, svc.outbox, BusinessEvent(
            type="inventory.consumed" if action.kind == "consume_inventory" else "purchase.received",
            occurred_at=now, cause=action.id, ingredient_ids=[ingredient_id],
            purchase_ids=[action.payload["purchase_id"]] if action.kind == "record_receipt" else []))
        # Re-run the checks on fresh data (never reuse earlier numbers).
        assessment = assess_inventory_impact(svc.repo, ingredient_id, svc.clock.today() + timedelta(days=1))
        risk = tomorrow_risk(svc)
        result = ToolResult(
            summary=risk_summary(svc, risk, done=done),
            data={"pending_action_id": action.id, "change": change,
                  "impact": assessment.model_dump(mode="json") | {"at_risk": assessment.at_risk},
                  "fulfilment": risk.model_dump(mode="json") | {"at_risk": risk.at_risk}},
            source_refs=[f"inventory_movements:{key}"] + impact_refs(assessment),
        )
        svc.actions.mark_committed(action.id, result.model_dump(mode="json"))
        return result


ORDER_KINDS = ("create_order", "update_order", "cancel_order")


def _confirm_purchase_order(svc: "Services", action, now: datetime) -> ToolResult:
    repo, today = svc.repo, svc.clock.today()
    po = procurement.apply_purchase_order(repo, action.payload, action.id, now)
    line = po.lines[0]
    record_event(repo, svc.outbox, BusinessEvent(
        type="purchase.ordered", occurred_at=now, cause=action.id, purchase_ids=[po.id], ingredient_ids=[line.item_id]))
    target = date.fromisoformat(action.payload["target_date"])
    risk = assess_fulfilment(repo, today, target)
    due = f"{clock_time(po.expected_at)} {day_name(po.expected_at.date(), today)}"
    done = (f"Recorded {po.supplier_name}'s order as {po.id}: {qty(repo, line.item_id, line.ordered_qty)} "
            f"{ingredient_name(repo, line.item_id)}, {money(po.total)}, due {due}. It is not stock until received.")
    try:  # every recorded supplier order is watched: an alert if it is not received by its due time
        create_purchase_watch(svc, po.id, None, "Recorded supplier order")
        done += f" Ceevaa will alert you if it is not received by {due}."
    except BusinessDataError:
        pass  # due time already passed: nothing to watch ahead
    if svc.supplier_draft and svc.supplier_draft.get("supplier_id") == po.supplier_id \
            and svc.supplier_draft.get("item_id") == line.item_id:
        svc.supplier_draft = None
    return ToolResult(
        summary=risk_summary(svc, risk, done=done),
        data={"pending_action_id": action.id, "change": {"kind": action.kind, "purchase_order": po.model_dump(mode="json")},
              "fulfilment": risk.model_dump(mode="json") | {"at_risk": risk.at_risk}},
        source_refs=[f"purchase_orders:{po.id}"])


def _confirm_invoice(svc: "Services", action, now: datetime) -> ToolResult:
    repo = svc.repo
    invoice = invoicing.apply_invoice(repo, action.payload, action.id, svc.clock.today(), now)
    record_event(repo, svc.outbox, BusinessEvent(
        type="invoice.drafted", occurred_at=now, cause=action.id, invoice_ids=[invoice.id],
        order_ids=[invoice.sales_order_id]))
    return ToolResult(
        summary=(f"Created draft invoice {invoice.id} for {invoice.customer_name} (order {invoice.sales_order_id}): "
                 f"subtotal {money(invoice.subtotal)}, no GST (tax not configured). It is a draft, not issued or sent; "
                 "the PDF is ready. An invoice does not change stock or the order risk."),
        data={"pending_action_id": action.id, "change": {"kind": action.kind, "invoice": invoice.model_dump(mode="json")},
              "pdf_url": f"/api/invoices/{invoice.id}/pdf"},
        source_refs=[f"invoices:{invoice.id}", f"sales_orders:{invoice.sales_order_id}"])


def _confirm_order(svc: "Services", action, now: datetime) -> ToolResult:
    """Apply a confirmed order change, record its event after the commit, then re-check fulfilment."""
    repo, today, p = svc.repo, svc.clock.today(), action.payload
    if action.kind == "create_order":
        order = orders_service.apply_create(repo, p, now)
        if p.get("source_document_id"):
            from ..documents import service as documents
            documents.mark_imported(svc, p["source_document_id"], order.id)
        done = (f"Added order {order.id}: {join_list([counted(repo, l.product_id, l.quantity) for l in order.lines])} "
                f"for {order.customer_name}, due {day_name(order.fulfilment_date, today)}.")
        event_type, dates = "order.created", [order.fulfilment_date]
    elif action.kind == "update_order":
        order = orders_service.apply_update(repo, p, now)
        done = f"Updated order {order.id}: now {counted(repo, order.lines[0].product_id, order.lines[0].quantity)}, " \
               f"due {day_name(order.fulfilment_date, today)}."
        event_type = "order.updated"
        dates = sorted({date.fromisoformat(p["old_fulfilment_date"]), order.fulfilment_date})
    else:
        order = orders_service.apply_cancel(repo, p, now)
        done = (f"Cancelled order {order.id} for {order.customer_name}. Its demand is removed; "
                "stock already used stays used.")
        event_type, dates = "order.cancelled", [order.fulfilment_date]
    record_event(repo, svc.outbox, BusinessEvent(
        type=event_type, occurred_at=now, cause=action.id, order_ids=[order.id],
        product_ids=sorted({l.product_id for l in order.lines}), dates=dates))
    target = max(order.fulfilment_date, today + timedelta(days=1))
    risk = assess_fulfilment(repo, today, target)
    return ToolResult(
        summary=risk_summary(svc, risk, done=done),
        data={"pending_action_id": action.id,
              "change": {"kind": action.kind, "order": order.model_dump(mode="json")},
              "fulfilment": risk.model_dump(mode="json") | {"at_risk": risk.at_risk}},
        source_refs=[f"sales_orders:{order.id}"],
    )


class CancelArgs(BaseModel):
    pending_action_id: str = Field(..., description="The id returned by a propose_* tool")


@tool("cancel_pending_action", "Discard a proposed change when the owner says no.", CancelArgs, writes=True)
def cancel_pending_action(svc: "Services", args: CancelArgs) -> ToolResult:
    cancelled = svc.actions.cancel(args.pending_action_id.strip())
    return ToolResult(
        summary="Cancelled; nothing was changed." if cancelled else "There was no pending change to cancel.",
        data={"cancelled": cancelled},
    )


class CommitmentArgs(BaseModel):
    purchase_id: str = Field(..., description="Purchase order to watch, e.g. PO-501")
    deadline: str | None = Field(None, description="Time like '18:00' (24-hour) or ISO datetime; default the "
                                 "supplier's promised time. A new time moves an existing watch")
    deadline_day: str | None = Field(None, description="Day of that time if the owner said one: today, tomorrow, "
                                     "a weekday or YYYY-MM-DD; default the delivery's own day")
    supplier_promised: bool = Field(False, description="True when the time is what the SUPPLIER promised "
                                    "('City Dairy ne bola 8:30 tak'): the order's expected delivery is updated too")
    note: str | None = Field(None, max_length=200, description="What the owner asked for, in their words")


@tool(
    "create_monitoring_commitment",
    "Watch a purchase order and alert the owner if no full receipt is recorded by the deadline.",
    CommitmentArgs,
    writes=True,
)
def create_monitoring_commitment(svc: "Services", args: CommitmentArgs) -> ToolResult:
    po_id = args.purchase_id.strip().upper()
    day = parse_day(svc, args.deadline_day) if args.deadline_day else None
    before = next((c for c in svc.commitments.list("active") if c.purchase_id == po_id), None)
    commitment, created = create_purchase_watch(svc, po_id, args.deadline, args.note, day)
    today = svc.clock.today()
    when = f"{clock_time(commitment.deadline)} {day_name(commitment.deadline.date(), today)}"
    if args.supplier_promised and args.deadline:
        svc.repo.set_purchase_expected(po_id, commitment.deadline, svc.clock.now())
    if created:
        summary = (f"Watching {commitment.supplier_name}'s delivery ({po_id}): an alert if it is not received by "
                   f"{when}.")
    elif before and before.deadline != commitment.deadline:
        summary = (f"Moved the watch on {po_id} to {when} (was {clock_time(before.deadline)} "
                   f"{day_name(before.deadline.date(), today)}): an alert if it is not received by then.")
    else:
        summary = f"Already watching {po_id}: an alert if it is not received by {when}."
    if args.supplier_promised and args.deadline:
        summary += f" {commitment.supplier_name}'s promised delivery is now {when}."
    return ToolResult(summary=summary, data=commitment.model_dump(mode="json") | {"created": created},
                      source_refs=[f"commitments:{commitment.id}", f"purchases:{commitment.purchase_id}"])


class CheckArgs(BaseModel):
    as_of: str | None = Field(None, description="ISO datetime; default the current demo clock")


@tool("check_due_commitments", "Re-check every active commitment now and raise any due alerts (deduplicated).", CheckArgs)
def check_due_commitments_tool(svc: "Services", args: CheckArgs) -> ToolResult:
    as_of = datetime.fromisoformat(args.as_of) if args.as_of else None
    report = check_due_commitments(svc, as_of)
    if report.alerts:
        summary = " ".join(a.message for a in report.alerts)
    elif report.satisfied:
        summary = f"{len(report.satisfied)} commitment(s) satisfied: deliveries were recorded in time."
    elif report.waiting:
        summary = f"{len(report.waiting)} commitment(s) not yet due."
    else:
        summary = "No active commitments to check."
    return ToolResult(summary=summary, data=report.model_dump(mode="json"),
                      source_refs=[f"alerts:{a.id}" for a in report.alerts])
