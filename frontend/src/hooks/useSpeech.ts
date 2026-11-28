import { useCallback, useEffect, useState } from "react";

const STORAGE_KEY = "ceevaa.browserVoice";

function readPref(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) !== "off";
  } catch {
    return true;
  }
}

/**
 * Keyless read-aloud with the browser's built-in speech synthesis.
 * Clearly not AI: it only speaks text the deterministic backend produced.
 * Roman-script Hinglish sounds best with an Indian English voice, so prefer en-IN, then hi-IN.
 */
export function useSpeech() {
  const supported = typeof window !== "undefined" && "speechSynthesis" in window;
  const [enabled, setEnabled] = useState(readPref);
  const [voice, setVoice] = useState<SpeechSynthesisVoice | null>(null);
  const [speaking, setSpeaking] = useState(false);

  useEffect(() => {
    if (!supported) return;
    const pick = () => {
      const voices = window.speechSynthesis.getVoices();
      setVoice(
        voices.find((v) => v.lang === "en-IN") ??
          voices.find((v) => v.lang === "hi-IN") ??
          voices.find((v) => v.lang.startsWith("en")) ??
          null,
      );
    };
    pick();
    window.speechSynthesis.addEventListener("voiceschanged", pick);
    return () => window.speechSynthesis.removeEventListener("voiceschanged", pick);
  }, [supported]);

  const stop = useCallback(() => {
    if (!supported) return;
    window.speechSynthesis.cancel();
    setSpeaking(false);
  }, [supported]);

  const speak = useCallback(
    (text: string) => {
      if (!supported || !enabled || !text) return;
      window.speechSynthesis.cancel(); // newest message wins, like barge-in
      const utterance = new SpeechSynthesisUtterance(text);
      if (voice) utterance.voice = voice;
      utterance.lang = voice?.lang ?? "en-IN";
      utterance.rate = 1;
      utterance.onstart = () => setSpeaking(true);
      utterance.onend = utterance.onerror = () => setSpeaking(false);
      window.speechSynthesis.speak(utterance);
    },
    [supported, enabled, voice],
  );

  const toggle = useCallback(() => {
    setEnabled((on) => {
      const next = !on;
      try {
        localStorage.setItem(STORAGE_KEY, next ? "on" : "off");
      } catch {
        /* storage unavailable: preference lasts this session only */
      }
      if (!next && supported) window.speechSynthesis.cancel();
      return next;
    });
  }, [supported]);

  return { supported, enabled, speaking, voiceName: voice?.name ?? null, speak, stop, toggle };
}
