import type { Intent } from "../lib/api";
import { ClockIcon, ResetIcon, TruckIcon } from "./Icons";

export interface GuidedStep {
  key: string;
  label: string;
  intent?: Intent;
  args?: Record<string, unknown>;
  message: string; // what the owner "says" in the session
}

/** The 3-minute story as tap-able prompts (for typing-free demos and judges without a mic). */
export const STORY: GuidedStep[] = [
  { key: "brief", label: "Morning briefing", intent: "briefing", message: "Good morning! Aaj ka business update batao." },
  {
    key: "butter",
    label: "Record 1.2 kg butter use",
    intent: "record_consumption",
    args: { ingredient_id: "butter", quantity: 1.2, unit: "kg", reason: "bulk cake order" },
    message: "Ek bulk cake order complete kiya, 1.2 kg butter use hua. Stock update karo.",
  },
  { key: "risk", label: "Why worry if only 24 booked?", intent: "explain_risk", message: "Kal sirf 24 cupcakes booked hain. Worry kyun karein?" },
  {
    key: "track",
    label: "Watch Lakshmi Dairy delivery",
    intent: "track_supplier",
    args: { purchase_id: "PO-501" },
    message: "Lakshmi Dairy ki butter delivery monitor karo. Time par nahi aayi toh yaad dilana.",
  },
];

interface Props {
  disabled: boolean;
  completed: Set<string>;
  onStep: (step: GuidedStep) => void;
  onJumpPastDeadline: () => void;
  onAdvanceHour: () => void;
  onReset: () => void;
}

export function GuidedActions({ disabled, completed, onStep, onJumpPastDeadline, onAdvanceHour, onReset }: Props) {
  return (
    <div className="space-y-4">
      <div>
        <div className="label mb-2">Story prompts · say or tap</div>
        <ol className="space-y-1.5">
          {STORY.map((step, i) => (
            <li key={step.key}>
              <button
                disabled={disabled}
                onClick={() => onStep(step)}
                className="group flex w-full items-start gap-2.5 rounded-xl border border-line bg-surface p-2.5 text-left transition hover:border-accent/50 disabled:opacity-50"
              >
                <span className={`grid h-5 w-5 shrink-0 place-items-center rounded-full text-[11px] font-bold ${
                  completed.has(step.key) ? "bg-ok text-white" : "bg-surface-2 text-muted group-hover:bg-accent group-hover:text-accent-ink"
                }`}>
                  {completed.has(step.key) ? "✓" : i + 1}
                </span>
                <span className="min-w-0">
                  <span className="block text-sm font-semibold">{step.label}</span>
                  <span className="block text-xs italic text-muted">“{step.message}”</span>
                </span>
              </button>
            </li>
          ))}
        </ol>
      </div>
      <div className="rounded-xl border border-dashed border-line p-3">
        <div className="label mb-2 flex items-center gap-1.5">
          <ClockIcon className="h-3.5 w-3.5" /> Developer · simulated time
        </div>
        <div className="flex flex-wrap gap-2">
          <button className="btn-ghost !py-1.5" disabled={disabled} onClick={onJumpPastDeadline}>
            <TruckIcon /> Jump past delivery deadline
          </button>
          <button className="btn-ghost !py-1.5" disabled={disabled} onClick={onAdvanceHour}>+1 hour</button>
          <button className="btn-ghost !py-1.5" disabled={disabled} onClick={onReset}>
            <ResetIcon /> Reset demo
          </button>
        </div>
      </div>
    </div>
  );
}
