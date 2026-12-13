import { useEffect, useRef, useState } from "react";
import { matchWake } from "../lib/wake";

// Minimal typings for the (prefixed) Web Speech API, which TypeScript's DOM lib does not ship.
interface Alternative { transcript: string }
interface Result { isFinal: boolean; 0: Alternative }
interface ResultEvent { resultIndex: number; results: ArrayLike<Result> }
interface Recognition {
  lang: string; continuous: boolean; interimResults: boolean;
  start(): void; stop(): void; abort(): void;
  onresult: ((e: ResultEvent) => void) | null;
  onend: (() => void) | null;
  onerror: ((e: { error: string }) => void) | null;
}
type Ctor = new () => Recognition;

function ctor(): Ctor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: Ctor; webkitSpeechRecognition?: Ctor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

const log = (...a: unknown[]) => console.debug("[ceevaa:wake]", ...a);
const INTERIM_WAIT_MS = 1200; // heard "Hi Ceevaa" but the sentence has not finished: wait this long for the rest

/**
 * Listens for "Hi Ceevaa" with the browser's own speech recognition (Chrome / Edge) while hands-free is on and no
 * live session is open (the session owns the mic then). Nothing reaches Gemini until the wake word is heard.
 */
export function useWakeWord({ enabled, paused, onWake }: { enabled: boolean; paused: boolean; onWake: (rest: string) => void }) {
  const supported = !!ctor();
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const wake = useRef(onWake);
  wake.current = onWake;

  useEffect(() => {
    const Rec = ctor();
    if (!enabled || paused || !Rec) {
      setListening(false);
      return;
    }
    let stopped = false;
    let rec: Recognition | null = null;
    let timer: number | undefined;
    let fired = false;

    const fire = (rest: string) => {
      if (fired) return;
      fired = true;
      window.clearTimeout(timer);
      log("woke", JSON.stringify(rest));
      rec?.abort();
      wake.current(rest);
    };

    const begin = () => {
      if (stopped) return;
      fired = false;
      rec = new Rec();
      rec.lang = "en-IN"; // Indian English hears "Ceevaa" and Hinglish best of the browser's options
      rec.continuous = true;
      rec.interimResults = true;
      rec.onresult = (e) => {
        const last = e.results[e.results.length - 1];
        const hit = matchWake(last[0].transcript);
        if (!hit) return;
        window.clearTimeout(timer);
        if (last.isFinal) fire(hit.rest);
        else timer = window.setTimeout(() => fire(matchWake(last[0].transcript)?.rest ?? hit.rest), INTERIM_WAIT_MS);
      };
      rec.onerror = (e) => {
        if (e.error === "not-allowed" || e.error === "service-not-allowed") {
          stopped = true;
          setError("Hands-free needs the microphone: allow it for this site.");
          setListening(false);
        } else if (e.error !== "no-speech" && e.error !== "aborted") {
          log("error", e.error);
        }
      };
      // Chrome ends recognition on its own (silence, about a minute): start again while still armed.
      rec.onend = () => {
        if (!stopped && !fired) window.setTimeout(begin, 300);
      };
      try {
        rec.start();
        setListening(true);
        setError(null);
      } catch (err) {
        log("start failed", err);
        window.setTimeout(begin, 1000);
      }
    };

    begin();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      rec?.abort();
      setListening(false);
    };
  }, [enabled, paused]);

  return { supported, listening, error };
}
