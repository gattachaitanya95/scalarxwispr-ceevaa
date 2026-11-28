"""Owner-facing Hindi-English (Roman script) replies, rendered from structured tool data.

Tool summaries stay in English: they are canonical facts the live AI model reads and
re-phrases in the owner's language. In keyless mode these templates speak to the
owner directly. Every number comes from the tool data; nothing is computed here.
Phrasing avoids gendered verbs for Ceevaa.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .format import clock_time, grams, ingredient_name, join_list, product_name

if TYPE_CHECKING:
    from ..business_data.base import BusinessRepository
    from ..storage.state import Commitment

from datetime import datetime

LANGUAGE = "hi-en"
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
        items = _and([_count(repo, o["product_id"], o["quantity"]) for o in orders])
        parts.append(f"Aaj ke liye {len(orders)} confirmed orders hain: {items}.")
    else:
        parts.append("Aaj koi confirmed order nahi hai.")
    if data["tomorrow_booked"]:
        booked = _and([_count(repo, pid, n) for pid, n in data["tomorrow_booked"].items()])
        parts.append(f"Kal ke liye {booked} booked hain.")
    butter = next((i for i in data["inventory"] if i["id"] == "butter"), None)
    if butter:
        parts.append(f"Butter stock abhi {grams(butter['stock_g'])} hai.")
    for po in data["incoming"]:
        outstanding = po["ordered_g"] - po["received_g"]
        day = "aaj" if po["expected_at"][:10] == data["date"] else "kal"
        parts.append(
            f"{po['supplier_name']} se {grams(outstanding)} {ingredient_name(repo, po['ingredient_id'])} "
            f"{day} {_time(po['expected_at'])} tak aana hai (abhi receive nahi hua)."
        )
    if data["low_stock"]:
        parts.append("Reorder level se neeche: " + _and([ingredient_name(repo, i) for i in data["low_stock"]]) + ".")
    if data["risks"]:
        # Unmet bookings first: they are the most urgent fact of the day.
        for r in sorted(data["risks"], key=lambda r: r["booked_covered"]):
            limit = ingredient_name(repo, r["binding_ingredient"])
            if not r["booked_covered"]:
                parts.append(f"Zaroori: {booked_shortfall(repo, r)}, {limit} ki wajah se.")
            else:
                parts.append(
                    f"Dhyan dijiye: kal {product_name(repo, r['product_id'])} ki capacity sirf {r['capacity_now']} hai, "
                    f"jabki normal {r['baseline']['weekday']} demand {r['baseline_units']} hai ({limit} ki wajah se)."
                )
    else:
        parts.append("Kal ki normal demand ke liye koi ingredient shortage nahi hai, abhi kuch karne ki zaroorat nahi.")
    return " ".join(parts)


# ---- impact -----------------------------------------------------------------------------
def booked_shortfall(repo: "BusinessRepository", p: dict[str, Any]) -> str:
    """'kal ke 24 booked cupcakes mein se abhi sirf 20 ban paayenge (4 kam)'"""
    return (f"kal ke {p['booked_units']} booked {_pl(repo, p['product_id'])} mein se abhi sirf "
            f"{p['capacity_now']} ban paayenge ({p['booked_shortfall']} kam)")


def pending_line(repo: "BusinessRepository", p: dict[str, Any], pending_g: int, supplier: str | None = None) -> str:
    """What the unreceived delivery would change. Only meaningful when there is a gap."""
    pl = _pl(repo, p["product_id"])
    who = f"{supplier} ka pending {grams(pending_g)}" if supplier else f"pending {grams(pending_g)}"
    cap = p["capacity_if_pending_arrives"]
    if not p["booked_covered_if_pending_arrives"]:
        return (f"Agar {who} aa bhi jaye, toh capacity {cap} hogi, phir bhi booked orders poore nahi honge, "
                f"isliye extra {ingredient_name(repo, p['binding_ingredient'])} ka intezaam karna padega.")
    if p["gap_if_pending_arrives"] == 0:
        return f"Agar {who} aa jaata hai, toh capacity {cap} ho jayegi aur gap khatam ho jayega."
    if not p["booked_covered"]:
        return (f"Agar {who} aa jaata hai, toh capacity {cap} ho jayegi: saare booked orders ho jayenge, "
                f"lekin normal demand se phir bhi {p['gap_if_pending_arrives']} {pl} kam padenge.")
    return f"Agar {who} aa jaata hai, toh capacity {cap} ho jayegi, phir bhi {p['gap_if_pending_arrives']} {pl} kam padenge."


def impact(repo: "BusinessRepository", assessment: dict[str, Any]) -> str:
    item = ingredient_name(repo, assessment["ingredient_id"])
    lines: list[str] = []
    for p in assessment["products"]:
        pid = p["product_id"]
        per_unit = next(
            (r.grams_per_unit for r in repo.get_recipe(pid) if r.ingredient_id == assessment["ingredient_id"]), None
        )
        lines.append(
            f"Pichhle {len(p['baseline']['samples'])} {p['baseline']['weekday']} ko {product_name(repo, pid)} ki total "
            f"sale average {p['baseline_units']} rahi. Har {product_name(repo, pid)} mein {per_unit} g {item} lagta hai, "
            f"isliye abhi aap {p['capacity_now']} bana sakte hain."
        )
        if not p["booked_covered"]:
            lines.append(
                f"Dhyan dijiye: {booked_shortfall(repo, p)}. Normal {p['baseline']['weekday']} demand ke hisaab se "
                f"lagbhag {p['gap_now']} {_pl(repo, pid)} kam pad sakte hain."
            )
        elif p["gap_now"] > 0:
            lines.append(
                f"Kal ke {p['booked_units']} booked {_pl(repo, pid)} ho jayenge, lekin agar demand normal rahi toh "
                f"lagbhag {p['gap_now']} {_pl(repo, pid)} kam pad sakte hain."
            )
        else:
            lines.append("Isse booked orders aur normal demand dono cover ho jaate hain.")
        # The pending delivery only matters to the owner when there is a gap for it to close.
        if assessment["pending_g"] and p["gap_now"] > 0:
            lines.append(pending_line(repo, p, assessment["pending_g"]))
    return " ".join(lines)


# ---- write flow --------------------------------------------------------------------------
def readback(repo: "BusinessRepository", data: dict[str, Any]) -> str:
    item = ingredient_name(repo, data["ingredient_id"])
    if data["kind"] == "record_receipt":
        return (f"{data['supplier_name']} se {grams(data['grams'])} {item} receive hua ({data['purchase_id']}), "
                f"record kar doon? {CONFIRM_PROMPT}")
    return (f"{grams(data['grams'])} {item} {data['reason']} ke liye use hua, record kar doon? "
            f"Stock {grams(data['stock_before_g'])} se {grams(data['stock_after_g'])} ho jayega. {CONFIRM_PROMPT}")


def confirmed(repo: "BusinessRepository", data: dict[str, Any]) -> str:
    if data.get("already_committed"):
        return "Yeh pehle hi record ho chuka hai, dobara kuch nahi badla."
    change = data["change"]
    if change["kind"] == "record_receipt":
        item = ingredient_name(repo, change["ingredient_id"])
        head = (f"Ho gaya. {change['supplier_name']} se {grams(change['received_now_g'])} receive record kar diya, "
                f"ab {item} stock {grams(change['stock_after_g'])} hai.")
    else:
        item = ingredient_name(repo, change["ingredient_id"])
        head = f"Ho gaya. {grams(change['consumed_g'])} {item} use record kar diya, ab stock {grams(change['stock_after_g'])} hai."
    return f"{head} {impact(repo, data['impact'])}".strip()


def cancelled(was_pending: bool) -> str:
    return "Theek hai, cancel kar diya. Kuch nahi badla." if was_pending else "Cancel karne ke liye koi pending change nahi tha."


NOTHING_PENDING = "Abhi koi change confirm hone ke liye pending nahi hai."
EXPIRED = "Yeh change expire ho chuka hai, kuch nahi badla. Dobara boliye toh phir se confirm karenge."


def ask_quantity(repo: "BusinessRepository", ingredient_id: str) -> str:
    return f"Kitna {ingredient_name(repo, ingredient_id)} use hua? Jaise '1.2 kilo' ya '200 gram' boliye."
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
    pl = _pl(repo, p["product_id"])
    samples = sorted(p["baseline"]["samples"], key=lambda s: s["date"])
    values = ", ".join(str(s["quantity"]) for s in samples)
    weekday = p["baseline"]["weekday"]
    item = ingredient_name(repo, assessment["ingredient_id"])
    baseline_note = (f"{p['baseline_units']} ka figure pichhle {len(samples)} {weekday} ki total sale ka average hai "
                     f"({values}), jismein walk-in aur pre-order dono shamil hain.")

    # No risk: say so plainly instead of answering an objection nobody raised.
    if p["booked_covered"] and p["gap_now"] == 0:
        return (f"Kal ke liye {item} ka koi risk nahi hai. Abhi capacity {p['capacity_now']} hai, jo kal ke "
                f"{p['booked_units']} booked {pl} aur normal {weekday} demand ({p['baseline_units']}) dono cover "
                f"karti hai. {baseline_note}")

    parts = []
    if p["booked_covered"]:
        parts.append(f"Sahi baat hai: kal ke {p['booked_units']} booked {pl} confirmed hain aur ban jayenge "
                     f"(abhi capacity {p['capacity_now']} hai).")
    else:
        parts.append(f"Dhyan dijiye: {booked_shortfall(repo, p)}, aur normal {weekday} ke hisaab se lagbhag "
                     f"{p['gap_now']} {pl} kam pad sakte hain.")
    parts.append(f"{baseline_note} Yeh {p['baseline_units']} extra orders nahi hain, booked {pl} already isi mein "
                 f"count hain.")
    if assessment["pending_g"]:
        supplier = assessment["pending_purchases"][0]["supplier_name"] if assessment["pending_purchases"] else None
        if p["gap_if_pending_arrives"] == 0:
            parts.append(f"{supplier or 'Supplier'} ka pending {grams(assessment['pending_g'])} aa gaya toh capacity "
                         f"{p['capacity_if_pending_arrives']} ho jayegi, toh shayad extra kharidne ki zaroorat na pade.")
        else:
            parts.append(pending_line(repo, p, assessment["pending_g"], supplier))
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
    partial = (f" ({grams(purchase.ordered_g)} mein se sirf {grams(purchase.received_g)} record hua)"
               if purchase.received_g else "")
    parts = [f"{purchase.supplier_name} se {grams(purchase.outstanding_g)} {item} ki delivery ({purchase.id}, "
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
            parts.append(f"Aapka current stock {booked} cover karta hai, lekin normal {worst['baseline']['weekday']} "
                         f"ke hisaab se lagbhag {worst['gap_now']} {pl} kam pad sakte hain.")
        else:
            parts.append(f"Current stock se kal ki normal {product_name(repo, worst['product_id'])} demand cover ho jaati hai.")
    parts.append("Kya delivery aa gayi?")
    title = f"{purchase.supplier_name} {item} delivery confirm nahi hui"
    return title, " ".join(parts)
