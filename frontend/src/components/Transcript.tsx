import { useEffect, useRef, useState } from "react";
import type { Severity } from "../lib/api";
import type { Turn } from "../lib/conversation";
import { clockTime, sourceLabel } from "../lib/format";
import { BellIcon, CheckIcon, ChevronIcon, SpeakerIcon, XIcon } from "./Icons";
import { LogoMark } from "./Logo";

interface Props {
  turns: Turn[];
  busy: boolean;
  onConfirm: (pendingId: string) => void;
  onCancel: (pendingId: string) => void;
  onDeliveryArrived: (alertId: number) => void;
  onDismissAlert: (alertId: number) => void;
  onSpeak?: (text: string) => void;
  /** Alerts already handled (read); their action buttons are replaced by a status. */
  resolvedAlerts: Set<number>;
}

const SEVERITY: Record<Severity, { box: string; badge: string; label: string }> = {
  critical: { box: "border-crit/40 bg-crit-soft", badge: "bg-crit text-white", label: "Critical" },
  warning: { box: "border-warn/40 bg-warn-soft", badge: "bg-warn text-white", label: "Warning" },
  info: { box: "border-info/30 bg-info-soft", badge: "bg-info text-white", label: "Info" },
};

export function Transcript({
  turns, busy, onConfirm, onCancel, onDeliveryArrived, onDismissAlert, onSpeak, resolvedAlerts,
}: Props) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns.length, busy]);

  if (!turns.length) {
    return (
      <div className="grid place-items-center px-6 py-12 text-center">
        <LogoMark size={44} className="mb-3 opacity-90" />
        <p className="max-w-xs text-sm text-muted">
          Namaste! Try <span className="font-semibold text-ink">Morning briefing</span> below, or type something like
          <span className="font-semibold text-ink"> “1.2 kg butter use hua bulk cake mein”</span>.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-3 px-4 py-4" aria-live="polite">
      {turns.map((turn) => {
        if (turn.role === "owner") {
          return (
            <div key={turn.id} className="flex justify-end animate-rise">
              <div className="max-w-[85%] rounded-2xl rounded-br-md bg-ink px-3.5 py-2 text-sm text-bg">{turn.text}</div>
            </div>
          );
        }
        if (turn.role === "error") {
          return (
            <div key={turn.id} className="rounded-xl border border-crit/30 bg-crit-soft px-3 py-2 text-sm text-crit animate-rise">
              {turn.text}
            </div>
          );
        }
        if (turn.role === "alert") {
          const s = SEVERITY[turn.severity ?? "info"];
          return (
            <div key={turn.id} className={`rounded-2xl border p-3.5 animate-rise ${s.box}`} role="alert">
              <div className="mb-1.5 flex items-center gap-2">
                <BellIcon className="h-4 w-4" />
                <span className={`chip !py-0.5 ${s.badge}`}>{s.label}</span>
                <span className="text-sm font-semibold">{turn.title}</span>
                <span className="ml-auto text-xs text-muted">{clockTime(turn.at)}</span>
              </div>
              <p className="text-sm leading-relaxed">{turn.text}</p>
              {turn.alertId !== undefined && resolvedAlerts.has(turn.alertId) ? (
                <div className="mt-3">
                  <span className="chip bg-surface/70 text-muted">Handled</span>
                </div>
              ) : (
                <div className="mt-3 flex flex-wrap gap-2">
                  <button className="btn-primary !py-1.5" disabled={busy} onClick={() => turn.alertId !== undefined && onDeliveryArrived(turn.alertId)}>
                    <CheckIcon /> Haan, aa gayi
                  </button>
                  <button className="btn-ghost !py-1.5" onClick={() => turn.alertId !== undefined && onDismissAlert(turn.alertId)}>
                    Abhi nahi
                  </button>
                </div>
              )}
            </div>
          );
        }
        return (
          <AssistantBubble key={turn.id} turn={turn} onConfirm={onConfirm} onCancel={onCancel} onSpeak={onSpeak} />
        );
      })}
      {busy && (
        <div className="flex items-center gap-2 text-sm text-muted">
          <LogoMark size={22} />
          <span className="inline-flex gap-1">
            <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted [animation-delay:-0.2s]" />
            <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted [animation-delay:-0.1s]" />
            <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted" />
          </span>
          checking your records…
        </div>
      )}
      <div ref={end} />
    </div>
  );
}

function AssistantBubble({
  turn,
  onConfirm,
  onCancel,
  onSpeak,
}: {
  turn: Turn;
  onConfirm: (id: string) => void;
  onCancel: (id: string) => void;
  onSpeak?: (text: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const sources = turn.sources ?? [];
  const calls = turn.toolCalls ?? [];
  return (
    <div className="flex gap-2.5 animate-rise">
      <LogoMark size={26} className="mt-0.5" />
      <div className="min-w-0 max-w-[90%] flex-1">
        <div className="rounded-2xl rounded-tl-md border border-line bg-surface px-3.5 py-2.5 text-sm leading-relaxed">
          {turn.text}
          {turn.pending && (
            <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3">
              {turn.pending.status === "open" ? (
                <>
                  <button className="btn-primary !py-1.5" onClick={() => onConfirm(turn.pending!.id)}>
                    <CheckIcon /> Haan, record karo
                  </button>
                  <button className="btn-ghost !py-1.5" onClick={() => onCancel(turn.pending!.id)}>
                    <XIcon /> Nahi
                  </button>
                  <span className="text-xs text-muted">Nothing changes until you confirm.</span>
                </>
              ) : (
                <span className={`chip ${turn.pending.status === "confirmed" ? "bg-ok-soft text-ok" : "bg-surface-2 text-muted"}`}>
                  {turn.pending.status === "confirmed" ? "Confirmed and recorded" : "Not recorded"}
                </span>
              )}
            </div>
          )}
        </div>
        <div className="mt-1 flex items-center gap-3 pl-1 text-xs text-muted">
          <span>{clockTime(turn.at)}</span>
          {onSpeak && (
            <button className="inline-flex items-center gap-1 hover:text-ink" onClick={() => onSpeak(turn.text)}>
              <SpeakerIcon className="h-3.5 w-3.5" /> Play
            </button>
          )}
          {(sources.length > 0 || calls.length > 0) && (
            <button className="inline-flex items-center gap-1 hover:text-ink" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
              <ChevronIcon className={`h-3.5 w-3.5 transition ${open ? "rotate-180" : ""}`} />
              {open ? "Hide" : "Show"} sources ({sources.length})
            </button>
          )}
        </div>
        {open && (
          <div className="mt-2 space-y-2 rounded-xl border border-line bg-surface-2 p-3 text-xs">
            {calls.map((c, i) => (
              <div key={i}>
                <div className="font-mono font-semibold text-ink">
                  {c.ok ? "✓" : "✗"} {c.name}
                  <span className="font-normal text-muted">({Object.entries(c.args).filter(([, v]) => v != null).map(([k, v]) => `${k}=${v}`).join(", ")})</span>
                </div>
                <div className="mt-0.5 text-muted">{c.summary}</div>
              </div>
            ))}
            {sources.length > 0 && (
              <div className="flex flex-wrap gap-1.5 pt-1">
                {sources.map((s) => (
                  <span key={s} className="chip bg-surface text-muted">{sourceLabel(s)}</span>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
