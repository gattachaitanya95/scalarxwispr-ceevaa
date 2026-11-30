import { MIC_LABEL, type MicState } from "../lib/mic";
import { MicIcon, SpeakerIcon } from "./Icons";

interface Props {
  state: MicState;
  interim: string;
  modeLabel: string;
  compact?: boolean;
  onPress: () => void;
}

/** The whole product in one control: tap once, then just talk. */
export function MicButton({ state, interim, modeLabel, compact = false, onPress }: Props) {
  const label = MIC_LABEL[state];
  const live = state === "listening" || state === "speaking";
  const connecting = state === "connecting";
  return (
    <div className="flex flex-col items-center text-center">
      <div className={`relative grid place-items-center transition-all ${compact ? "h-32 w-32" : "h-44 w-44 sm:h-52 sm:w-52"}`}>
        {live && <span className="absolute inset-3 rounded-full bg-accent/25 animate-ring" />}
        {connecting && <span className="absolute inset-3 rounded-full bg-accent/15 animate-pulse" />}
        {live && <span className="absolute inset-3 rounded-full bg-accent/20 animate-ring [animation-delay:1.2s]" />}
        <button
          onClick={onPress}
          aria-busy={connecting}
          aria-label={state === "idle" || state === "unsupported" ? "Start conversation" : "End conversation"}
          aria-pressed={state !== "idle" && state !== "unsupported"}
          className={`relative grid place-items-center rounded-full shadow-sm transition-all focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-accent/40 ${
            compact ? "h-24 w-24" : "h-32 w-32 sm:h-36 sm:w-36"
          } ${
            state === "unsupported"
              ? "bg-surface-2 text-muted"
              : state === "idle"
                ? "bg-accent text-accent-ink hover:brightness-105 active:scale-95"
                : "bg-ink text-bg active:scale-95"
          }`}
        >
          {state === "speaking" ? <SpeakerIcon className={compact ? "h-9 w-9" : "h-12 w-12"} /> : <MicIcon className={compact ? "h-9 w-9" : "h-12 w-12"} />}
        </button>
      </div>
      <div className="mt-1 text-xl font-bold" aria-live="polite">{label.title}</div>
      <div className="text-sm text-muted">{label.hint}</div>
      {state === "listening" && (
        <div className="mt-3 flex h-5 items-end gap-1" aria-hidden="true">
          {[0.5, 1, 0.7, 0.9, 0.4].map((h, i) => (
            <span key={i} className="w-1 animate-pulse rounded-full bg-accent" style={{ height: `${h * 20}px`, animationDelay: `${i * 0.12}s` }} />
          ))}
        </div>
      )}
      {interim && <div className="mt-3 max-w-md text-base italic text-muted">“{interim}”</div>}
      {modeLabel && <div className="mt-2 text-[11px] uppercase tracking-[0.08em] text-muted">{modeLabel}</div>}
    </div>
  );
}
