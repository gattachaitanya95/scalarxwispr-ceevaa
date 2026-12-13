/**
 * "Hi Ceevaa" wake word, matched in what the browser's speech recognition heard.
 *
 * "Ceevaa" is not a dictionary word, so recognisers write it many ways ("hi seva", "hey shiva", "hi see va",
 * "hello cheeva", "ok c va"). One greeting plus one of those sounds counts; whatever follows is the owner's
 * first question ("Hi Ceevaa, aaj ka business update" -> "aaj ka business update").
 */
const GREETING = String.raw`(?:hi+|hey|hay|hai|hello|ok(?:ay)?)`;
// c/s/sh/ch/j/z + a long "ee" + v/w/b + "a": ceeva, cheeva, shiva, siva, seva, sewa, jeeva, ziva, seeba ...
const NAME = String.raw`(?:(?:c|s|sh|ch|j|z)(?:ee|ea|ie|i|e|y)\s?(?:v|w|b)a+h?|c\.?\s?va+h?)`;
const WAKE = new RegExp(String.raw`\b${GREETING}[\s,.!]+${NAME}\b[\s,.!?]*`, "i");

export function matchWake(heard: string): { rest: string } | null {
  const m = WAKE.exec(heard);
  if (!m) return null;
  const rest = heard.slice(m.index + m[0].length).replace(/^[\s,.!?]+|[\s,.!?]+$/g, "");
  return { rest };
}

/** A soft two-note chime: the owner hears that Ceevaa woke up without looking at the screen. */
export function chime(): void {
  try {
    const ctx = new AudioContext();
    [660, 880].forEach((freq, i) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, ctx.currentTime + i * 0.12);
      gain.gain.exponentialRampToValueAtTime(0.15, ctx.currentTime + i * 0.12 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + i * 0.12 + 0.18);
      osc.connect(gain).connect(ctx.destination);
      osc.start(ctx.currentTime + i * 0.12);
      osc.stop(ctx.currentTime + i * 0.12 + 0.2);
    });
    window.setTimeout(() => void ctx.close(), 600);
  } catch {
    /* no audio: the screen still shows the session opening */
  }
}
