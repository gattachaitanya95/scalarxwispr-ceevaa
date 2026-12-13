import { useEffect, useRef } from "react";
import type { Movement, Severity } from "../lib/api";
import { EvidenceView } from "./Evidence";
import type { Turn } from "../lib/conversation";
import { sourceLabel } from "../lib/format";
import { BellIcon } from "./Icons";

interface Props {
  turns: Turn[];
  busy: boolean;
  showSources: boolean;
  movements: Movement[];
  resolvedAlerts: Set<number>;
  onConfirm: (pendingId: string) => void;
  onCancel: (pendingId: string) => void;
  onDeliveryArrived: (alertId: number) => void;
  onDismissAlert: (alertId: number) => void;
}

const ALERT_TONE: Record<Severity, string> = {
  critical: "bg-crit-soft text-crit",
  warning: "bg-warn-soft text-warn",
  info: "bg-info-soft text-info",
};

const chip = "rounded-full border border-line bg-surface px-3 py-1 text-xs font-semibold hover:border-accent hover:text-accent disabled:opacity-50";

/** The live session as compact captions: what was said, what is waiting for a yes, what needs attention. */
const SHOW_ALERT_CARDS = false;

export function Session(p: Props) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [p.turns.length, p.busy]);

  if (!p.turns.length) return null;

  return (
    <div className="space-y-2.5" aria-live="polite">
      <div className="label text-center">Session · today</div>
      {p.turns.map((t) => {
        if (t.role === "owner") {
          return (
            <div key={t.id} className="flex justify-end animate-rise">
              <div className="max-w-[85%] rounded-2xl rounded-br-md bg-surface-2 px-3 py-1.5 text-sm">{t.text}</div>
            </div>
          );
        }
        if (t.role === "error") {
          return <div key={t.id} className="text-center text-sm text-crit animate-rise">{t.text}</div>;
        }
        // Alerts are not shown in the conversation: Ceevaa speaks each one in the owner's language right after,
        // and the card repeated it in English or a fixed template. The Alerts tab keeps every alert.
        if (t.role === "alert" && !SHOW_ALERT_CARDS) return null;
        if (t.role === "alert") {
          const handled = t.alertId !== undefined && p.resolvedAlerts.has(t.alertId);
          return (
            <div key={t.id} className={`rounded-xl px-3 py-2 text-sm animate-rise ${ALERT_TONE[t.severity ?? "info"]}`} role="alert">
              <div className="flex gap-2">
                <BellIcon className="mt-0.5 h-4 w-4" />
                <span className="text-ink">{t.text}</span>
              </div>
              {!handled && (
                <div className="mt-2 flex gap-2 pl-6">
                  <button className={chip} disabled={p.busy} onClick={() => t.alertId !== undefined && p.onDeliveryArrived(t.alertId)}>Yes, it arrived</button>
                  <button className={chip} onClick={() => t.alertId !== undefined && p.onDismissAlert(t.alertId)}>Not now</button>
                </div>
              )}
            </div>
          );
        }
        return (
          <div key={t.id} className="max-w-[92%] animate-rise">
            <p className="text-[15px] leading-relaxed">{t.text}</p>
            {t.pending?.status === "open" && (
              <div className="mt-1.5 flex items-center gap-2">
                <button className={chip} disabled={p.busy} onClick={() => p.onConfirm(t.pending!.id)}>Yes, confirm</button>
                <button className={chip} disabled={p.busy} onClick={() => p.onCancel(t.pending!.id)}>No</button>
                <span className="text-xs text-muted">ya bol dijiye</span>
              </div>
            )}
            {t.pending && t.pending.status !== "open" && (
              <div className={`mt-1 text-xs ${t.pending.status === "confirmed" ? "text-ok" : "text-muted"}`}>
                {t.pending.status === "confirmed" ? "✓ Recorded" : "Not recorded"}
              </div>
            )}
            {t.evidence && <EvidenceView evidence={t.evidence} movements={p.movements} />}
            {p.showSources && !t.evidence && (t.sources?.length ?? 0) > 0 && (
              <div className="mt-1 flex flex-wrap gap-1">
                {t.sources!.map((s) => (
                  <span key={s} className="chip !py-0.5 bg-surface-2 text-muted">{sourceLabel(s)}</span>
                ))}
              </div>
            )}
          </div>
        );
      })}
      {p.busy && <div className="text-sm text-muted">…</div>}
      <div ref={end} />
    </div>
  );
}
