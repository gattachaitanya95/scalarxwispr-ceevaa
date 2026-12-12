import type { DemoState, Ingredient, Outlook } from "../lib/api";
import { clockTime, dayLabel, quantity } from "../lib/format";
import { TruckIcon } from "./Icons";

const STATUS = {
  ok: { label: "On track", cls: "bg-ok-soft text-ok" },
  baseline_at_risk: { label: "Short of typical demand", cls: "bg-warn-soft text-warn" },
  bookings_at_risk: { label: "Bookings at risk", cls: "bg-crit-soft text-crit" },
} as const;

const ORDER_STATUS: Record<string, { label: string; cls: string }> = {
  fulfilled: { label: "Completed", cls: "bg-ok-soft text-ok" },
  ready: { label: "Ready for pickup", cls: "bg-info-soft text-info" },
  confirmed: { label: "Confirmed", cls: "bg-surface text-muted" },
};

function amount(state: DemoState, ingredientId: string, value: number) {
  const item = state.inventory.find((i) => i.id === ingredientId);
  return item ? quantity(value, item.base_unit, item.name) : String(value);
}

function itemAmount(i: Ingredient, value = i.on_hand) {
  return quantity(value, i.base_unit, i.name);
}

function productName(state: DemoState, id: string) {
  const name = state.products.find((p) => p.id === id)?.name ?? id;
  return name.replace(/\s*\(.*\)/, "");
}

/** Short label for order rows ("Vanilla Butter Cupcake" -> "cupcake"), so rows do not wrap. */
export function shortProduct(name: string): string {
  const words = name.replace(/\s*\(.*\)/, "").trim().split(/\s+/);
  return (words.length > 2 ? words.slice(-1) : words).join(" ").toLowerCase();
}

/** Capacity vs demand on one scale: solid = makeable now, light = if pending delivery arrives. */
function CapacityBar({ o }: { o: Outlook }) {
  const max = Math.max(o.capacity_if_pending_arrives, o.baseline_units, o.booked_units, 1) * 1.08;
  const pct = (v: number) => `${Math.min(100, (v / max) * 100)}%`;
  const nowColor = o.status === "ok" ? "bg-ok" : o.status === "bookings_at_risk" ? "bg-crit" : "bg-warn";
  return (
    <div className="mt-3">
      <div className="relative h-7 overflow-hidden rounded-lg bg-surface-2">
        <div className="absolute inset-y-0 left-0 bg-ok/25" style={{ width: pct(o.capacity_if_pending_arrives) }} />
        <div className={`absolute inset-y-0 left-0 ${nowColor}`} style={{ width: pct(o.capacity_now) }} />
        <Marker at={pct(o.booked_units)} label={`Booked ${o.booked_units}`} />
        <Marker at={pct(o.baseline_units)} label={`Typical ${o.baseline_units}`} strong />
      </div>
      <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted">
        <span className="inline-flex items-center gap-1"><span className={`h-2 w-2 rounded-sm ${nowColor}`} /> Can make now</span>
        <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-sm bg-ok/25" /> If pending delivery arrives</span>
      </div>
    </div>
  );
}

function Marker({ at, label, strong = false }: { at: string; label: string; strong?: boolean }) {
  return (
    <div className="absolute inset-y-0" style={{ left: at }} title={label}>
      <div className={`h-full ${strong ? "w-0.5 bg-ink" : "w-px bg-ink/60 [background-image:linear-gradient(to_bottom,transparent_50%,rgb(var(--surface-2))_50%)] [background-size:1px_4px]"}`} />
    </div>
  );
}

export function BusinessPanel({ state }: { state: DemoState }) {
  const tomorrow = state.outlook.find((o) => o.product_id === "cupcake") ?? state.outlook[0];
  const butter = state.inventory.find((i) => i.id === "butter");
  const others = state.inventory.filter((i) => i.id !== "butter");
  const watched = new Set(state.commitments.filter((c) => c.status === "active").map((c) => c.purchase_id));

  const short = new Set((state.risks ?? []).map((r) => r.item));
  const open = state.purchases.filter((p) => p.outstanding_g > 0 && p.status !== "cancelled");
  const done = state.purchases.filter((p) => !(p.outstanding_g > 0 && p.status !== "cancelled"));
  return (
    <div className="space-y-3">
      {state.risk?.text && (
        <section className={`rounded-xl p-3 text-sm leading-relaxed ${state.risk.level === "typical_short" ? "bg-warn-soft" : "bg-crit-soft"}`} role="status">
          <div className={`label mb-1 ${state.risk.level === "typical_short" ? "text-warn" : "text-crit"}`}>
            {state.risk.level === "urgent" ? "Today's orders at risk" : "Risk for tomorrow"}
          </div>
          <p className="text-ink">{state.risk.text}</p>
        </section>
      )}
      {tomorrow && (
        <section className="card p-4">
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="label">Tomorrow · {dayLabel(tomorrow.target_date)}</div>
              <h3 className="mt-0.5 text-base font-bold">{productName(state, tomorrow.product_id)}s</h3>
            </div>
            <span className={`chip ${STATUS[tomorrow.status].cls}`}>{STATUS[tomorrow.status].label}</span>
          </div>
          <dl className="mt-3 grid grid-cols-3 gap-2 text-center">
            {[
              ["Can make", tomorrow.capacity_now, tomorrow.status === "ok" ? "text-ok" : tomorrow.status === "bookings_at_risk" ? "text-crit" : "text-warn"],
              ["Typical", tomorrow.baseline_units, "text-ink"],
              ["Booked", tomorrow.booked_units, "text-ink"],
            ].map(([label, value, cls]) => (
              <div key={label as string} className="rounded-xl bg-surface-2 py-2">
                <dd className={`text-2xl font-bold tabular-nums ${cls}`}>{value}</dd>
                <dt className="text-[11px] text-muted">{label}</dt>
              </div>
            ))}
          </dl>
          <CapacityBar o={tomorrow} />
          <p className="mt-2 text-xs text-muted">
            Typical = mean of the last {tomorrow.baseline.samples.length} {tomorrow.baseline.weekday}s (
            {[...tomorrow.baseline.samples].sort((a, b) => a.date.localeCompare(b.date)).map((s) => s.quantity).join(", ")}
            ), already including pre-orders. Limited by <b>{tomorrow.binding_ingredient}</b>.
          </p>
        </section>
      )}

      {butter && (
        <section className="card p-4">
          <div className="label">Inventory</div>
          <div className="mt-1 flex items-baseline justify-between">
            <h3 className="text-base font-bold">Butter</h3>
            <span className="text-xl font-bold tabular-nums">{itemAmount(butter)}</span>
          </div>
          <div className="mt-1 text-[11px] text-muted">
            {short.has("butter") ? <span className="text-crit">Short for tomorrow's orders · </span> : null}
            On hand now; deliveries count only once received
          </div>
          <ul className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
            {others.map((i) => (
              <li key={i.id} className="flex justify-between">
                <span className="text-muted">{i.name.replace(/\s*\(.*\)/, "")}</span>
                <span className={`tabular-nums ${short.has(i.id) ? "text-crit" : ""}`}>{itemAmount(i)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="card p-4">
        <div className="label mb-2">Supplier deliveries · {open.length} open</div>
        <ul className="space-y-2">
          {[...open, ...done].map((p) => (
            <li key={p.id} className="flex items-center gap-3 rounded-xl bg-surface-2 px-3 py-2">
              <TruckIcon className="h-4 w-4 text-muted" />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-semibold">{p.supplier_name}</div>
                <div className="text-[11px] text-muted">
                  {amount(state, p.ingredient_id, p.ordered_g)} {p.ingredient_id} · {p.id} · due {dayLabel(p.expected_at)}, {clockTime(p.expected_at)}
                  {p.outstanding_g > 0 && p.received_g > 0 ? ` · ${amount(state, p.ingredient_id, p.outstanding_g)} still to come` : ""}
                </div>
              </div>
              <div className="flex flex-col items-end gap-1">
                <span
                  className={`chip !py-0.5 ${
                    p.status === "received" ? "bg-ok-soft text-ok" : p.status === "partial" ? "bg-warn-soft text-warn" : "bg-surface text-muted"
                  }`}
                >
                  {p.status === "pending" ? "Not received" : p.status}
                </span>
                {watched.has(p.id) && <span className="chip !py-0.5 bg-info-soft text-info">Watching</span>}
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section className="card p-4">
        <div className="label mb-2">Today's orders · {dayLabel(state.clock.today)}</div>
        <ul className="divide-y divide-line text-sm">
          {state.orders_today.map((o) => (
            <li key={o.id} className="flex items-center justify-between gap-2 py-1.5">
              <span className="min-w-0">{o.customer}</span>
              <span className="flex shrink-0 items-center gap-2">
                <span className="tabular-nums text-muted">
                  {o.quantity} × {shortProduct(productName(state, o.product_id))}
                </span>
                {ORDER_STATUS[o.status] && (
                  <span className={`chip !py-0.5 text-[10px] ${ORDER_STATUS[o.status].cls}`}>{ORDER_STATUS[o.status].label}</span>
                )}
              </span>
            </li>
          ))}
        </ul>
      </section>

      {state.orders_tomorrow.length > 0 && (
        <section className="card p-4">
          <div className="label mb-2">
            Tomorrow's orders · {state.orders_tomorrow.reduce((n, o) => n + o.quantity, 0)} items confirmed
          </div>
          <ul className="divide-y divide-line text-sm">
            {state.orders_tomorrow.map((o) => (
              <li key={`${o.id}-${o.product_id}`} className="flex items-start justify-between gap-3 py-1.5">
                <span className="min-w-0">
                  <span className="block">{o.customer}</span>
                  <span className="block text-[11px] text-muted">{o.id}{o.fulfilment_time ? ` · ${o.fulfilment_time}` : ""}</span>
                </span>
                <span className="text-right tabular-nums text-muted">
                  {o.quantity} × {shortProduct(productName(state, o.product_id))}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {state.movements.length > 0 && (
        <section className="card p-4">
          <div className="label mb-2">Stock log</div>
          <ul className="space-y-1 text-xs">
            {[...state.movements].reverse().slice(0, 5).map((m) => (
              <li key={m.id} className="flex justify-between gap-2">
                <span className="truncate text-muted">
                  {clockTime(m.created_at)} · {m.reason.replace(/_/g, " ")}
                </span>
                <span className={`tabular-nums ${m.delta < 0 ? "text-crit" : "text-ok"}`}>
                  {m.delta > 0 ? "+" : "−"}
                  {amount(state, m.ingredient_id, Math.abs(m.delta))} {m.ingredient_id} → {amount(state, m.ingredient_id, m.stock_after)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {(state.invoices?.length ?? 0) > 0 && (
        <section className="card p-4">
          <div className="label mb-2">Invoice drafts</div>
          <ul className="space-y-2 text-sm">
            {state.invoices!.map((i) => (
              <li key={i.id} className="flex items-center justify-between gap-2 rounded-xl bg-surface-2 px-3 py-2">
                <span className="min-w-0">
                  <span className="block font-semibold">{i.customer_name}</span>
                  <span className="block text-[11px] text-muted">{i.id} · order {i.sales_order_id} · {i.status}, not sent · no GST</span>
                </span>
                <span className="flex shrink-0 items-center gap-2">
                  <span className="tabular-nums">₹{Number(i.subtotal).toLocaleString("en-IN")}</span>
                  <a href={`/api/invoices/${i.id}/pdf`} target="_blank" rel="noreferrer"
                    className="chip !py-0.5 bg-surface text-accent hover:underline">PDF</a>
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <p className="px-1 text-[11px] text-muted">
        Data source:{" "}
        {state.capabilities.business_data_provider === "local"
          ? "local SQLite snapshot (seeded from CSV, same tabs as the Google Sheet)"
          : state.capabilities.business_data_provider}{" "}
        · updates live
      </p>
    </div>
  );
}
