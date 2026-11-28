import { useEffect } from "react";
import type { Alert } from "../lib/api";
import { clockTime, dayLabel } from "../lib/format";
import { BellIcon, XIcon } from "./Icons";

const DOT = { critical: "bg-crit", warning: "bg-warn", info: "bg-info" } as const;

/** Persisted in-app notifications: alerts survive a closed session and show on the next visit. */
export function AlertInbox({ open, alerts, onClose, onRead }: {
  open: boolean;
  alerts: Alert[];
  onClose: () => void;
  onRead: (id: number) => void;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40" role="dialog" aria-modal="true" aria-label="Alerts">
      <div className="absolute inset-0 bg-ink/30" onClick={onClose} />
      <aside className="absolute right-0 top-0 flex h-full w-full max-w-sm flex-col border-l border-line bg-bg shadow-xl animate-rise">
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <div className="flex items-center gap-2 font-bold">
            <BellIcon /> Alerts
          </div>
          <button className="btn-ghost h-8 w-8 !px-0" onClick={onClose} aria-label="Close alerts">
            <XIcon />
          </button>
        </div>
        <div className="flex-1 space-y-2 overflow-y-auto p-4">
          {alerts.length === 0 && (
            <p className="py-10 text-center text-sm text-muted">
              No alerts yet. Ask Ceevaa to track a delivery, then jump the clock past its deadline.
            </p>
          )}
          {alerts.map((a) => (
            <div key={a.id} className={`card p-3 ${a.read_at ? "opacity-70" : ""}`}>
              <div className="flex items-center gap-2">
                <span className={`h-2 w-2 rounded-full ${DOT[a.severity]}`} />
                <span className="text-sm font-semibold">{a.title}</span>
              </div>
              <p className="mt-1.5 text-sm leading-relaxed">{a.message}</p>
              <div className="mt-2 flex items-center justify-between text-xs text-muted">
                <span>{dayLabel(a.created_at)}, {clockTime(a.created_at)}</span>
                {a.read_at ? <span>Read</span> : (
                  <button className="font-semibold text-accent hover:underline" onClick={() => onRead(a.id)}>
                    Mark as read
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      </aside>
    </div>
  );
}
