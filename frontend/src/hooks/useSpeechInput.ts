import { useCallback, useEffect, useRef, useState } from "react";

// Minimal typings for the (prefixed) Web Speech API, which TypeScript's DOM lib does not ship.
interface RecognitionAlternative { transcript: string }
interface RecognitionResult { isFinal: boolean; 0: RecognitionAlternative }
interface RecognitionEvent { resultIndex: number; results: ArrayLike<RecognitionResult> }
interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start(): void;
  stop(): void;
  abort(): void;
  onresult: ((e: RecognitionEvent) => void) | null;
  onend: (() => void) | null;
  onerror: ((e: { error: string }) => void) | null;
}
type RecognitionCtor = new () => Recognition;

function recognitionCtor(): RecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

interface Options {
  /** A finished phrase. */
  onFinal: (text: string) => void;
  /** Words heard so far in the current phrase (for live captions and barge-in). */
  onInterim?: (text: string) => void;
}

/**
 * Keyless voice input via the browser's built-in speech recognition (Chrome/Edge).
 * One tap starts a continuous session; the browser ends recognition after silences,
 * so it is restarted automatically until the owner taps again.
 * en-IN returns code-mixed Hinglish in Roman script, which matches the captions.
 */
export function useSpeechInput({ onFinal, onInterim }: Options) {
  const Ctor = recognitionCtor();
  const supported = Ctor !== null;
  const [active, setActive] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const recognition = useRef<Recognition | null>(null);
  const wanted = useRef(false);
  const handlers = useRef({ onFinal, onInterim });
  handlers.current = { onFinal, onInterim };

  const stop = useCallback(() => {
    wanted.current = false;
    setActive(false);
    recognition.current?.abort();
    recognition.current = null;
    handlers.current.onInterim?.("");
  }, []);

  const start = useCallback(() => {
    if (!Ctor) return;
    setError(null);
    wanted.current = true;
    const r = new Ctor();
    r.lang = "en-IN";
    r.continuous = true;
    r.interimResults = true;
    r.onresult = (e) => {
      let interim = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const result = e.results[i];
        const text = result[0].transcript.trim();
        if (result.isFinal) {
          handlers.current.onInterim?.("");
          if (text) handlers.current.onFinal(text);
        } else {
          interim += `${text} `;
        }
      }
      if (interim.trim()) handlers.current.onInterim?.(interim.trim());
    };
    r.onerror = (e) => {
      if (e.error === "not-allowed" || e.error === "service-not-allowed") {
        setError("Microphone permission denied. Allow the mic for this site, or type instead.");
        stop();
      } else if (e.error === "network") {
        setError("Browser speech service is unreachable. Type instead.");
        stop();
      }
      // "no-speech" and "aborted" are normal: onend restarts if the session is still wanted.
    };
    r.onend = () => {
      if (wanted.current) {
        try {
          r.start();
        } catch {
          /* already restarting */
        }
      }
    };
    recognition.current = r;
    try {
      r.start();
      setActive(true);
    } catch {
      setError("Could not start the microphone.");
      wanted.current = false;
    }
  }, [Ctor, stop]);

  useEffect(() => () => recognition.current?.abort(), []);

  return { supported, active, error, start, stop, toggle: () => (active ? stop() : start()) };
}
