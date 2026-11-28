"""Typed business tools shared by the keyless guided demo and the live voice agent.

Safety boundary: the model only *selects* tools and phrases results. Every argument
is validated here, every number is computed by domain code, and any state change
goes through propose -> explicit owner confirmation -> idempotent commit.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field, ValidationError

from ..business_data.base import BusinessDataError
from ..domain.briefing import build_briefing
from ..domain.capacity import ingredient_requirements, production_capacity
from ..domain.forecast import weekday_baseline
from ..domain.impact import ImpactAssessment, assess_inventory_impact
from ..domain.inventory import record_consumption
from ..monitoring.checks import check_due_commitments, create_purchase_watch
from .format import clock_time, counted, day_name, grams, ingredient_name, join_list, product_name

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


def to_grams(quantity: float, unit: str) -> int:
    factor = {"g": 1, "gram": 1, "grams": 1, "kg": 1000, "kgs": 1000, "kilo": 1000, "kilogram": 1000}.get(unit.lower())
    if factor is None:
        raise BusinessDataError(f"Unsupported unit '{unit}'. Use g or kg.")
    value = round(quantity * factor)
    if value <= 0:
        raise BusinessDataError("Quantity must be positive")
    return value


def require_ingredient(svc: "Services", ingredient_id: str):
    ingredient = svc.repo.get_ingredient(ingredient_id.strip().lower())
    if ingredient is None:
        known = ", ".join(i.id for i in svc.repo.list_ingredients())
        raise BusinessDataError(f"Unknown ingredient '{ingredient_id}'. Known: {known}")
    return ingredient


def require_product(svc: "Services", product_id: str):
    product = svc.repo.get_product(product_id.strip().lower())
    if product is None:
        known = ", ".join(p.id for p in svc.repo.list_products())
        raise BusinessDataError(f"Unknown product '{product_id}'. Known: {known}")
    return product


def impact_summary(svc: "Services", assessment: ImpactAssessment, include_stock: bool = True) -> str:
    repo = svc.repo
    item = ingredient_name(repo, assessment.ingredient_id)
    lines = [f"{item.capitalize()} stock is {grams(assessment.stock_g)}."] if include_stock else []
    for p in assessment.products:
        name_pl = product_name(repo, p.product_id, plural=True)
        grams_per = next(
            line.grams_per_unit for line in repo.get_recipe(p.product_id) if line.ingredient_id == assessment.ingredient_id
        )
        lines.append(
            f"Over the past {p.baseline.weeks_found} {p.baseline.weekday}s, total {product_name(repo, p.product_id)} "
            f"sales averaged {p.baseline_units}. Each needs {grams_per} g of {item}, so you can make {p.capacity_now} now."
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
        if assessment.pending_g and p.gap_now > 0:
            lines.append(
                f"If the pending {grams(assessment.pending_g)} arrives, capacity rises to {p.capacity_if_pending_arrives}"
                + (" and the gap closes." if p.gap_if_pending_arrives == 0 else f", still {p.gap_if_pending_arrives} short.")
                + ("" if p.booked_covered else
                   " That would cover all bookings." if p.booked_covered_if_pending_arrives else
                   " Bookings would still not be covered; more stock must be arranged.")
            )
        elif assessment.pending_g:
            lines.append(
                f"The pending {grams(assessment.pending_g)} (not yet received) is not needed to cover typical demand."
            )
    return " ".join(lines)


def impact_refs(assessment: ImpactAssessment) -> list[str]:
    refs = [f"ingredients:{assessment.ingredient_id}"]
    for p in assessment.products:
        refs += [f"recipes:{p.product_id}", f"sales_history:{p.product_id}@{p.baseline.weekday}x{p.baseline.weeks_found}",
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
        # Name each customer: two orders of the same size must not read like a repetition.
        items = join_list([f"{counted(repo, o.product_id, o.quantity)} for {o.customer}" for o in b.today_orders])
        parts.append(f"You have {len(b.today_orders)} confirmed orders {today_word}: {items}.")
        per_product: dict[str, int] = {}
        for o in b.today_orders:
            per_product[o.product_id] = per_product.get(o.product_id, 0) + o.quantity
        repeated = [pid for pid in per_product if sum(1 for o in b.today_orders if o.product_id == pid) > 1]
        if repeated:
            parts.append("In total: " + join_list([counted(repo, pid, per_product[pid]) for pid in repeated]) + ".")
    else:
        parts.append(f"No confirmed orders {today_word}.")
    if b.tomorrow_booked:
        booked = join_list([counted(repo, pid, n) for pid, n in b.tomorrow_booked.items()])
        parts.append(f"{day_name(day + timedelta(days=1), svc.clock.today()).capitalize()}, {booked} are booked.")
    butter = repo.get_ingredient("butter")
    if butter:
        parts.append(f"Butter stock is {grams(butter.stock_g)}.")
    for po in b.incoming:
        parts.append(
            f"{po.supplier_name} is expected to deliver {grams(po.outstanding_g)} of "
            f"{ingredient_name(repo, po.ingredient_id)} by {clock_time(po.expected_at)} "
            f"{day_name(po.expected_at.date(), day)} (not yet received)."
        )
    if b.low_stock:
        parts.append("Below reorder level: " + join_list([ingredient_name(repo, i) for i in b.low_stock]) + ".")
    if b.risks:
        for r in sorted(b.risks, key=lambda r: r.booked_covered):  # unmet bookings first
            prefix = (f"URGENT: only {r.capacity_now} of {r.booked_units} booked can be made "
                      f"({r.booked_shortfall} short). " if not r.booked_covered else "Risk: ")
            parts.append(
                f"{prefix}{product_name(repo, r.product_id)} capacity is {r.capacity_now} against typical "
                f"{r.baseline.weekday} demand of {r.baseline_units} ({r.binding_ingredient} is the limit)."
            )
    else:
        parts.append("No ingredient shortages against typical demand for the next day, so no action is needed yet.")
    refs = [f"orders:{o.id}" for o in b.today_orders] + ["ingredients:*"] + [f"purchases:{p.id}" for p in b.incoming]
    return ToolResult(summary=" ".join(parts), data=b.model_dump(mode="json"), source_refs=refs)


class InventoryArgs(BaseModel):
    item_id: str = Field(..., description="Ingredient id, e.g. butter, flour, sugar, eggs, cocoa")


@tool("get_inventory", "Current on-hand stock for one ingredient (pending purchases excluded).", InventoryArgs)
def get_inventory(svc: "Services", args: InventoryArgs) -> ToolResult:
    ing = require_ingredient(svc, args.item_id)
    return ToolResult(
        summary=f"{ing.name} on hand: {grams(ing.stock_g)} (updated {ing.updated_at.isoformat()}).",
        data=ing.model_dump(mode="json"),
        source_refs=[f"ingredients:{ing.id}"],
    )


class RecipeArgs(BaseModel):
    product_id: str = Field(..., description="Product id: cupcake, cake_1kg or cookie")
    units: int = Field(..., ge=0, le=10000, description="Number of units to make")


@tool("get_recipe_requirements", "Ingredients (grams) required to make a number of units of a product.", RecipeArgs)
def get_recipe_requirements(svc: "Services", args: RecipeArgs) -> ToolResult:
    product = require_product(svc, args.product_id)
    needs = ingredient_requirements(svc.repo, product.id, args.units)
    text = join_list([f"{grams(g)} {ingredient_name(svc.repo, i)}" for i, g in needs.items()])
    return ToolResult(
        summary=f"{counted(svc.repo, product.id, args.units)} need {text}.",
        data={"product_id": product.id, "units": args.units, "grams": needs},
        source_refs=[f"recipes:{product.id}"],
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
        source_refs=[f"recipes:{product.id}"] + [f"ingredients:{c.ingredient_id}" for c in cap.ingredients],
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
        f"{p.id}: {grams(p.outstanding_g)} {ingredient_name(svc.repo, p.ingredient_id)} from {p.supplier_name}, "
        f"expected {clock_time(p.expected_at)} on {p.expected_at.strftime('%a %d %b')} ({p.status})."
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
    return ToolResult(
        summary=impact_summary(svc, assessment),
        data=assessment.model_dump(mode="json") | {"at_risk": assessment.at_risk},
        source_refs=impact_refs(assessment),
    )


# ---- write tools (propose -> confirm) ------------------------------------------------
class ProposeConsumptionArgs(BaseModel):
    ingredient_id: str = Field(..., description="Ingredient id, e.g. butter")
    quantity: float = Field(..., gt=0, description="Amount used, in `unit`")
    unit: Literal["g", "kg"] = Field("g", description="g or kg")
    reason: str = Field("production", max_length=120, description="Short reason, e.g. 'bulk cake order'")


@tool(
    "propose_inventory_consumption",
    "Step 1 of recording stock used. Returns a pending_action_id and a read-back sentence. Nothing changes until "
    "the owner explicitly says yes and confirm_pending_action is called.",
    ProposeConsumptionArgs,
    writes=True,
)
def propose_inventory_consumption(svc: "Services", args: ProposeConsumptionArgs) -> ToolResult:
    ing = require_ingredient(svc, args.ingredient_id)
    amount = to_grams(args.quantity, args.unit)
    if amount > ing.stock_g:
        raise BusinessDataError(f"Only {grams(ing.stock_g)} of {ing.name.lower()} is in stock; cannot record {grams(amount)} used.")
    readback = (
        f"Record {grams(amount)} of {ing.name.lower()} used for {args.reason}? "
        f"Stock would go from {grams(ing.stock_g)} to {grams(ing.stock_g - amount)}."
    )
    action = svc.actions.propose(
        "consume_inventory", {"ingredient_id": ing.id, "grams": amount, "reason": args.reason}, readback
    )
    return ToolResult(
        summary=f"Awaiting owner confirmation: {readback}",
        data={"pending_action_id": action.id, "readback": readback, "expires_at": action.expires_at.isoformat(),
              "kind": "consume_inventory", "ingredient_id": ing.id, "grams": amount, "reason": args.reason,
              "stock_before_g": ing.stock_g, "stock_after_g": ing.stock_g - amount},
        source_refs=[f"ingredients:{ing.id}"],
    )


class ProposeReceiptArgs(BaseModel):
    purchase_id: str = Field(..., description="Purchase order id, e.g. PO-501")
    quantity: float | None = Field(None, gt=0, description="Amount received; omit for the full outstanding amount")
    unit: Literal["g", "kg"] = Field("g", description="g or kg")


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
    amount = to_grams(args.quantity, args.unit) if args.quantity else po.outstanding_g
    if amount > po.outstanding_g:
        raise BusinessDataError(f"Only {grams(po.outstanding_g)} is outstanding on {po.id}")
    readback = f"Record {grams(amount)} of {ingredient_name(svc.repo, po.ingredient_id)} received from {po.supplier_name} ({po.id})?"
    action = svc.actions.propose("record_receipt", {"purchase_id": po.id, "grams": amount}, readback)
    return ToolResult(
        summary=f"Awaiting owner confirmation: {readback}",
        data={"pending_action_id": action.id, "readback": readback, "expires_at": action.expires_at.isoformat(),
              "kind": "record_receipt", "purchase_id": po.id, "supplier_name": po.supplier_name,
              "ingredient_id": po.ingredient_id, "grams": amount},
        source_refs=[f"purchases:{po.id}"],
    )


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
            raise BusinessDataError(f"That action is {action.status}. Propose the change again if still needed.")

        now = svc.clock.now()
        key = f"action:{action.id}"
        if action.kind == "consume_inventory":
            p = action.payload
            consumed = record_consumption(svc.repo, p["ingredient_id"], p["grams"], p["reason"], action.id, key, now)
            ingredient_id = p["ingredient_id"]
            done = (f"Recorded {grams(consumed.consumed_g)} of {ingredient_name(svc.repo, ingredient_id)} used. "
                    f"Stock is now {grams(consumed.stock_after_g)}.")
            change = consumed.model_dump() | {"kind": action.kind}
        elif action.kind == "record_receipt":
            p = action.payload
            po = svc.repo.record_receipt(p["purchase_id"], p["grams"], now, idempotency_key=key)
            ingredient_id = po.ingredient_id
            stock = svc.repo.get_ingredient(ingredient_id).stock_g  # type: ignore[union-attr]
            done = (f"Recorded {grams(p['grams'])} received from {po.supplier_name}. "
                    f"{ingredient_name(svc.repo, ingredient_id).capitalize()} stock is now {grams(stock)}.")
            change = po.model_dump(mode="json") | {"kind": action.kind, "received_now_g": p["grams"],
                                                   "stock_after_g": stock}
        else:
            raise BusinessDataError(f"Unsupported action kind '{action.kind}'")

        # Re-run the impact assessment on fresh data (never reuse earlier numbers).
        assessment = assess_inventory_impact(svc.repo, ingredient_id, svc.clock.today() + timedelta(days=1))
        result = ToolResult(
            summary=done + " " + impact_summary(svc, assessment, include_stock=False),
            data={"pending_action_id": action.id, "change": change,
                  "impact": assessment.model_dump(mode="json") | {"at_risk": assessment.at_risk}},
            source_refs=[f"inventory_movements:{key}"] + impact_refs(assessment),
        )
        svc.actions.mark_committed(action.id, result.model_dump(mode="json"))
        return result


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
    deadline: str | None = Field(None, description="Time like '18:00' or ISO datetime; default the supplier's promised time")
    note: str | None = Field(None, max_length=200, description="What the owner asked for, in their words")


@tool(
    "create_monitoring_commitment",
    "Watch a purchase order and alert the owner if no full receipt is recorded by the deadline.",
    CommitmentArgs,
    writes=True,
)
def create_monitoring_commitment(svc: "Services", args: CommitmentArgs) -> ToolResult:
    commitment, created = create_purchase_watch(svc, args.purchase_id.strip().upper(), args.deadline, args.note)
    when = clock_time(commitment.deadline)
    summary = (
        f"I will watch {commitment.supplier_name}'s delivery ({commitment.purchase_id}) and alert you if it is not "
        f"recorded by {when}." if created else
        f"Already watching {commitment.purchase_id}; I'll alert you if it is not recorded by {when}."
    )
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
