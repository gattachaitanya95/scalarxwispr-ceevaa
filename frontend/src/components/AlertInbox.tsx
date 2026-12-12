import type { Alert, Commitment, Purchase } from "../lib/api";
import { clockTime, dayLabel } from "../lib/format";

const DOT = { critical: "bg-crit", warning: "bg-warn", info: "bg-info" } as const;

/** Deliveries Ceevaa is watching right now: each becomes an alert if it is not received in time. */
export function WatchList({ commitments, purchases, risks = [] }: {
  commitments: Commitment[]; purchases: Purchase[]; risks?: { item: string; short: string; target_date: string }[];
}) {
  const active = commitments.filter((c) => c.status === "active");
  if (active.length === 0 && risks.length === 0) return null;
  return (
    <section className="mb-4">
      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Watching</h3>
      <ul className="space-y-2">
        {risks.map((r) => (
          <li key={`${r.target_date}:${r.item}`} className="rounded-xl border border-line bg-surface p-3">
            <div className="flex items-center gap-2">
              <span className="h-2 w-2 shrink-0 rounded-full bg-warn" />
              <span className="text-sm font-semibold">Shortfall · {r.item}</span>
            </div>
            <p className="mt-1.5 text-sm leading-relaxed">
              {r.short} short for {dayLabel(r.target_date)} · re-checked after every change
            </p>
          </li>
        ))}
        {active.map((c) => {
          const p = purchases.find((x) => x.id === c.purchase_id);
          return (
            <li key={c.id} className="rounded-xl border border-line bg-surface p-3">
              <div className="flex items-center gap-2">
                <span className="h-2 w-2 shrink-0 rounded-full bg-info" />
                <span className="text-sm font-semibold">{c.supplier_name} · {c.purchase_id}</span>
              </div>
              <p className="mt-1.5 text-sm leading-relaxed">
                {p ? `${formatQty(p.outstanding_g, p.ingredient_id)} ${p.ingredient_id} · ` : ""}
                alert if not received by {clockTime(c.deadline)}, {dayLabel(c.deadline)}
              </p>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function formatQty(value: number, item: string): string {
  if (item === "eggs") return `${value}`;
  return value >= 1000 ? `${value / 1000} ${item === "milk" ? "L" : "kg"}` : `${value} ${item === "milk" ? "ml" : "g"}`;
}

/** Persisted in-app notifications: alerts survive a closed session and show on the next visit. */
/** What the card shows: a risk alert's own message (the engine's risk sentence); a delivery alert's engine
 * wording. Never the instructions the voice model gets. */
export function alertText(a: Alert): string {
  if (a.data?.kind === "risk") return a.message;
  return (a.data?.message_en as string | undefined) ?? a.message;
}

export function AlertList({ alerts, onRead, watching = false }: { alerts: Alert[]; onRead: (id: number) => void; watching?: boolean }) {
  if (alerts.length === 0) {
    return (
      <p className="py-8 text-center text-sm text-muted">
        {watching
          ? "No alerts yet. A watched delivery that is not received in time shows up here."
          : "No alerts yet. Ask Ceevaa to watch a delivery, then use “Jump past delivery deadline” in Demo."}
      </p>
    );
  }
  return (
    <ul className="space-y-2">
      {alerts.map((a) => (
        <li key={a.id} className={`rounded-xl border border-line bg-surface p-3 ${a.read_at ? "opacity-70" : ""}`}>
          <div className="flex items-center gap-2">
            <span className={`h-2 w-2 shrink-0 rounded-full ${DOT[a.severity]}`} />
            <span className="text-sm font-semibold">{a.title}</span>
          </div>
          {/* The engine's own words (the same facts Ceevaa speaks); older alerts fall back to their message. */}
          <p className="mt-1.5 text-sm leading-relaxed">{alertText(a)}</p>
          <div className="mt-2 flex items-center justify-between text-xs text-muted">
            <span>
              {dayLabel(a.created_at)}, {clockTime(a.created_at)}
              {typeof a.data?.purchase_id === "string" && <> · {a.data.purchase_id as string}</>}
            </span>
            {a.read_at ? <span>{a.data?.told_in_reply ? "Told in the reply" : "Handled"}</span> : (
              <button className="font-semibold text-accent hover:underline" onClick={() => onRead(a.id)}>Mark as read</button>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}
