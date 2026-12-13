import type { DemoState, Ingredient } from "../lib/api";
import { clockTime, dayLabel, quantity } from "../lib/format";
import { TruckIcon } from "./Icons";
import type { RecordKind } from "./Records";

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

/** In a list that already names the item: "182", not "182 eggs"; weights and volumes keep their unit. */
function bareAmount(i: Ingredient, value = i.on_hand) {
  return i.base_unit === "piece" ? value.toLocaleString("en-IN") : itemAmount(i, value);
}

/** "3 kg butter", but "180 eggs" (a counted amount already names the item). */
function deliveryAmount(state: DemoState, ingredientId: string, value: number) {
  const item = state.inventory.find((i) => i.id === ingredientId);
  const text = amount(state, ingredientId, value);
  return item?.base_unit === "piece" ? text : `${text} ${(item?.name ?? ingredientId).replace(/\s*\(.*\)/, "").toLowerCase()}`;
}

function productName(state: DemoState, id: string) {
  const name = state.products.find((p) => p.id === id)?.name ?? id;
  return name.replace(/\s*\(.*\)/, "");
}

/** Label for order rows: the size in brackets dropped ("Red Velvet Cake (1 kg)" -> "red velvet cake"); the
 * two long story names shortened ("Vanilla Butter Cupcake" -> "cupcake"), so rows do not wrap. */
const SHORT_NAMES: Record<string, string> = { "vanilla butter cupcake": "cupcake" };
export function shortProduct(name: string): string {
  const plain = name.replace(/\s*\(.*\)/, "").trim().toLowerCase();
  return SHORT_NAMES[plain] ?? plain;
}

/** A card heading with a pop-out that opens the full list in the Records tab. */
function CardHead({ title, onOpen, openLabel }: { title: string; onOpen?: () => void; openLabel: string }) {
  return (
    <div className="mb-2 flex items-center justify-between gap-2">
      <div className="label">{title}</div>
      {onOpen && (
        <button onClick={onOpen} aria-label={openLabel} title={openLabel}
          className="-m-1 rounded-md p-1 text-muted hover:bg-surface-2 hover:text-ink">
          <svg viewBox="0 0 16 16" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M9 3h4v4M13 3 7.5 8.5M12 9.5V12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1h2.5" />
          </svg>
        </button>
      )}
    </div>
  );
}

/** What is at risk and how it can be averted, as the engine words it (the same result the voice reads). */
function RiskBanner({ state }: { state: DemoState }) {
  const risk = state.risk;
  if (!risk) return null;
  if (risk.level === "ok") {
    return risk.ok_text ? (
      <section className="rounded-xl bg-ok-soft p-3 text-sm text-ink" role="status">
        <span className="font-semibold text-ok">✓ </span>{risk.ok_text}
      </section>
    ) : null;
  }
  const warn = risk.level === "typical_short";
  return (
    <section className={`rounded-xl p-3 text-sm leading-relaxed ${warn ? "bg-warn-soft" : "bg-crit-soft"}`} role="status">
      <div className={`label mb-1 ${warn ? "text-warn" : "text-crit"}`}>
        {risk.level === "urgent" ? "Today's orders at risk" : "Risk for tomorrow"}
      </div>
      <ul className="list-disc space-y-0.5 pl-5 text-ink">
        {(risk.points ?? []).map((p) => <li key={p}>{p}</li>)}
      </ul>
      {(risk.fixes?.length ?? 0) > 0 && (
        <>
          <div className="label mb-1 mt-2.5 text-ink">How to avert it</div>
          <ul className="list-disc space-y-0.5 pl-5 text-ink">
            {risk.fixes!.map((f) => <li key={f}>{f}</li>)}
          </ul>
        </>
      )}
    </section>
  );
}

export function BusinessPanel({ state, onOpenRecords }: { state: DemoState; onOpenRecords?: (kind: RecordKind) => void }) {
  // Short items come from the engine (the same result as the banner); the first one is featured.
  const short = new Set(state.risk?.short_items ?? []);
  const featured = state.inventory.find((i) => i.id === state.risk?.short_items?.[0]);
  const others = state.inventory.filter((i) => i.id !== featured?.id);
  const watched = new Set(state.commitments.filter((c) => c.status === "active").map((c) => c.purchase_id));
  const open = state.purchases.filter((p) => p.outstanding_g > 0 && p.status !== "cancelled");
  return (
    <div className="space-y-3">
      <RiskBanner state={state} />

      {state.inventory.length > 0 && (
        <section className="card p-4">
          <CardHead title="Inventory" openLabel="Open the full stock list" onOpen={onOpenRecords && (() => onOpenRecords("stock"))} />
          {featured && (
            <div className="flex items-baseline justify-between">
              <h3 className="text-base font-bold">{featured.name.replace(/\s*\(.*\)/, "")}</h3>
              <span className="text-xl font-bold tabular-nums text-crit">{itemAmount(featured)}</span>
            </div>
          )}
          <div className="mt-0.5 text-[11px] text-muted">
            {featured ? <span className="text-crit">Short for tomorrow · </span> : null}
            On hand now; deliveries count only once received
          </div>
          <ul className="mt-3 grid grid-cols-2 gap-x-5 gap-y-1 text-xs">
            {others.map((i) => (
              <li key={i.id} className="flex min-w-0 items-baseline justify-between gap-2 whitespace-nowrap">
                <span className="min-w-0 truncate text-muted" title={i.name}>{i.name.replace(/\s*\(.*\)/, "")}</span>
                <span className={`shrink-0 tabular-nums ${short.has(i.id) ? "font-semibold text-crit" : ""}`}>{bareAmount(i)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="card p-4">
        <CardHead title={`Supplier deliveries · ${open.length} not received`} openLabel="Open all supplier orders"
          onOpen={onOpenRecords && (() => onOpenRecords("purchase_orders"))} />
        {open.length === 0 ? (
          <p className="text-xs text-muted">Nothing on the way. Past deliveries are in the full list.</p>
        ) : (
          <ul className="space-y-2">
            {open.map((p) => (
              <li key={`${p.id}-${p.line_no}`} className="flex items-center gap-3 rounded-xl bg-surface-2 px-3 py-2">
                <TruckIcon className="h-4 w-4 shrink-0 text-muted" />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-semibold">{p.supplier_name}</div>
                  <div className="text-[11px] text-muted">
                    {deliveryAmount(state, p.ingredient_id, p.outstanding_g)} · {p.id} · due {dayLabel(p.expected_at)}, {clockTime(p.expected_at)}
                  </div>
                </div>
                <div className="flex shrink-0 flex-col items-end gap-1">
                  <span className={`chip !py-0.5 ${p.status === "partial" ? "bg-warn-soft text-warn" : "bg-surface text-muted"}`}>
                    {p.status === "partial" ? "Part received" : "Not received"}
                  </span>
                  {watched.has(p.id) && <span className="chip !py-0.5 bg-info-soft text-info">Watching</span>}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card p-4">
        <div className="label mb-2">Today's orders · {dayLabel(state.clock.today)}</div>
        {state.orders_today.length === 0 ? <p className="text-xs text-muted">No orders today.</p> : (
          <ul className="divide-y divide-line text-sm">
            {state.orders_today.map((o) => (
              <li key={`${o.id}-${o.product_id}`} className="flex items-center justify-between gap-2 py-1.5">
                <span className="min-w-0 truncate">{o.customer}</span>
                <span className="flex shrink-0 items-center gap-2">
                  <span className="tabular-nums text-muted">
                    {o.quantity} × {shortProduct(productName(state, o.product_id))}
                    {o.fulfilment_time ? ` · ${o.fulfilment_time}` : ""}
                  </span>
                  {ORDER_STATUS[o.status] && (
                    <span className={`chip !py-0.5 text-[10px] ${ORDER_STATUS[o.status].cls}`}>{ORDER_STATUS[o.status].label}</span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {state.orders_tomorrow.length > 0 && (
        <section className="card p-4">
          <div className="label mb-2">Tomorrow's orders · {state.orders_tomorrow.length} confirmed</div>
          <ul className="divide-y divide-line text-sm">
            {state.orders_tomorrow.map((o) => (
              <li key={`${o.id}-${o.product_id}`} className="flex items-start justify-between gap-3 py-1.5">
                <span className="min-w-0">
                  <span className="block truncate">{o.customer}</span>
                  <span className="block text-[11px] text-muted">{o.id}{o.fulfilment_time ? ` · ${o.fulfilment_time}` : ""}</span>
                </span>
                <span className="shrink-0 text-right tabular-nums text-muted">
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
                <span className={`shrink-0 tabular-nums ${m.delta < 0 ? "text-crit" : "text-ok"}`}>
                  {m.delta > 0 ? "+" : "−"}
                  {amount(state, m.ingredient_id, Math.abs(m.delta))} {m.ingredient_id.replace(/_/g, " ")} → {amount(state, m.ingredient_id, m.stock_after)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
