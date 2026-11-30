// Voice session logic kept pure so it can be unit-tested without a browser.

export type MicState = "unsupported" | "idle" | "connecting" | "listening" | "reconnecting" | "thinking" | "speaking";

export function micState(p: {
  supported: boolean;
  active: boolean; // the owner wants the mic on
  listening?: boolean; // the browser is actually capturing (defaults to `active`)
  connecting?: boolean; // a live session is being set up (first start, not a drop)
  busy: boolean;
  speaking: boolean;
}): MicState {
  if (!p.supported) return "unsupported";
  if (p.connecting) return "connecting";
  if (p.speaking) return "speaking"; // replies (and alerts) can speak even outside a mic session
  if (p.busy) return "thinking";
  if (!p.active) return "idle";
  return (p.listening ?? true) ? "listening" : "reconnecting";
}

export const MIC_LABEL: Record<MicState, { title: string; hint: string }> = {
  unsupported: { title: "Voice needs Chrome or Edge", hint: "Type instead below" },
  idle: { title: "Tap to talk", hint: "Speak naturally" },
  connecting: { title: "Connecting…", hint: "Getting ready, one moment" },
  listening: { title: "Listening…", hint: "Keep talking · tap to end" },
  reconnecting: { title: "Reconnecting mic…", hint: "One second" },
  thinking: { title: "Thinking…", hint: "Checking your records" },
  speaking: { title: "Speaking…", hint: "Talk over me any time · tap to end" },
};

const words = (s: string) =>
  s
    .toLowerCase()
    .replace(/(?<!\d)\.|\.(?!\d)/g, " ") // full stops split words; decimals like 1.2 stay intact
    .replace(/[^\p{L}\p{N}\s.]/gu, " ")
    .split(/\s+/)
    .filter((w) => w.length > 0);

/** Length (in words) of the longest run of `heard` that appears contiguously, in order, in `spoken`. */
export function longestSharedRun(heard: string[], spoken: string[]): number {
  let best = 0;
  for (let i = 0; i < heard.length; i++) {
    for (let j = 0; j < spoken.length; j++) {
      let k = 0;
      while (i + k < heard.length && j + k < spoken.length && heard[i + k] === spoken[j + k]) k++;
      if (k > best) best = k;
    }
  }
  return best;
}

/**
 * True when what the mic heard is Ceevaa's own reply coming back through the speakers
 * (browsers don't echo-cancel their own speech synthesis).
 *
 * Echo = a contiguous run of her sentence, in order ("Ho gaya" = the start of her reply).
 * An owner's answer only shares scattered words ("Haan confirm kar do" after
 * "...Confirm karein (haan / nahi)"), so it is never mistaken for echo. A single shared
 * word is never enough: "haan" must always get through.
 */
export function isLikelyEcho(heard: string, spoken: string): boolean {
  const h = words(heard);
  if (h.length === 0) return true;
  const s = words(spoken);
  if (s.length === 0) return false;
  const run = longestSharedRun(h, s);
  return run >= 2 && run / h.length >= 0.6;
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

export const MIC_GAVE_UP = "The mic stopped. Tap to start again.";

/**
 * What a tap on the big mic does. During a session a tap ALWAYS ends it (mic off, speech off),
 * even while Ceevaa is speaking; interrupting is done by talking over her. Outside a session a
 * tap starts listening (and silences anything being spoken, such as an alert).
 */
export function micTapAction(p: { supported: boolean; active: boolean }): "type" | "end" | "start" {
  if (!p.supported) return "type";
  return p.active ? "end" : "start";
}

/**
 * Browsers finalise a phrase only after a pause, so Ceevaa's own words picked up by the mic
 * can arrive just AFTER her reply finished. Keep comparing against what she said for a short tail.
 */
export const ECHO_TAIL_MS = 3000;

export interface SpokenRecord {
  text: string; // Roman caption of what was spoken
  speaking: boolean;
  endedAt: number | null;
}

/** The text to compare a heard phrase against, or "" when no echo is possible any more. */
export function echoReference(record: SpokenRecord, now: number): string {
  if (record.speaking) return record.text;
  if (record.endedAt !== null && now - record.endedAt <= ECHO_TAIL_MS) return record.text;
  return "";
}

/**
 * Should this tab read an alert aloud with the browser voice? Every open tab receives every alert.
 * - With a Gemini key, never: Gemini speaks alerts inside the live session (a second tab, or the
 *   tab itself, reading it too is the "two voices" bug). Without a session it is shown, not spoken.
 * - Keyless, only the tab the owner is looking at, so background tabs stay silent.
 */
export function shouldReadAlertAloud(p: { liveVoiceConfigured: boolean; tabVisible: boolean }): boolean {
  return !p.liveVoiceConfigured && p.tabVisible;
}


/**
 * Mic permission as the browser reports it. Only "denied" stops an alert from opening a live session:
 * browsers often report "prompt" even after the owner allowed the mic ("Allow this time"), and that
 * made alerts silent (field bug). At worst the browser asks once, right after the owner's own action.
 */
export async function micPermission(): Promise<PermissionState | "unknown"> {
  try {
    return (await navigator.permissions.query({ name: "microphone" as PermissionName })).state;
  } catch {
    return "unknown"; // no Permissions API: try anyway
  }
}


/**
 * Live mode mic tap. While a session is being set up a tap is ignored: it used to stop the session
 * that was about to start (an alert opening one, or the owner's own first tap tapped twice).
 */
export function liveMicTap(status: "idle" | "connecting" | "live" | "error"): "start" | "stop" | "ignore" {
  if (status === "connecting") return "ignore";
  return status === "live" ? "stop" : "start";
}
