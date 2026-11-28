import type { Alert } from "../lib/api";
import { clockTime, dayLabel } from "../lib/format";

const DOT = { critical: "bg-crit", warning: "bg-warn", info: "bg-info" } as const;

/** Persisted in-app notifications: alerts survive a closed session and show on the next visit. */
export function AlertList({ alerts, onRead }: { alerts: Alert[]; onRead: (id: number) => void }) {
  if (alerts.length === 0) {
    return (
      <p className="py-8 text-center text-sm text-muted">
        No alerts yet. Ask Ceevaa to watch a delivery, then use “Jump past delivery deadline” in Demo.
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
          <p className="mt-1.5 text-sm leading-relaxed">{a.message}</p>
          <div className="mt-2 flex items-center justify-between text-xs text-muted">
            <span>{dayLabel(a.created_at)}, {clockTime(a.created_at)}</span>
            {a.read_at ? <span>Handled</span> : (
              <button className="font-semibold text-accent hover:underline" onClick={() => onRead(a.id)}>Mark as read</button>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}
