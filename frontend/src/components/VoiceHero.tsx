import { useState } from "react";
import { InfoIcon, KeyIcon, MicIcon } from "./Icons";

interface Props {
  configured: boolean;
  reason: string | null;
}

/**
 * One-tap live conversation entry point. Without a key it is honestly disabled:
 * the guided demo below still runs real calculations, but no AI speech is claimed.
 */
export function VoiceHero({ configured, reason }: Props) {
  const [showHelp, setShowHelp] = useState(false);
  return (
    <section className="card relative overflow-hidden p-5">
      <div className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full bg-accent-soft blur-2xl" />
      <div className="relative flex items-center gap-4">
        <div className="relative grid h-16 w-16 shrink-0 place-items-center">
          {configured && <span className="absolute inset-0 rounded-full bg-accent/30 animate-ring" />}
          <button
            disabled={!configured}
            className={`relative grid h-16 w-16 place-items-center rounded-full shadow-sm transition ${
              configured ? "bg-accent text-accent-ink hover:brightness-105" : "bg-surface-2 text-muted"
            }`}
            aria-label="Start conversation"
            title={configured ? "Live voice arrives in the next milestone" : "Configure live AI voice"}
          >
            <MicIcon className="h-7 w-7" />
          </button>
        </div>
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-bold">Start Conversation</h2>
          {configured ? (
            <p className="text-sm text-muted">One tap, then just talk: Hindi, English or both. Interrupt any time.</p>
          ) : (
            <p className="text-sm text-muted">
              Live AI voice is off: {reason ?? "no API key"}. The guided demo below runs on real data.
            </p>
          )}
        </div>
        {!configured && (
          <button className="btn-ghost shrink-0 !px-2.5" onClick={() => setShowHelp((v) => !v)} aria-expanded={showHelp}>
            <KeyIcon />
            <span className="hidden sm:inline">Configure</span>
          </button>
        )}
      </div>
      {showHelp && !configured && (
        <div className="relative mt-4 rounded-xl bg-surface-2 p-3 text-sm">
          <div className="mb-1 flex items-center gap-1.5 font-semibold">
            <InfoIcon className="h-4 w-4 text-info" /> Configure live AI voice
          </div>
          <ol className="list-decimal space-y-1 pl-5 text-muted">
            <li>Copy <code className="rounded bg-surface px-1">.env.example</code> to <code className="rounded bg-surface px-1">.env</code></li>
            <li>Set <code className="rounded bg-surface px-1">GEMINI_API_KEY=…</code> (free from Google AI Studio)</li>
            <li>Run <code className="rounded bg-surface px-1">docker compose up --build</code> again</li>
          </ol>
        </div>
      )}
    </section>
  );
}
