import type { LinkState } from "../hooks/useEvents";
import { clockTime, dayLabel } from "../lib/format";
import { MuteIcon, SpeakerIcon } from "./Icons";
import { LogoMark } from "./Logo";

interface Props {
  clockNow: string | null;
  simulated: boolean;
  unread: number;
  link: LinkState;
  speechSupported: boolean;
  speechOn: boolean;
  sidebarOpen: boolean;
  historyOpen: boolean;
  onToggleSpeech: () => void;
  onToggleSidebar: () => void;
  onToggleHistory: () => void;
  onNewConversation: () => void;
}

function HistoryIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5" aria-hidden="true">
      <path d="M4 6h16M4 12h16M4 18h10" />
    </svg>
  );
}

function NewIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5" aria-hidden="true">
      <path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
    </svg>
  );
}

function PanelIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5" aria-hidden="true">
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M15 4v16" />
    </svg>
  );
}

/** Slim top bar: brand, today's date, mute, and the details sidebar (with the unread alert badge). */
export function Header(p: Props) {
  return (
    <header className="flex items-center justify-between gap-3 px-4 py-3">
      <div className="flex min-w-0 items-center gap-2">
        <button onClick={p.onToggleHistory} aria-expanded={p.historyOpen} title="Conversation history"
          className={`grid h-9 w-9 shrink-0 place-items-center rounded-xl hover:bg-surface-2 ${p.historyOpen ? "bg-surface-2 text-ink" : "text-muted"}`}>
          <HistoryIcon />
        </button>
        <button onClick={p.onNewConversation} title="New conversation"
          className="grid h-9 w-9 shrink-0 place-items-center rounded-xl text-muted hover:bg-surface-2 hover:text-ink">
          <NewIcon />
        </button>
        <LogoMark size={30} />
        <div className="min-w-0 leading-tight">
          <div className="font-bold tracking-tight">Ceevaa</div>
          <div className="truncate text-[11px] text-muted">Sweet Crumbs Bakery</div>
        </div>
      </div>
      <div className="flex items-center gap-1.5">
        {p.clockNow && (
          <span className={`chip whitespace-nowrap ${p.simulated ? "bg-warn-soft text-warn" : "text-muted"}`}
            title={p.simulated ? "Simulated demo clock: the story runs on Tuesday 8 December 2026 (developer control)" : "Today, India time"}>
            {p.simulated && <span className="font-semibold">Simulated ·</span>}
            <span className="hidden sm:inline">{dayLabel(p.clockNow)} ·</span> {clockTime(p.clockNow)}
          </span>
        )}
        {p.link !== "open" && <span className="chip bg-warn-soft text-warn">{p.link === "connecting" ? "Connecting…" : "Reconnecting…"}</span>}
        {p.speechSupported && (
          <button onClick={p.onToggleSpeech} className="grid h-9 w-9 place-items-center rounded-xl text-muted hover:bg-surface-2 hover:text-ink"
            aria-pressed={p.speechOn} title={p.speechOn ? "Mute Ceevaa's voice" : "Unmute Ceevaa's voice"}>
            {p.speechOn ? <SpeakerIcon /> : <MuteIcon />}
          </button>
        )}
        <button onClick={p.onToggleSidebar} aria-expanded={p.sidebarOpen} title="Business details, alerts and demo"
          className={`relative grid h-9 w-9 place-items-center rounded-xl hover:bg-surface-2 ${p.sidebarOpen ? "bg-surface-2 text-ink" : "text-muted"}`}>
          <PanelIcon />
          {p.unread > 0 && (
            <span className="absolute -right-0.5 -top-0.5 grid h-[18px] min-w-[18px] place-items-center rounded-full bg-crit px-1 text-[11px] font-bold text-white">
              {p.unread}
            </span>
          )}
        </button>
      </div>
    </header>
  );
}
