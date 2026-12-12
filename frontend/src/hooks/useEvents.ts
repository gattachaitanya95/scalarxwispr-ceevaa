import { useEffect, useRef, useState } from "react";
import type { Alert, ScannedNote } from "../lib/api";

export type AppEvent =
  | { type: "hello"; mode: string }
  | { type: "alert.created"; alert: Alert }
  | { type: "state.changed"; reason: string }
  | { type: "clock.changed"; now: string }
  | { type: "conversations.changed"; id: string; captions?: boolean }
  | { type: "document.ready"; document: ScannedNote; facts: string }
  | { type: "pong" };

export type LinkState = "connecting" | "open" | "reconnecting";

/** App-level event socket with automatic reconnect (exponential backoff, capped). */
export function useEvents(onEvent: (event: AppEvent) => void): LinkState {
  const [link, setLink] = useState<LinkState>("connecting");
  const handler = useRef(onEvent);
  handler.current = onEvent;

  useEffect(() => {
    let socket: WebSocket | null = null;
    let retry = 0;
    let timer: number | undefined;
    let ping: number | undefined;
    let closed = false;

    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(`${proto}://${location.host}/api/events`);
      socket.onopen = () => {
        retry = 0;
        setLink("open");
        ping = window.setInterval(() => socket?.readyState === WebSocket.OPEN && socket.send("ping"), 25_000);
      };
      socket.onmessage = (e) => {
        try {
          handler.current(JSON.parse(e.data) as AppEvent);
        } catch {
          /* ignore malformed frames */
        }
      };
      socket.onclose = () => {
        window.clearInterval(ping);
        if (closed) return;
        setLink("reconnecting");
        timer = window.setTimeout(connect, Math.min(10_000, 500 * 2 ** retry++));
      };
    };
    connect();
    return () => {
      closed = true;
      window.clearTimeout(timer);
      window.clearInterval(ping);
      socket?.close();
    };
  }, []);

  return link;
}
