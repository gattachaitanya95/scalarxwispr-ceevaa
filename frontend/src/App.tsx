import { useEffect, useState } from "react";

type Health = {
  status: string;
  mode: "keyless_demo" | "live_voice";
  business_data_provider: string;
  voice: { configured: boolean; reason: string | null };
};

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [eventsLink, setEventsLink] = useState<"connecting" | "open" | "closed">("connecting");

  useEffect(() => {
    fetch("/api/health")
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => setHealth(null));

    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/api/events`);
    ws.onmessage = (e) => {
      if (JSON.parse(e.data).type === "hello") setEventsLink("open");
    };
    ws.onclose = () => setEventsLink("closed");
    return () => ws.close();
  }, []);

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col items-center justify-center gap-6 px-4 text-center">
      <h1 className="text-4xl font-bold tracking-tight">Ceevaa</h1>
      <p className="text-stone-600 dark:text-stone-400">Sweet Crumbs Bakery</p>
      <div className="flex flex-wrap justify-center gap-2 text-sm">
        <span className="rounded-full bg-amber-100 px-3 py-1 text-amber-900 dark:bg-amber-900/40 dark:text-amber-200">
          {health ? (health.mode === "live_voice" ? "Live voice" : "No-key demo") : "Connecting…"}
        </span>
        <span className="rounded-full bg-stone-200 px-3 py-1 dark:bg-stone-800">
          Data: {health?.business_data_provider ?? "…"}
        </span>
        <span className="rounded-full bg-stone-200 px-3 py-1 dark:bg-stone-800" data-testid="events-link">
          Events: {eventsLink}
        </span>
      </div>
    </main>
  );
}
