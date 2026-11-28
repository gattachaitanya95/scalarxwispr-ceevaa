import { useCallback, useEffect, useRef, useState } from "react";
import { type SpokenRecord, echoReference } from "../lib/mic";

const STORAGE_KEY = "ceevaa.browserVoice";

function readPref(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) !== "off";
  } catch {
    return true;
  }
}

/** Best Hindi voice first: neural/online voices sound far less robotic than the local ones. */
export function pickVoice(voices: SpeechSynthesisVoice[]): SpeechSynthesisVoice | null {
  const hindi = voices.filter((v) => v.lang.toLowerCase().replace("_", "-").startsWith("hi"));
  const score = (v: SpeechSynthesisVoice) =>
    (/natural|neural/i.test(v.name) ? 4 : 0) + (/online/i.test(v.name) ? 2 : 0) + (/google/i.test(v.name) ? 1 : 0);
  if (hindi.length) return [...hindi].sort((a, b) => score(b) - score(a))[0];
  return voices.find((v) => v.lang === "en-IN") ?? voices.find((v) => v.lang.startsWith("en")) ?? null;
}

/**
 * Read-aloud with the browser's speech synthesis. Clearly not AI: it speaks text the
 * deterministic backend produced. With a Hindi voice it reads the Devanagari version
 * (`speech`), so it sounds Hindi; otherwise it falls back to the Roman caption.
 */
export function useSpeech() {
  const supported = typeof window !== "undefined" && "speechSynthesis" in window;
  const [enabled, setEnabled] = useState(readPref);
  const [voice, setVoice] = useState<SpeechSynthesisVoice | null>(null);
  const [speaking, setSpeaking] = useState(false);
  // What Ceevaa said and when she stopped: the mic compares heard phrases against it (echo filter).
  const spoken = useRef<SpokenRecord>({ text: "", speaking: false, endedAt: null });

  useEffect(() => {
    if (!supported) return;
    const pick = () => setVoice(pickVoice(window.speechSynthesis.getVoices()));
    pick();
    window.speechSynthesis.addEventListener("voiceschanged", pick);
    return () => window.speechSynthesis.removeEventListener("voiceschanged", pick);
  }, [supported]);

  const hindi = !!voice && voice.lang.toLowerCase().startsWith("hi");

  const stop = useCallback(() => {
    if (!supported) return;
    window.speechSynthesis.cancel();
    // Keep the text: the tail of what was already said can still reach the mic.
    if (spoken.current.speaking) spoken.current = { ...spoken.current, speaking: false, endedAt: Date.now() };
    setSpeaking(false);
  }, [supported]);

  const speak = useCallback(
    (caption: string, devanagari?: string) => {
      if (!supported || !enabled || !caption) return;
      window.speechSynthesis.cancel(); // newest message wins
      const useHindi = hindi && !!devanagari;
      const utterance = new SpeechSynthesisUtterance(useHindi ? devanagari : caption);
      if (voice) utterance.voice = voice;
      utterance.lang = useHindi ? voice!.lang : voice?.lang ?? "en-IN";
      utterance.rate = 0.95;
      spoken.current = { text: caption, speaking: true, endedAt: null };
      utterance.onstart = () => setSpeaking(true);
      utterance.onend = utterance.onerror = () => {
        if (spoken.current.text === caption) spoken.current = { text: caption, speaking: false, endedAt: Date.now() };
        setSpeaking(false);
      };
      window.speechSynthesis.speak(utterance);
    },
    [supported, enabled, voice, hindi],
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

  return {
    supported,
    enabled,
    speaking,
    hindi,
    voiceName: voice?.name ?? null,
    /** Text a heard phrase must be compared with (while speaking and for a short tail after). */
    echoText: () => echoReference(spoken.current, Date.now()),
    speak,
    stop,
    toggle,
  };
}
