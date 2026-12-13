import { useState } from "react";
import type { Evidence, Movement } from "../lib/api";
import { clockTime, sourceLabel } from "../lib/format";

const TOOL_LABELS: Record<string, string> = {
  get_business_briefing: "Business update",
  assess_fulfilment_risk: "Fulfilment check (every order, every ingredient)",
  explain_calculation: "The working behind the numbers",
  assess_inventory_impact: "Ingredient impact",
  get_inventory: "Stock lookup",
  get_all_stock: "Stock of every item",
  get_historical_sales: "Sales history",
  get_recent_sales_trend: "Recent sales",
  get_sales_summary: "Sales and takings",
  calculate_production_capacity: "Production capacity",
  get_recipe_requirements: "Recipe",
  get_pending_purchases: "Open deliveries",
  get_sales_orders: "Orders",
  get_customer_summary: "Customers",
  get_supplier_summary: "Suppliers",
  recommend_purchase: "Backup order recommendation",
  get_invoices: "Invoices",
  confirm_pending_action: "Recorded change + re-check",
  create_monitoring_commitment: "Delivery watch",
};

const SECTIONS = ["DONE:", "SAY FIRST:", "NEXT STEP:", "HOW (only when asked to explain a number; use these figures, never work one out):",
  "DETAILS (only if asked):"];

/** Splits the engine's result into its labelled parts (DONE / SAY FIRST / NEXT STEP / DETAILS). */
export function splitFacts(facts: string): { label: string; text: string }[] {
  const marks = SECTIONS.map((s) => ({ s, i: facts.indexOf(s) })).filter((m) => m.i >= 0).sort((a, b) => a.i - b.i);
  if (!marks.length) return [{ label: "Result", text: facts }];
  const out = marks.map((m, k) => ({
    label: m.s.replace(/ \(.*\):$/, "").replace(":", ""),
    text: facts.slice(m.i + m.s.length, k + 1 < marks.length ? marks[k + 1].i : undefined).trim(),
  }));
  const head = facts.slice(0, marks[0].i).trim();
  return head ? [{ label: "Result", text: head }, ...out] : out;
}

/** Drops instructions meant for the voice model ("; if yes, call create_monitoring_commitment for PO-501"). */
export function forOwner(text: string): string {
  return text.replace(/[;,]?\s*(?:if (?:yes|they agree),?\s*)?(?:then )?call [a-z]+_[a-z_]+[^.;]*/gi, "")
    .replace(/\s+\./g, ".").trim();
}

const LABEL_TEXT: Record<string, string> = {
  DONE: "Recorded", "SAY FIRST": "Key point", "NEXT STEP": "Suggested next step", HOW: "How it's calculated",
  DETAILS: "Details", Result: "Result",
};

/** The engine's calculation, one block per product or item:
 * "Walnut brownies: only 68 of 200 can be made. Each one needs … The limit is walnuts: 682 g on hand ÷ 10 g each = 68."
 * "Butter: needed 15.1 kg: a; b; on hand X; short Y." */
export function calcBlocks(text: string): { rule: string; items: { name: string; total: string; lines: string[] }[] } {
  const items: { name: string; total: string; lines: string[] }[] = [];
  const rules: string[] = [];
  for (const raw of text.split(/(?<=\.)\s+(?=[A-Z])/)) {
    const line = raw.replace(/\.$/, "");
    const short = line.match(/^(.+?) is short (.+)$/);
    const need = line.match(/^Needed ([^:]+): (.*)$/);
    const limit = line.match(/^([^:]+): (only \d+ of \d+ can be made)$/);
    if (short) items.push({ name: short[1], total: `short ${short[2]}`, lines: [] });
    else if (need && items.length) items[items.length - 1].lines.push(`needed ${need[1]}`, ...need[2].split("; "));
    else if (limit) items.push({ name: limit[1], total: limit[2], lines: [] });
    else if (/^(Each one needs|The limit is)/.test(line) && items.length) items[items.length - 1].lines.push(line);
    else rules.push(raw);
  }
  return { rule: rules.join(" "), items };
}

function Calculation({ text }: { text: string }) {
  const { rule, items } = calcBlocks(text);
  return (
    <div className="space-y-2">
      {items.map((it) => (
        <div key={it.name + it.total} className="rounded-lg bg-surface-2 px-2.5 py-2">
          {it.name && <div className={`font-semibold ${it.total.startsWith("short") ? "text-crit" : "text-ink"}`}>{it.name}: {it.total}</div>}
          <ul className="mt-0.5 space-y-0.5 tabular-nums">
            {it.lines.map((l) => (
              <li key={l} className={/^(needed|on hand|The limit is)\b/.test(l) ? "font-semibold text-ink" : "text-ink/80"}>{l}</li>
            ))}
          </ul>
        </div>
      ))}
      {rule && <p className="text-muted">{rule}</p>}
    </div>
  );
}

/** "Why?": the tool calls behind one reply, the engine's figures and the data they came from. */
export function EvidenceView({ evidence, movements }: { evidence: Evidence[]; movements: Movement[] }) {
  const [open, setOpen] = useState(false);
  const calls = evidence.filter((e) => e.tool !== "cancel_pending_action");
  if (!calls.length) return null;
  const items = new Set(calls.flatMap((e) => e.sources).filter((s) => s.startsWith("inventory_items:"))
    .map((s) => s.split(":")[1]));
  const ledger = movements.filter((m) => items.has(m.ingredient_id) || items.has("*")).slice(-6);
  return (
    <div className="mt-1">
      <button className="text-xs font-semibold text-accent hover:underline" onClick={() => setOpen(!open)}
        aria-expanded={open}>
        {open ? "Hide" : "Why?"}
      </button>
      {open && (
        <div className="mt-2 space-y-3 rounded-xl border border-line bg-surface p-3 text-xs leading-relaxed">
          {calls.map((e, i) => (
            <div key={i} className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-ink">{TOOL_LABELS[e.tool] ?? e.tool}</span>
                {!e.ok && <span className="text-crit">failed</span>}
              </div>
              {splitFacts(e.facts).map((part) => (
                <div key={part.label}>
                  <span className="label">{LABEL_TEXT[part.label] ?? part.label}</span>
                  {part.label === "HOW" ? <Calculation text={part.text} />
                    : <p className="text-ink/90">{forOwner(part.text)}</p>}
                </div>
              ))}
              {e.sources.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {e.sources.map((s) => <span key={s} className="chip !py-0.5 bg-surface-2 text-muted">{sourceLabel(s)}</span>)}
                </div>
              )}
            </div>
          ))}
          {ledger.length > 0 && (
            <div>
              <span className="label">Stock log</span>
              <ul className="mt-1 space-y-0.5 text-muted">
                {ledger.map((m) => (
                  <li key={m.id}>
                    {clockTime(m.created_at)} · {m.ingredient_id} {m.delta > 0 ? "+" : ""}{m.delta} → {m.stock_after}
                    {m.reason ? ` · ${m.reason}` : ""}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="text-muted">Numbers come from these calculations on the bakery's data; the voice only reads them out.</p>
        </div>
      )}
    </div>
  );
}
