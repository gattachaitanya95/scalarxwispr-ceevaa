import type { Intent } from "../lib/api";
import { ClockIcon, ResetIcon, SparkIcon, TruckIcon } from "./Icons";

export interface GuidedStep {
  key: string;
  label: string;
  hint: string;
  intent?: Intent;
  args?: Record<string, unknown>;
  message: string; // what appears as the owner's line in the transcript
}

export const STORY: GuidedStep[] = [
  { key: "brief", label: "Morning briefing", hint: "Orders, stock, deliveries", intent: "briefing", message: "Good morning! Aaj ka business update batao." },
  {
    key: "butter",
    label: "Record 1.2 kg butter use",
    hint: "Bulk cake order · needs your OK",
    intent: "record_consumption",
    args: { ingredient_id: "butter", quantity: 1.2, unit: "kg", reason: "bulk cake order" },
    message: "Ek bulk cake order complete kiya, 1.2 kg butter use hua. Stock update karo.",
  },
  { key: "risk", label: "Explain Wednesday risk", hint: "Why worry if only 24 booked?", intent: "explain_risk", message: "Kal sirf 24 cupcakes booked hain. Worry kyun karein?" },
  {
    key: "track",
    label: "Track Lakshmi Dairy delivery",
    hint: "Remind me if not here by 6 PM",
    intent: "track_supplier",
    args: { purchase_id: "PO-501", deadline: "18:00" },
    message: "Lakshmi Dairy ki butter delivery monitor karo. 6 baje tak nahi aayi toh yaad dilana.",
  },
];

interface Props {
  disabled: boolean;
  completed: Set<string>;
  onStep: (step: GuidedStep) => void;
  onJumpToEvening: () => void;
  onAdvanceHour: () => void;
  onReset: () => void;
}

export function GuidedActions({ disabled, completed, onStep, onJumpToEvening, onAdvanceHour, onReset }: Props) {
  return (
    <section className="card p-4">
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <SparkIcon className="h-4 w-4 text-accent" />
          <h2 className="text-sm font-bold">Explore the demo</h2>
        </div>
        <span className="text-xs text-muted">Real calculations · no AI keys</span>
      </div>
      <ol className="grid gap-2 sm:grid-cols-2">
        {STORY.map((step, i) => (
          <li key={step.key}>
            <button
              disabled={disabled}
              onClick={() => onStep(step)}
              className="group flex w-full items-start gap-3 rounded-xl border border-line bg-bg p-3 text-left transition hover:border-accent/50 hover:bg-accent-soft/40 disabled:opacity-50"
            >
              <span
                className={`grid h-6 w-6 shrink-0 place-items-center rounded-full text-xs font-bold ${
                  completed.has(step.key) ? "bg-ok text-white" : "bg-surface-2 text-muted group-hover:bg-accent group-hover:text-accent-ink"
                }`}
              >
                {completed.has(step.key) ? "✓" : i + 1}
              </span>
              <span className="min-w-0">
                <span className="block text-sm font-semibold">{step.label}</span>
                <span className="block text-xs text-muted">{step.hint}</span>
              </span>
            </button>
          </li>
        ))}
      </ol>
      <div className="mt-3 rounded-xl border border-dashed border-line p-3">
        <div className="label mb-2 flex items-center gap-1.5">
          <ClockIcon className="h-3.5 w-3.5" /> Developer · simulated time
        </div>
        <div className="flex flex-wrap gap-2">
          <button className="btn-ghost !py-1.5" disabled={disabled} onClick={onJumpToEvening}>
            <TruckIcon /> Jump to 6:10 PM &amp; check
          </button>
          <button className="btn-ghost !py-1.5" disabled={disabled} onClick={onAdvanceHour}>
            +1 hour
          </button>
          <button className="btn-ghost !py-1.5 sm:ml-auto" disabled={disabled} onClick={onReset}>
            <ResetIcon /> Reset demo
          </button>
        </div>
      </div>
    </section>
  );
}
