"""Risk watch (decision 14): after every business change and clock move, re-check today's unmade orders
and tomorrow's demand. A shortfall that is new, or larger than the one last alerted, raises one alert; the
same shortfall never alerts twice; it is marked resolved once the shortage is 0.

The alert text is the fulfilment engine's own SAY FIRST line (agent/situation.py), never a template with
numbers of its own.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from ..agent.format import day_name, ingredient_name, join_list, qty
from ..agent.situation import situation
from ..domain.fulfilment import assess_fulfilment
from ..storage.state import Alert

if TYPE_CHECKING:
    from ..deps import Services


def _state(svc: "Services", key: str):
    return svc.db.one("SELECT * FROM risk_watch WHERE watch_key = ?", (key,))


def check_risk(svc: "Services", as_of: datetime | None = None, told_in_reply: bool = False) -> list[Alert]:
    """Alerts raised now (at most one per check: all new or larger shortfalls for the day, together).

    told_in_reply: the owner made this change in a conversation whose reply already stated the risk, so the
    alert is filed for the inbox but not read out again."""
    as_of = as_of or svc.clock.now()
    today = svc.clock.today()
    target = today + timedelta(days=1)
    risk = assess_fulfilment(svc.repo, today, target)
    repo = svc.repo

    worse = []
    current = {s.ingredient_id: s for s in risk.shortfalls}
    for item, s in current.items():
        key = f"{target.isoformat()}:{item}"
        row = _state(svc, key)
        if row is None or row["status"] == "resolved" or s.short > row["short"]:
            worse.append(s)
    # Shortfalls that are gone are resolved, so they can alert again if they come back.
    for row in svc.db.query("SELECT * FROM risk_watch WHERE target_date = ? AND status = 'open'", (target.isoformat(),)):
        if row["ingredient_id"] not in current:
            svc.db.execute("UPDATE risk_watch SET status = 'resolved', short = 0, updated_at = ? WHERE watch_key = ?",
                           (as_of.isoformat(), row["watch_key"]))
    if not worse:
        # A smaller shortfall is remembered as the new baseline, so growing back to it alerts again.
        for item, s in current.items():
            svc.db.execute("UPDATE risk_watch SET short = ?, updated_at = ? WHERE watch_key = ? AND short > ?",
                           (s.short, as_of.isoformat(), f"{target.isoformat()}:{item}", s.short))
        return []

    said = situation(svc, risk)
    items = join_list([f"{ingredient_name(repo, s.ingredient_id)} {qty(repo, s.ingredient_id, s.short)}" for s in worse])
    day = day_name(target, today)
    title = f"Shortfall for {day}: {items}"
    severity = "critical" if said.level in ("urgent", "booked_short") else "warning"
    message = said.say_first + (f" {said.next_step}" if said.next_step and not said.next_step.startswith("Nothing")
                                else "")
    stamp = "+".join(f"{s.ingredient_id}{s.short}" for s in worse)
    alert = svc.alerts.create_once(
        alert_key=f"risk:{target.isoformat()}:{stamp}",
        commitment_id=None,
        severity=severity,
        title=title,
        message=said.say_first,
        data={
            "kind": "risk",
            "message_en": f"New shortfall for {day}: {items}. {message}",
            "told_in_reply": told_in_reply,
            "target_date": target.isoformat(),
            "shortfalls": {s.ingredient_id: s.short for s in worse},
            "source_refs": ["inventory_items:*", "product_requirements:*", f"sales_orders@{target.isoformat()}",
                            "sales_history:*"],
        },
        at=as_of,
    )
    if alert and told_in_reply:
        svc.alerts.mark_read(alert.id, as_of)  # already said in the reply: filed as handled
        alert = svc.alerts.get(alert.id) or alert
    for s in current.values():
        svc.db.execute(
            "INSERT INTO risk_watch (watch_key, target_date, ingredient_id, short, status, alert_id, updated_at) "
            "VALUES (?, ?, ?, ?, 'open', ?, ?) ON CONFLICT(watch_key) DO UPDATE SET short = excluded.short, "
            "status = 'open', alert_id = COALESCE(excluded.alert_id, risk_watch.alert_id), updated_at = excluded.updated_at",
            (f"{target.isoformat()}:{s.ingredient_id}", target.isoformat(), s.ingredient_id, s.short,
             alert.id if alert and s in worse else None, as_of.isoformat()),
        )
    return [alert] if alert else []


def risk_status(svc: "Services") -> list[dict]:
    """Open shortfalls being watched (for the Alerts tab)."""
    return [dict(r) for r in svc.db.query("SELECT * FROM risk_watch WHERE status = 'open' ORDER BY target_date")]
