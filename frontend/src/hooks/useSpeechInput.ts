import { useCallback, useEffect, useRef, useState } from "react";
import { MIC_GAVE_UP, RESTART_DELAY_MS, WATCHDOG_MS, recentFailures, shouldGiveUp } from "../lib/mic";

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
  onstart: (() => void) | null;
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

const log = (...args: unknown[]) => console.debug("[ceevaa:mic]", ...args);

interface Options {
  onFinal: (text: string) => void;
  onInterim?: (text: string) => void;
}

/**
 * Keyless voice input via the browser's built-in speech recognition (Chrome/Edge).
 *
 * Browsers end recognition by themselves (silence, time limits, network blips). We keep
 * what the owner *wants* (`active`) separate from what the browser is *doing* (`listening`),
 * restart with a fresh recogniser after a short pause, run a watchdog for silent deaths,
 * and give up with a clear message after a burst of failures.
 */
export function useSpeechInput({ onFinal, onInterim }: Options) {
  const Ctor = recognitionCtor();
  const supported = Ctor !== null;
  const [active, setActive] = useState(false);
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const wanted = useRef(false);
  const current = useRef<Recognition | null>(null);
  const listeningRef = useRef(false);
  const lastAlive = useRef(0); // last time a recogniser was confirmed running
  const failures = useRef<number[]>([]);
  const restartTimer = useRef<number | undefined>(undefined);
  const handlers = useRef({ onFinal, onInterim });
  handlers.current = { onFinal, onInterim };

  const setLive = (value: boolean) => {
    listeningRef.current = value;
    setListening(value);
    if (value) lastAlive.current = Date.now();
  };

  const teardown = () => {
    window.clearTimeout(restartTimer.current);
    const r = current.current;
    current.current = null;
    if (r) {
      r.onstart = r.onresult = r.onend = r.onerror = null;
      try {
        r.abort();
      } catch {
        /* already stopped */
      }
    }
    setLive(false);
  };

  const stop = useCallback((reason?: string) => {
    log("stop", reason ?? "user");
    wanted.current = false;
    teardown();
    setActive(false);
    handlers.current.onInterim?.("");
    if (reason) setError(reason);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const fail = (why: string) => {
    const now = Date.now();
    failures.current = [...recentFailures(failures.current, now), now];
    log("failure", why, failures.current.length);
    if (shouldGiveUp(failures.current, now)) stop(MIC_GAVE_UP);
  };

  const launch = () => {
    if (!Ctor || !wanted.current) return;
    teardown();
    lastAlive.current = Date.now(); // watchdog measures from this launch, so it can't pre-empt the restart timer
    const r = new Ctor();
    let started = false;
    r.lang = "en-IN";
    r.continuous = true;
    r.interimResults = true;
    r.onstart = () => {
      started = true;
      log("start");
      setLive(true);
    };
    r.onresult = (e) => {
      lastAlive.current = Date.now();
      let interim = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const result = e.results[i];
        const text = result[0].transcript.trim();
        if (result.isFinal) {
          handlers.current.onInterim?.("");
          if (text) {
            log("final", text);
            handlers.current.onFinal(text);
          }
        } else {
          interim += `${text} `;
        }
      }
      if (interim.trim()) handlers.current.onInterim?.(interim.trim());
    };
    r.onerror = (e) => {
      log("error", e.error);
      if (e.error === "not-allowed" || e.error === "service-not-allowed") {
        stop("Mic ki permission nahi mili. Browser mein mic allow karein, ya type karein.");
      } else if (e.error === "audio-capture") {
        stop("Koi mic nahi mila. Mic jod kar dobara tap karein, ya type karein.");
      } else if (e.error === "network") {
        fail("network");
      }
      // "no-speech" and "aborted" are routine: onend schedules a restart.
    };
    r.onend = () => {
      log("end", started ? "after start" : "before start");
      if (current.current !== r) return; // superseded
      setLive(false);
      if (!started) fail("ended before starting");
      if (wanted.current) {
        window.clearTimeout(restartTimer.current);
        restartTimer.current = window.setTimeout(launch, RESTART_DELAY_MS);
      }
    };
    current.current = r;
    try {
      r.start();
    } catch (err) {
      log("start threw", err);
      fail("start threw");
      if (wanted.current) restartTimer.current = window.setTimeout(launch, RESTART_DELAY_MS);
    }
  };

  const start = useCallback(() => {
    if (!Ctor) return;
    setError(null);
    failures.current = [];
    wanted.current = true;
    setActive(true);
    launch();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [Ctor]);

  // Watchdog: wanted but not listening for too long (a silent death) -> relaunch.
  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(() => {
      if (wanted.current && !listeningRef.current && Date.now() - lastAlive.current > WATCHDOG_MS) {
        log("watchdog relaunch");
        lastAlive.current = Date.now();
        launch();
      }
    }, 1000);
    return () => window.clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  useEffect(() => () => teardown(), []); // eslint-disable-line react-hooks/exhaustive-deps

  return {
    supported,
    active,
    listening,
    error,
    start,
    stop: () => stop(),
    toggle: () => (wanted.current ? stop() : start()),
  };
}
