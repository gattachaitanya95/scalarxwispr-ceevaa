// Voice session logic kept pure so it can be unit-tested without a browser.

export type MicState = "unsupported" | "idle" | "listening" | "reconnecting" | "thinking" | "speaking";

export function micState(p: {
  supported: boolean;
  active: boolean; // the owner wants the mic on
  listening?: boolean; // the browser is actually capturing (defaults to `active`)
  busy: boolean;
  speaking: boolean;
}): MicState {
  if (!p.supported) return "unsupported";
  if (p.speaking) return "speaking"; // replies (and alerts) can speak even outside a mic session
  if (p.busy) return "thinking";
  if (!p.active) return "idle";
  return (p.listening ?? true) ? "listening" : "reconnecting";
}

export const MIC_LABEL: Record<MicState, { title: string; hint: string }> = {
  unsupported: { title: "Voice needs Chrome or Edge", hint: "Type instead below" },
  idle: { title: "Tap to talk", hint: "Hindi, English ya dono" },
  listening: { title: "Sun rahi hoon…", hint: "Bolte rahiye · tap to end" },
  reconnecting: { title: "Mic dobara jud raha hai…", hint: "Ek second" },
  thinking: { title: "Soch rahi hoon…", hint: "Records check ho rahe hain" },
  speaking: { title: "Bol rahi hoon…", hint: "Beech mein bol sakte hain · tap to end" },
};

const words = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s.]/gu, " ")
    .split(/\s+/)
    .filter((w) => w.length > 1);

/**
 * True when what the mic heard is mostly Ceevaa's own reply coming back through the
 * speakers (no echo cancellation for browser speech synthesis). Real interruptions
 * use words that are not in the reply, so they get through.
 */
export function isLikelyEcho(heard: string, spoken: string): boolean {
  const h = words(heard);
  if (h.length === 0) return true;
  const replyWords = new Set(words(spoken));
  if (replyWords.size === 0) return false;
  const overlap = h.filter((w) => replyWords.has(w)).length / h.length;
  return overlap >= 0.6;
}

/** Restart policy for browser speech recognition: retry quickly, but give up after a burst of failures. */
export const RESTART_DELAY_MS = 300;
export const WATCHDOG_MS = 3000;
export const MAX_FAILURES = 5;
export const FAILURE_WINDOW_MS = 20_000;

/** Failures still inside the window, newest included. */
export function recentFailures(failures: number[], now: number): number[] {
  return failures.filter((t) => now - t <= FAILURE_WINDOW_MS);
}

export function shouldGiveUp(failures: number[], now: number): boolean {
  return recentFailures(failures, now).length >= MAX_FAILURES;
}

export const MIC_GAVE_UP = "Mic band ho gaya. Tap karke dobara shuru karein.";

/**
 * What a tap on the big mic does. During a session a tap ALWAYS ends it (mic off, speech off),
 * even while Ceevaa is speaking; interrupting is done by talking over her. Outside a session a
 * tap starts listening (and silences anything being spoken, such as an alert).
 */
export function micTapAction(p: { supported: boolean; active: boolean }): "type" | "end" | "start" {
  if (!p.supported) return "type";
  return p.active ? "end" : "start";
}
