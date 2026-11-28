// Voice session logic kept pure so it can be unit-tested without a browser.

export type MicState = "unsupported" | "idle" | "listening" | "thinking" | "speaking";

export function micState(p: { supported: boolean; active: boolean; busy: boolean; speaking: boolean }): MicState {
  if (!p.supported) return "unsupported";
  if (p.speaking) return "speaking"; // replies (and alerts) can speak even outside a mic session
  if (p.busy) return "thinking";
  return p.active ? "listening" : "idle";
}

export const MIC_LABEL: Record<MicState, { title: string; hint: string }> = {
  unsupported: { title: "Voice needs Chrome or Edge", hint: "Type instead below" },
  idle: { title: "Tap to talk", hint: "Hindi, English ya dono" },
  listening: { title: "Sun rahi hoon…", hint: "Bolte rahiye · tap to end" },
  thinking: { title: "Soch rahi hoon…", hint: "Records check ho rahe hain" },
  speaking: { title: "Bol rahi hoon…", hint: "Beech mein bol sakte hain" },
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
