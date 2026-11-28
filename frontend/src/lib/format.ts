// Display helpers. Business numbers always come from the backend; these only format them.

export function grams(value: number): string {
  if (Math.abs(value) >= 1000) return `${parseFloat((value / 1000).toFixed(2))} kg`;
  return `${value} g`;
}

/** Demo times are IST wall-clock values; show them as written, independent of the viewer's zone. */
function parts(iso: string) {
  const match = iso.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/);
  if (!match) return null;
  const [, y, mo, d, h, mi] = match.map(Number);
  return { y, mo, d, h, mi };
}

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function clockTime(iso: string): string {
  const p = parts(iso);
  if (!p) return iso;
  const hour12 = p.h % 12 === 0 ? 12 : p.h % 12;
  return `${hour12}:${String(p.mi).padStart(2, "0")} ${p.h < 12 ? "AM" : "PM"}`;
}

export function dayLabel(iso: string): string {
  const p = parts(iso) ?? (() => {
    const [y, mo, d] = iso.split("-").map(Number);
    return { y, mo, d, h: 0, mi: 0 };
  })();
  const weekday = WEEKDAYS[new Date(Date.UTC(p.y, p.mo - 1, p.d)).getUTCDay()];
  return `${weekday} ${p.d} ${MONTHS[p.mo - 1]}`;
}

export function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

const SOURCE_LABELS: Record<string, string> = {
  ingredients: "Inventory",
  recipes: "Recipe",
  sales_history: "Sales history",
  orders: "Orders",
  purchases: "Purchase order",
  commitments: "Monitoring",
  alerts: "Alert",
  inventory_movements: "Stock log",
};

/** "sales_history:cupcake@Wednesdayx8" -> "Sales history · cupcake@Wednesday×8" */
export function sourceLabel(ref: string): string {
  const [table, ...rest] = ref.split(":");
  const detail = rest.join(":").replace(/x(\d+)$/, "×$1");
  return `${SOURCE_LABELS[table] ?? table}${detail ? ` · ${detail}` : ""}`;
}
