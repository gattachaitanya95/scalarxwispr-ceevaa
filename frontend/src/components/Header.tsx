import type { LinkState } from "../hooks/useEvents";
import { clockTime, dayLabel } from "../lib/format";
import { BellIcon, ClockIcon, MuteIcon, SpeakerIcon } from "./Icons";
import { Wordmark } from "./Logo";

interface Props {
  liveVoice: boolean;
  clockNow: string | null;
  unread: number;
  link: LinkState;
  speechSupported: boolean;
  speechOn: boolean;
  onToggleSpeech: () => void;
  onOpenAlerts: () => void;
}

export function Header(p: Props) {
  return (
    <header className="sticky top-0 z-20 border-b border-line bg-bg/85 backdrop-blur">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-3">
        <Wordmark />
        <div className="flex items-center gap-1.5 sm:gap-2">
          <span
            className={`chip hidden sm:inline-flex ${p.liveVoice ? "bg-ok-soft text-ok" : "bg-accent-soft text-accent"}`}
            title={p.liveVoice ? "Gemini Live voice configured" : "Running without API keys"}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${p.liveVoice ? "bg-ok" : "bg-accent"}`} />
            {p.liveVoice ? "Live voice" : "No-key demo"}
          </span>
          {p.clockNow && (
            <span className="chip whitespace-nowrap bg-surface-2 text-ink" title="Simulated demo clock (developer controlled)">
              <ClockIcon className="h-3.5 w-3.5 text-muted" />
              <span className="hidden sm:inline">{dayLabel(p.clockNow)} ·</span> {clockTime(p.clockNow)}
            </span>
          )}
          {p.speechSupported && (
            <button
              onClick={p.onToggleSpeech}
              className="btn-ghost h-9 w-9 !px-0"
              aria-pressed={p.speechOn}
              title={p.speechOn ? "Browser voice on (not AI). Click to mute" : "Browser voice muted"}
            >
              {p.speechOn ? <SpeakerIcon /> : <MuteIcon />}
            </button>
          )}
          <button onClick={p.onOpenAlerts} className="btn-ghost relative h-9 w-9 !px-0" title="Alerts">
            <BellIcon />
            {p.unread > 0 && (
              <span className="absolute -right-1 -top-1 grid h-5 min-w-5 place-items-center rounded-full bg-crit px-1 text-[11px] font-bold text-white">
                {p.unread}
              </span>
            )}
          </button>
          {p.link !== "open" && (
            <span className="chip bg-warn-soft text-warn" role="status">
              {p.link === "connecting" ? "Connecting…" : "Reconnecting…"}
            </span>
          )}
        </div>
      </div>
    </header>
  );
}
