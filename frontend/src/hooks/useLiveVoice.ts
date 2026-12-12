import { useCallback, useEffect, useRef, useState } from "react";
import { EchoGate, PcmPlayer, rms } from "../lib/audio";
import type { Evidence } from "../lib/api";

export type LiveEvent =
  | { type: "session.ready"; conversation_id: string; conversation_created: boolean; model: string }
  | { type: "transcript"; role: "owner" | "assistant"; text: string; final: boolean; turn: number;
      evidence?: Evidence[] }
  | { type: "tool"; name: string; status: "started" | "completed"; ok?: boolean; summary?: string;
      pending_action_id?: string | null; resolved?: { id: string; status: "confirmed" | "cancelled" } | null;
      source_refs?: string[]; turn: number }
  | { type: "interrupted"; turn: number }
  | { type: "turn.complete"; turn: number }
  | { type: "error"; message: string }
  | { type: "session.ended"; reason: string };

export type LiveStatus = "idle" | "connecting" | "live" | "error";

/** What to send as soon as a session opened for it is ready. */
export type LiveFirst = { text: string } | { alertId: number } | { documentId: string };

const log = (...args: unknown[]) => console.debug("[ceevaa:live]", ...args);

/**
 * Live voice via the backend's Gemini Live relay. One tap: token -> WebSocket -> mic stream.
 * Audio plays as it streams; an `interrupted` event flushes playback at once (barge-in).
 */
export function useLiveVoice(onEvent: (event: LiveEvent) => void) {
  const [status, setStatus] = useState<LiveStatus>("idle");
  const [speaking, setSpeaking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [micOff, setMicOff] = useState(false); // session running typed-only (mic blocked or missing)
  const ws = useRef<WebSocket | null>(null);
  const player = useRef<PcmPlayer | null>(null);
  const mic = useRef<{ stream: MediaStream; ctx: AudioContext } | null>(null);
  // Messages sent before the session is ready (a chip or an alert that opened it).
  const queued = useRef<Record<string, unknown>[]>([]);
  const handler = useRef(onEvent);
  handler.current = onEvent;

  const cleanup = useCallback(async () => {
    mic.current?.stream.getTracks().forEach((t) => t.stop());
    await mic.current?.ctx.close().catch(() => undefined);
    mic.current = null;
    queued.current = [];
    await player.current?.close();
    player.current = null;
    const socket = ws.current;
    ws.current = null;
    if (socket && socket.readyState <= WebSocket.OPEN) socket.close();
    setSpeaking(false);
  }, []);

  const stop = useCallback(async () => {
    log("stop");
    try {
      ws.current?.readyState === WebSocket.OPEN && ws.current.send(JSON.stringify({ type: "end" }));
    } catch {
      /* socket already gone */
    }
    await cleanup();
    setStatus("idle");
  }, [cleanup]);

  const start = useCallback(
    async (conversationId: string | null, resume: boolean, first?: LiveFirst) => {
      setError(null);
      queued.current = !first ? [] : "text" in first ? [{ type: "text", text: first.text }]
        : "documentId" in first ? [{ type: "document", document_id: first.documentId }]
        : [{ type: "alert", alert_id: first.alertId }];
      setStatus("connecting");
      try {
        // Create audio contexts inside the tap so browsers allow playback.
        player.current = new PcmPlayer(24000);
        player.current.onActiveChange = setSpeaking;
        await player.current.resume();

        // The mic is optional when the session starts from typed text, a scan or an alert: Ceevaa still replies
        // aloud and the owner types. Only a mic tap needs the mic.
        let capture: AudioWorkletNode | null = null;
        try {
          const stream = await navigator.mediaDevices.getUserMedia({
            audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
          });
          const ctx = new AudioContext();
          await ctx.audioWorklet.addModule("/worklets/pcm-capture.js");
          const source = ctx.createMediaStreamSource(stream);
          capture = new AudioWorkletNode(ctx, "pcm-capture");
          source.connect(capture);
          mic.current = { stream, ctx };
          setMicOff(false);
        } catch (e) {
          if (!first) throw e;
          log("no mic; continuing typed-only", e);
          setMicOff(true);
        }

        const res = await fetch("/api/voice/session", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ conversation_id: conversationId, resume }),
        });
        if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail ?? `HTTP ${res.status}`);
        const { token } = await res.json();

        const proto = location.protocol === "https:" ? "wss" : "ws";
        const socket = new WebSocket(`${proto}://${location.host}/api/voice/ws?token=${encodeURIComponent(token)}`);
        socket.binaryType = "arraybuffer";
        ws.current = socket;

        const gate = new EchoGate();
        const silence = new Int16Array(640).buffer;
        if (capture) capture.port.onmessage = (e: MessageEvent<ArrayBuffer>) => {
          if (socket.readyState !== WebSocket.OPEN) return;
          const playing = player.current?.isActive() ?? false;
          const pass = gate.pass(rms(new Int16Array(e.data)), playing, performance.now());
          socket.send(pass ? e.data : silence);
        };
        socket.onmessage = (e) => {
          if (e.data instanceof ArrayBuffer) {
            player.current?.play(e.data);
            return;
          }
          const event = JSON.parse(e.data) as LiveEvent;
          if (event.type !== "transcript") log(event.type, event);
          if (event.type === "session.ready") {
            setStatus("live");
            for (const message of queued.current) socket.send(JSON.stringify(message));
            queued.current = [];
          }
          if (event.type === "interrupted") player.current?.flush(); // owner barged in
          if (event.type === "error") setError(event.message);
          handler.current(event);
        };
        socket.onclose = () => {
          log("socket closed");
          if (ws.current === socket) {
            void cleanup();
            setStatus((s) => (s === "error" ? s : "idle"));
          }
        };
        socket.onerror = () => setError("Live voice connection failed.");
      } catch (e) {
        const message =
          e instanceof DOMException && e.name === "NotAllowedError"
            ? "Mic permission was denied. Allow the mic in your browser."
            : e instanceof Error ? e.message : "Live voice could not start.";
        log("start failed", message);
        setError(message);
        setStatus("error");
        await cleanup();
      }
    },
    [cleanup],
  );

  /** Typed text or a tapped chip goes into the same live conversation (queued while it is connecting). */
  const sendText = useCallback(
    (text: string) => {
      player.current?.flush();
      if (status === "live" && ws.current?.readyState === WebSocket.OPEN) {
        ws.current.send(JSON.stringify({ type: "text", text }));
        return true;
      }
      if (status === "connecting") {
        queued.current.push({ type: "text", text });
        return true;
      }
      return false;
    },
    [status],
  );

  /** Tap while Ceevaa speaks: silence her locally (the server also sees the barge-in via audio). */
  const silence = useCallback(() => player.current?.flush(), []);

  useEffect(() => () => void cleanup(), [cleanup]);

  return { status, active: status === "live" || status === "connecting", speaking, error, micOff, start, stop, sendText, silence };
}
