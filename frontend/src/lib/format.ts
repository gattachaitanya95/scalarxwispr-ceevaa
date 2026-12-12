// Display helpers. Business numbers always come from the backend; these only format them.

export function grams(value: number): string {
  if (Math.abs(value) >= 1000) return `${parseFloat((value / 1000).toFixed(2))} kg`;
  return `${value} g`;
}

/** An amount in an item's base unit: 2400 g -> "2.4 kg", 8000 ml -> "8 L", 140 eggs -> "140 eggs". */
export function quantity(value: number, baseUnit: "g" | "ml" | "piece", itemName = "pieces"): string {
  if (baseUnit === "g") return grams(value);
  if (baseUnit === "ml") return Math.abs(value) >= 1000 ? `${parseFloat((value / 1000).toFixed(2))} L` : `${value} ml`;
  const noun = itemName.toLowerCase().replace(/\s*\(.*\)/, "");
  return `${value} ${Math.abs(value) === 1 ? noun.replace(/s$/, "") : noun}`;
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
  inventory_items: "Inventory",
  recipes: "Recipe",
  product_requirements: "Recipe",
  sales_history: "Sales history",
  orders: "Orders",
  purchases: "Purchase order",
  commitments: "Monitoring",
  alerts: "Alert",
  inventory_movements: "Stock log",
  sales_orders: "Orders",
  purchase_orders: "Purchase order",
  supplier_items: "Supplier price list",
  invoices: "Invoice",
  customers: "Customers",
};

/** "sales_history:cupcake@Wednesdayx8" -> "Sales history · cupcake@Wednesday×8" */
export function sourceLabel(ref: string): string {
  const cut = ref.search(/[:@]/);
  const table = cut < 0 ? ref : ref.slice(0, cut);
  const detail = (cut < 0 ? "" : ref.slice(cut + 1)).replace(/x(\d+)$/, "×$1").replace(/^\*$/, "all");
  return `${SOURCE_LABELS[table] ?? table}${detail ? ` · ${detail}` : ""}`;
}
