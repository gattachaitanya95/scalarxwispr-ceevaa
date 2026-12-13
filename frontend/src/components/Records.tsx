import { useEffect, useState } from "react";
import { clockTime, dayLabel } from "../lib/format";

interface RecordsData {
  orders: { id: string; customer: string; date: string; time: string | null; status: string; channel: string;
    items: { product: string; quantity: number; total: string | null }[] }[];
  customers: { id: string; name: string; phone: string | null; contact: string | null; orders: number; next: string | null }[];
  invoices: { id: string; customer_name: string; sales_order_id: string; invoice_date: string; status: string; subtotal: string }[];
  purchase_orders: { id: string; supplier: string; expected_at: string; status: string; total: string | null;
    lines: { item: string; ordered: string; what?: string; received: string; outstanding: string | null }[] }[];
  stock: { id: string; name: string; on_hand: string }[];
}

export type RecordKind = "orders" | "customers" | "invoices" | "purchase_orders" | "stock";
export const RECORD_KINDS: [RecordKind, string][] = [
  ["orders", "Orders"], ["customers", "Customers"], ["invoices", "Invoices"], ["purchase_orders", "Supplier POs"], ["stock", "Stock"],
];

const STATUS: Record<string, string> = {
  confirmed: "bg-info-soft text-info", ready: "bg-warn-soft text-warn", fulfilled: "bg-ok-soft text-ok",
  cancelled: "bg-surface-2 text-muted line-through", draft: "bg-surface-2 text-muted", open: "bg-surface-2 text-muted",
  partial: "bg-warn-soft text-warn", received: "bg-ok-soft text-ok", void: "bg-surface-2 text-muted",
};

const rupees = (v: string | null) => (v == null ? "" : `₹${Number(v).toLocaleString("en-IN")}`);

export function recordCount(data: RecordsData, kind: RecordKind): number {
  return data[kind].length;
}

/** Every record the owner can look up, read-only. Changes still go through Ceevaa, with a read-back. */
export function Records({ version, initial = "orders" }: { version: unknown; initial?: RecordKind }) {
  const [kind, setKind] = useState<RecordKind>(initial);
  useEffect(() => setKind(initial), [initial]); // a pop-out on the Overview opens a given list
  const [data, setData] = useState<RecordsData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");

  useEffect(() => {
    let live = true;
    fetch("/api/records")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((d: RecordsData) => live && (setData(d), setError(null)))
      .catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [version]); // refetch whenever the business state changes

  const q = query.trim().toLowerCase();
  const match = (...parts: (string | null | undefined)[]) => !q || parts.some((p) => p?.toLowerCase().includes(q));

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Record type">
        {RECORD_KINDS.map(([key, label]) => (
          <button key={key} role="tab" aria-selected={kind === key} onClick={() => setKind(key)}
            className={`chip !py-1 text-xs font-semibold ${kind === key ? "bg-ink text-bg" : "bg-surface-2 text-muted hover:text-ink"}`}>
            {label}{data ? ` · ${recordCount(data, key)}` : ""}
          </button>
        ))}
      </div>
      <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search name, id, item…"
        className="w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm outline-none focus:border-accent" />
      {error && <p className="text-sm text-crit">Could not load records ({error}).</p>}
      {!data && !error && <p className="text-sm text-muted">Loading…</p>}

      {data && kind === "orders" && (
        <ul className="divide-y divide-line rounded-xl bg-surface text-sm">
          {data.orders.filter((o) => match(o.id, o.customer, ...o.items.map((i) => i.product))).map((o) => (
            <li key={o.id} className="px-3 py-2">
              <div className="flex items-center justify-between gap-2">
                <span className="min-w-0 truncate font-semibold">{o.customer}</span>
                <span className={`chip !py-0.5 text-[10px] ${STATUS[o.status] ?? ""}`}>{o.status}</span>
              </div>
              <div className="text-xs text-muted">
                {o.items.map((i) => `${i.quantity} × ${i.product}`).join(", ")}
                {o.items.some((i) => i.total) && ` · ${rupees(String(o.items.reduce((n, i) => n + Number(i.total ?? 0), 0)))}`}
              </div>
              <div className="text-[11px] text-muted">{o.id} · {dayLabel(o.date)}{o.time ? `, ${o.time}` : ""} · {o.channel}</div>
            </li>
          ))}
        </ul>
      )}

      {data && kind === "customers" && (
        <ul className="divide-y divide-line rounded-xl bg-surface text-sm">
          {data.customers.filter((c) => match(c.name, c.phone, c.id)).map((c) => (
            <li key={c.id} className="flex items-center justify-between gap-2 px-3 py-2">
              <span className="min-w-0">
                <span className="block truncate font-semibold">{c.name}</span>
                <span className="block text-[11px] text-muted">{c.phone ?? (c.contact ? `prefers ${c.contact.replace("_", "-")}` : "")}{c.next ? ` · next order ${dayLabel(c.next)}` : ""}</span>
              </span>
              <span className="shrink-0 text-xs tabular-nums text-muted">{c.orders} order{c.orders === 1 ? "" : "s"}</span>
            </li>
          ))}
        </ul>
      )}

      {data && kind === "invoices" && (
        data.invoices.length === 0 ? <p className="py-6 text-center text-sm text-muted">No invoices yet. Ask Ceevaa to draft one for an order.</p> : (
          <ul className="divide-y divide-line rounded-xl bg-surface text-sm">
            {data.invoices.filter((i) => match(i.id, i.customer_name, i.sales_order_id)).map((i) => (
              <li key={i.id} className="flex items-center justify-between gap-2 px-3 py-2">
                <span className="min-w-0">
                  <span className="block truncate font-semibold">{i.customer_name}</span>
                  <span className="block text-[11px] text-muted">{i.id} · order {i.sales_order_id} · {dayLabel(i.invoice_date)} · {i.status}, not sent</span>
                </span>
                <span className="flex shrink-0 items-center gap-2">
                  <span className="tabular-nums">{rupees(i.subtotal)}</span>
                  <a href={`/api/invoices/${i.id}/pdf`} target="_blank" rel="noreferrer" className="chip !py-0.5 bg-surface-2 text-accent hover:underline">PDF</a>
                </span>
              </li>
            ))}
          </ul>
        )
      )}

      {data && kind === "purchase_orders" && (
        <ul className="divide-y divide-line rounded-xl bg-surface text-sm">
          {data.purchase_orders.filter((p) => match(p.id, p.supplier, ...p.lines.map((l) => l.item))).map((p) => (
            <li key={p.id} className="px-3 py-2">
              <div className="flex items-center justify-between gap-2">
                <span className="min-w-0 truncate font-semibold">{p.supplier}</span>
                <span className={`chip !py-0.5 text-[10px] ${STATUS[p.status] ?? ""}`}>{p.status === "open" ? "not received" : p.status}</span>
              </div>
              <div className="text-xs text-muted">
                {p.lines.map((l) => (l.what ?? `${l.ordered} ${l.item}`) + (p.status === "partial" && l.outstanding ? ` (${l.outstanding} still to come)` : "")).join(", ")}
                {p.total ? ` · ${rupees(p.total)}` : ""}
              </div>
              <div className="text-[11px] text-muted">{p.id} · due {dayLabel(p.expected_at)}, {clockTime(p.expected_at)}</div>
            </li>
          ))}
        </ul>
      )}

      {data && kind === "stock" && (
        <ul className="divide-y divide-line rounded-xl bg-surface text-sm">
          {data.stock.filter((s) => match(s.name, s.id)).map((s) => (
            <li key={s.id} className="flex justify-between gap-2 px-3 py-2">
              <span>{s.name}</span>
              <span className="tabular-nums">{s.on_hand}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="px-1 text-[11px] text-muted">Read-only. To change anything, tell Ceevaa: it reads it back and waits for your yes.</p>
    </div>
  );
}
