"""Owner-facing Hindi-English (Roman script) replies, rendered from structured tool data.

Tool summaries stay in English: they are canonical facts the live AI model reads and
re-phrases in the owner's language. In keyless mode these templates speak to the
owner directly. Every number comes from the tool data; nothing is computed here.
Phrasing avoids gendered verbs for Ceevaa.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .format import clock_time, ingredient_name, join_list, product_name, qty

if TYPE_CHECKING:
    from ..business_data.base import BusinessRepository
    from ..storage.state import Commitment

from datetime import date, datetime, timedelta

from ..domain.fulfilment import FulfilmentRisk, assess_fulfilment

LANGUAGE = "hi-en"
STATUS = {"fulfilled": "complete", "ready": "pickup ke liye ready", "confirmed": "confirmed"}
CONFIRM_PROMPT = "Confirm karein (haan / nahi)."


def _and(items: list[str]) -> str:
    return join_list(items).replace(" and ", " aur ")


def _count(repo: "BusinessRepository", product_id: str, units: int) -> str:
    return f"{units} {product_name(repo, product_id, plural=units != 1)}"


def _pl(repo: "BusinessRepository", product_id: str) -> str:
    return product_name(repo, product_id, plural=True)


def _time(value: str | datetime) -> str:
    return clock_time(datetime.fromisoformat(value) if isinstance(value, str) else value)


# ---- briefing -------------------------------------------------------------------------
def briefing(repo: "BusinessRepository", data: dict[str, Any]) -> str:
    parts: list[str] = []
    orders = data["today_orders"]
    if orders:
        status = _and([f"{n} {STATUS.get(k, k)}" for k, n in data["today_status"].items()])
        items = _and([_count(repo, o["product_id"], o["quantity"]) for o in orders])
        parts.append(f"Aaj {len(orders)} orders hain: {status} ({items}).")
    else:
        parts.append("Aaj koi order nahi hai.")
    if data["tomorrow_booked"]:
        booked = _and([_count(repo, pid, n) for pid, n in data["tomorrow_booked"].items()])
        parts.append(f"Kal ke liye {booked} booked hain.")
    return " ".join(parts)  # orders only (owner's rule, 11 Dec); stock and risk come after reported usage



# ---- impact -----------------------------------------------------------------------------
def booked_shortfall(repo: "BusinessRepository", p: dict[str, Any]) -> str:
    """'kal ke 24 booked cupcakes mein se abhi sirf 20 ban paayenge (4 kam)'"""
    return (f"kal ke {p['booked_units']} booked {_pl(repo, p['product_id'])} mein se abhi sirf "
            f"{p['capacity_now']} ban paayenge ({p['booked_shortfall']} kam)")


def pending_line(
    repo: "BusinessRepository", p: dict[str, Any], pending: int, ingredient_id: str, supplier: str | None = None,
    named: bool = False,
) -> str:
    """What the unreceived delivery would change. Only meaningful when there is a gap.
    named=True: `supplier` is already a full delivery phrase from deliveries()."""
    pl = _pl(repo, p["product_id"])
    amount = qty(repo, ingredient_id, pending)
    who = supplier if named and supplier else f"{supplier} ka {amount}" if supplier else f"Pending {amount}"
    cap = p["capacity_if_pending_arrives"]
    if not p["booked_covered_if_pending_arrives"]:
        return (f"{who} aa bhi jaye toh sirf {cap} banenge, booked orders poore nahi honge: "
                f"extra {ingredient_name(repo, p['binding_ingredient'])} ka intezaam karna padega.")
    if p["gap_if_pending_arrives"] == 0:
        return f"{who} aa gaya toh capacity {cap} ho jayegi, gap khatam."
    if not p["booked_covered"]:
        return (f"{who} aa gaya toh capacity {cap} ho jayegi: saare booked orders ho jayenge, "
                f"phir bhi {p['gap_if_pending_arrives']} {pl} kam padenge.")
    return f"{who} aa gaya toh capacity {cap} ho jayegi, phir bhi {p['gap_if_pending_arrives']} {pl} kam padenge."


def deliveries(repo: "BusinessRepository", purchases: list[Any], today: str) -> str:
    """'Lakshmi Dairy ka 1 kg butter (aaj 6:00 PM tak aana hai, abhi aaya nahi)'"""
    def one(p: Any) -> str:
        p = p if isinstance(p, dict) else p.model_dump(mode="json")
        day = "aaj" if p["expected_at"][:10] == today else "kal"
        return (f"{p['supplier_name']} ka {qty(repo, p['ingredient_id'], p['ordered_g'] - p['received_g'])} "
                f"{ingredient_name(repo, p['ingredient_id'])} ({day} {_time(p['expected_at'])} tak)")
    return _and([one(p) for p in purchases])


def impact(repo: "BusinessRepository", assessment: dict[str, Any], today: str | None = None) -> str:
    """Booked / typical / can make now, then only the ingredients that fall short, and what deliveries fix."""
    lines: list[str] = []
    target = date.fromisoformat(str(assessment["target_date"])[:10])
    today = today or str(target - timedelta(days=1))  # the assessment is for the next day
    products = assessment["products"]
    urgent, rest = shortfalls(repo, target, today, products)
    lines.append(urgent)  # today's orders come before tomorrow
    for p in products:
        pl, weekday = _pl(repo, p["product_id"]), p["baseline"]["weekday"]
        if not p["booked_covered"]:
            lines.append(f"Zaroori: {booked_shortfall(repo, p)}. Normal {weekday} ke hisaab se "
                         f"lagbhag {p['gap_now']} {pl} kam pad sakte hain.")
        elif p["gap_now"] > 0:
            lines.append(f"Kal ke {p['booked_units']} booked {pl} ho jayenge, par normal {weekday} ko "
                         f"{p['baseline_units']} bikte hain aur abhi {p['capacity_now']} hi ban sakte hain: "
                         f"lagbhag {p['gap_now']} {pl} kam pad sakte hain.")
        else:
            lines.append(f"Abhi {p['capacity_now']} ban sakte hain: booked orders aur normal demand dono cover.")
    lines.append(rest)
    return " ".join(line for line in lines if line)


def shortfalls(repo: "BusinessRepository", target: date, today: str, products: list[dict[str, Any]],
               risk: "FulfilmentRisk | None" = None) -> tuple[str, str]:
    """Every ingredient against today's unmade orders plus the next day's demand; only short items are named."""
    check = risk or assess_fulfilment(repo, date.fromisoformat(today), target)
    if not check.demand and not check.today_orders:
        return "", ""
    if not check.shortfalls:
        return "", "Saare ingredients kaafi hain."
    urgent_line = ""
    urgent = [s for s in check.shortfalls if s.short_today]
    if urgent:
        urgent_line = ("Zaroori: aaj ke orders ke liye " + _and([
            f"{ingredient_name(repo, s.ingredient_id)} {qty(repo, s.ingredient_id, s.short_today)}" for s in urgent])
            + " kam hai.")
    parts = ["Kami: " + _and([f"{ingredient_name(repo, s.ingredient_id)} {qty(repo, s.ingredient_id, s.short)}"
                              for s in check.shortfalls]) + ", baaki sab kaafi."]
    for s in check.shortfalls:
        if not s.pending_purchases:
            parts.append(f"{ingredient_name(repo, s.ingredient_id).capitalize()} ki koi delivery aane wali nahi.")
    coming = [s for s in check.shortfalls if s.pending_purchases]
    if coming:
        who = _and([deliveries(repo, s.pending_purchases, today) for s in coming])
        caps = check.capacity_if_pending_arrives
        if len(products) == 1 and products[0]["product_id"] in caps:
            p = dict(products[0])
            cap = caps[p["product_id"]]
            p |= {"capacity_if_pending_arrives": cap, "booked_covered_if_pending_arrives": cap >= p["booked_units"],
                  "gap_if_pending_arrives": max(0, check.demand[p["product_id"]] - cap)}
            parts.append(pending_line(repo, p, 0, coming[0].ingredient_id, who, named=True))
        else:
            parts.append(f"{who} aa gaya toh " + _and([f"{n} {_pl(repo, pid)}" for pid, n in caps.items()])
                         + " ban sakenge.")
    return urgent_line, " ".join(parts)


# ---- write flow --------------------------------------------------------------------------
def readback(repo: "BusinessRepository", data: dict[str, Any]) -> str:
    item_id = data["ingredient_id"]
    item = ingredient_name(repo, item_id)
    amount = qty(repo, item_id, data["amount"])
    what = amount if data.get("base_unit") == "piece" else f"{amount} {item}"
    if data["kind"] == "record_receipt":
        return (f"{data['supplier_name']} se {what} receive hua ({data['purchase_id']}), "
                f"record kar doon? {CONFIRM_PROMPT}")
    return (f"{what} {data['reason']} ke liye use hua, record kar doon? "
            f"Stock {qty(repo, item_id, data['stock_before'])} se {qty(repo, item_id, data['stock_after'])} ho jayega. "
            f"{CONFIRM_PROMPT}")


def _day(value: str, today: str) -> str:
    target = date.fromisoformat(value[:10])
    delta = (target - date.fromisoformat(today)).days
    return {0: "aaj", 1: "kal"}.get(delta, f"{target:%d %b}")


def order_readback(repo: "BusinessRepository", data: dict[str, Any], today: str) -> str:
    kind = data["kind"]
    if kind == "create_order":
        when = _day(data["fulfilment_date"], today) + (f" {data['fulfilment_time']} baje" if data.get("fulfilment_time") else "")
        warn = f" Dhyan dijiye: {data['possible_duplicate']} mein yahi order pehle se hai." if data.get("possible_duplicate") else ""
        new = " (naya customer)" if data.get("new_customer") else ""
        return (f"{data['customer_name']}{new} ka {_count(repo, data['product_id'], data['quantity'])} ka order "
                f"{when} ke liye add kar doon?{warn} {CONFIRM_PROMPT}")
    if kind == "update_order":
        changes = []
        if data.get("quantity") is not None:
            changes.append(f"quantity {data['old_quantity']} se {data['quantity']}")
        if data.get("fulfilment_date"):
            changes.append(f"date {_day(data['fulfilment_date'], today)}")
        if data.get("fulfilment_time"):
            changes.append(f"time {data['fulfilment_time']}")
        return f"{data['order_id']} ({data['customer_name']}) mein {_and(changes)} kar doon? {CONFIRM_PROMPT}"
    what = _and([_count(repo, line["product_id"], line["quantity"]) for line in data["lines"]])
    return (f"{data['order_id']} ({data['customer_name']}, {what}) cancel kar doon? Jo stock use ho chuka hai "
            f"woh wapas nahi aayega. {CONFIRM_PROMPT}")


def fulfilment(repo: "BusinessRepository", data: dict[str, Any]) -> str:
    """Demand vs capacity per product, then only the short ingredients (FulfilmentRisk as a dict)."""
    risk = FulfilmentRisk.model_validate(data)
    today = risk.today.isoformat()
    lines = ["Sirf andaaza hai, kuch record nahi kiya." if risk.hypothetical else ""]
    urgent, rest = shortfalls(repo, risk.target_date, today, [], risk)
    lines.append(urgent)
    day = _day(risk.target_date.isoformat(), today).capitalize()
    for p in risk.products:
        pl = _pl(repo, p.product_id)
        typical = (f"normal {risk.target_date:%A} ko {p.typical} bikte hain (pre-orders shamil)" if p.weeks_found
                   else "pichhli sales nahi hai")
        if risk.hypothetical and p.booked != p.booked_actual:
            line = (f"{day} abhi {p.booked_actual} {pl} confirmed hain; is andaaze mein kul {p.booked} ho jayenge, "
                    f"{typical}, toh demand {p.demand} hogi. Abhi {p.capacity_now} ban sakte hain")
        else:
            line = (f"{day} {p.booked} {pl} confirmed hain, {typical}, toh demand {p.demand} hai. "
                    f"Abhi {p.capacity_now} ban sakte hain")
        if p.gap_now == 0:
            line += ", sab cover."
        elif not p.booked_covered:
            line += (f": zaroori, {p.booked - p.capacity_now} {pl} nahi ban paayenge." if risk.hypothetical
                     else f": zaroori, {p.booked - p.capacity_now} confirmed {pl} nahi ban paayenge.")
        else:
            line += f", {p.gap_now} kam."
        lines.append(line)
    if risk.shortfalls:
        lines.append(rest)
    for product_id in risk.needs_config:
        lines.append(f"{product_name(repo, product_id).capitalize()} ki recipe set nahi hai, isliye uska hisaab nahi lagaya.")
    return " ".join(line for line in lines if line)


def confirmed(repo: "BusinessRepository", data: dict[str, Any]) -> str:
    if data.get("already_committed"):
        return "Yeh pehle hi record ho chuka hai, dobara kuch nahi badla."
    change = data["change"]
    if change["kind"] in ("create_order", "update_order", "cancel_order"):
        order = change["order"]
        today = data["fulfilment"]["today"]
        what = _and([_count(repo, line["product_id"], line["quantity"]) for line in order["lines"]])
        head = {
            "create_order": f"Ho gaya, {order['customer_name']} ka {what} ka order add kiya ({order['id']}), "
                            f"{_day(order['fulfilment_date'], today)} ke liye.",
            "update_order": f"Ho gaya, {order['id']} ab {what} ka hai, {_day(order['fulfilment_date'], today)} ke liye.",
            "cancel_order": f"Ho gaya, {order['id']} cancel kar diya. Jo stock use hua woh use hi rahega.",
        }[change["kind"]]
        return f"{head} {fulfilment(repo, data['fulfilment'])}".strip()
    if change["kind"] == "create_purchase_order":
        po = change["purchase_order"]
        return (f"Ho gaya, {po['supplier_name']} ka purchase order {po['id']} bana diya. "
                f"Stock mein tab judega jab delivery aayegi. {fulfilment(repo, data['fulfilment'])}").strip()
    if change["kind"] == "create_invoice":
        inv = change["invoice"]
        return f"Ho gaya, {inv['customer_name']} ka draft invoice {inv['id']} ban gaya. Tax configure nahi hai, GST nahi joda."
    item_id = change["ingredient_id"]
    item = ingredient_name(repo, item_id)
    if change["kind"] == "record_receipt":
        head = (f"Ho gaya, {change['supplier_name']} ka {qty(repo, item_id, change['received_now'])} receive record kiya. "
                f"Ab {item} stock {qty(repo, item_id, change['stock_after'])} hai.")
    else:
        head = f"Ho gaya, ab {item} stock {qty(repo, item_id, change['stock_after'])} hai."
    return f"{head} {impact(repo, data['impact'])}".strip()


def cancelled(was_pending: bool) -> str:
    return "Theek hai, cancel kar diya. Kuch nahi badla." if was_pending else "Cancel karne ke liye koi pending change nahi tha."


NOTHING_PENDING = "Abhi koi change confirm hone ke liye pending nahi hai."
EXPIRED = "Yeh change expire ho chuka hai, kuch nahi badla. Dobara boliye toh phir se confirm karenge."


def ask_quantity(repo: "BusinessRepository", ingredient_id: str) -> str:
    item = repo.get_ingredient(ingredient_id)
    example = {"ml": "'500 ml' ya '1 litre'", "piece": "'12 eggs' ya '20 pieces'"}.get(
        item.base_unit if item else "g", "'1.2 kilo' ya '200 gram'")
    return f"Kitna {ingredient_name(repo, ingredient_id)} use hua? Jaise {example} boliye."
NO_OPEN_PURCHASE = "Abhi koi open purchase nahi hai."
UNSUPPORTED = (
    "Yeh abhi samajh nahi aaya. Aise boliye: 'Aaj ka business update' ya '1.2 kilo butter use hua'. "
    "Free conversation ke liye Gemini key chahiye."
)


def failed(summary: str) -> str:
    return f"Yeh nahi ho paaya: {summary}"


# ---- explanation ----------------------------------------------------------------------------
def explain_risk(repo: "BusinessRepository", assessment: dict[str, Any]) -> str:
    if not assessment["products"]:
        return f"Kal ki koi demand {ingredient_name(repo, assessment['ingredient_id'])} par depend nahi karti."
    p = max(assessment["products"], key=lambda x: (not x["booked_covered"], x["gap_now"]))
    pl, weekday = _pl(repo, p["product_id"]), p["baseline"]["weekday"]
    item = ingredient_name(repo, assessment["ingredient_id"])
    typical = (f"Normal {weekday} ko {p['baseline_units']} bikte hain (pichhle {len(p['baseline']['samples'])} "
               f"{weekday} ka average), booked orders isi mein shamil hain, extra nahi.")

    # No risk: say so plainly instead of answering an objection nobody raised.
    if p["booked_covered"] and p["gap_now"] == 0:
        return (f"Kal {item} ka koi risk nahi: abhi {p['capacity_now']} ban sakte hain, jo {p['booked_units']} "
                f"booked aur normal demand ({p['baseline_units']}) dono cover karta hai.")

    parts = [f"Sahi, kal ke {p['booked_units']} booked {pl} ban jayenge." if p["booked_covered"]
             else f"Zaroori: {booked_shortfall(repo, p)}."]
    parts.append(f"{typical} Abhi {p['capacity_now']} hi ban sakte hain, toh lagbhag {p['gap_now']} kam."
                 if p["booked_covered"] else f"{typical} Normal demand se lagbhag {p['gap_now']} kam.")
    if assessment["pending"]:
        supplier = assessment["pending_purchases"][0]["supplier_name"] if assessment["pending_purchases"] else None
        parts.append(pending_line(repo, p, assessment["pending"], assessment["ingredient_id"], supplier))
    return " ".join(parts)


# ---- monitoring -----------------------------------------------------------------------------
def commitment_created(data: dict[str, Any]) -> str:
    when = _time(data["deadline"])
    if data["created"]:
        return (f"Theek hai. {data['supplier_name']} ki delivery ({data['purchase_id']}) monitor ho rahi hai. "
                f"Agar {when} tak record nahi hui, toh aapko alert milega.")
    return f"{data['purchase_id']} pehle se monitor ho raha hai; {when} tak record nahi hua toh alert milega."


def check_report(data: dict[str, Any]) -> str:
    if data["alerts"]:
        return " ".join(a["message"] for a in data["alerts"])
    if data["satisfied"]:
        return "Delivery time par record ho gayi, isliye koi alert nahi."
    if data["waiting"]:
        return "Abhi deadline nahi aayi, monitoring chal rahi hai."
    return "Abhi koi active monitoring nahi hai."


def missed_delivery_alert(
    repo: "BusinessRepository", commitment: "Commitment", purchase, worst: dict[str, Any] | None
) -> tuple[str, str]:
    """(title, message). Says 'confirm nahi hui' (unconfirmed), never that the delivery failed."""
    item = ingredient_name(repo, purchase.ingredient_id)
    q = lambda value: qty(repo, purchase.ingredient_id, value)  # noqa: E731
    partial = (f" ({q(purchase.ordered_g)} mein se sirf {q(purchase.received_g)} record hua)"
               if purchase.received_g else "")
    parts = [f"{purchase.supplier_name} se {q(purchase.outstanding_g)} {item} ki delivery ({purchase.id}, "
             f"{_time(commitment.deadline)} tak aani thi) abhi tak confirm nahi hui{partial}."]
    if worst is not None:
        pl = product_name(repo, worst["product_id"], plural=True)
        booked = f"kal ke {worst['booked_units']} booked {pl}"
        if not worst["booked_covered"]:
            parts.append(f"Zaroori: current stock se {booked_shortfall(repo, worst)}.")
            parts.append("Delivery aa gayi toh saare booked orders ho jayenge." if worst["booked_covered_if_pending_arrives"]
                         else "Delivery aa bhi gayi toh booked orders poore nahi honge, extra "
                              f"{ingredient_name(repo, worst['binding_ingredient'])} ka intezaam karna padega.")
        elif worst["gap_now"] > 0:
            parts.append(f"Stock se {booked} ho jayenge, lekin normal {worst['baseline']['weekday']} "
                         f"ke hisaab se lagbhag {worst['gap_now']} {pl} kam pad sakte hain.")
        else:
            parts.append("Kal ki normal demand cover hai.")
    parts.append("Kya delivery aa gayi?")
    title = f"{purchase.supplier_name} {item} delivery confirm nahi hui"
    return title, " ".join(parts)
