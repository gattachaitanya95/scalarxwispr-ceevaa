import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { AlertInbox } from "./components/AlertInbox";
import { BusinessPanel } from "./components/BusinessPanel";
import { Composer } from "./components/Composer";
import { GuidedActions, type GuidedStep } from "./components/GuidedActions";
import { Header } from "./components/Header";
import { Transcript } from "./components/Transcript";
import { VoiceHero } from "./components/VoiceHero";
import { type AppEvent, useEvents } from "./hooks/useEvents";
import { useSpeech } from "./hooks/useSpeech";
import { type Alert, ApiError, type ChatResponse, type DemoState, type Intent, api } from "./lib/api";
import { conversationReducer, initialConversation } from "./lib/conversation";

type Tab = "chat" | "business";

export default function App() {
  const [state, setState] = useState<DemoState | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [conv, dispatch] = useReducer(conversationReducer, initialConversation);
  const [completed, setCompleted] = useState<Set<string>>(new Set());
  const [inboxOpen, setInboxOpen] = useState(false);
  const [tab, setTab] = useState<Tab>("chat");
  const [toast, setToast] = useState<Alert | null>(null);
  const speech = useSpeech();
  const hydrated = useRef(false);

  const refresh = useCallback(async () => {
    try {
      const next = await api.state();
      setState(next);
      setLoadError(null);
      if (!hydrated.current) {
        hydrated.current = true;
        dispatch({ type: "hydrate", messages: next.messages, alerts: next.alerts });
      }
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "Backend unavailable");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const now = () => state?.clock.now ?? new Date().toISOString();

  const showAlert = useCallback(
    (alert: Alert) => {
      dispatch({ type: "alert", alert });
      setToast(alert);
      speech.speak(alert.message);
    },
    [speech],
  );

  const link = useEvents((event: AppEvent) => {
    if (event.type === "alert.created") showAlert(event.alert);
    if (event.type === "state.changed" || event.type === "clock.changed" || event.type === "alert.created") void refresh();
  });

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 7000);
    return () => window.clearTimeout(t);
  }, [toast]);

  const run = useCallback(
    async (ownerText: string, body: { message?: string; intent?: Intent; args?: Record<string, unknown> }) => {
      dispatch({ type: "owner", text: ownerText, at: now() });
      dispatch({ type: "busy", busy: true });
      speech.stop();
      try {
        const response: ChatResponse = await api.chat(body);
        dispatch({ type: "reply", response, at: now() });
        const confirm = response.tool_calls.find((c) => c.name === "confirm_pending_action");
        const cancel = response.tool_calls.find((c) => c.name === "cancel_pending_action");
        if (confirm?.ok) dispatch({ type: "resolve", pendingId: String(confirm.args.pending_action_id), status: "confirmed" });
        if (cancel?.ok) dispatch({ type: "resolve", pendingId: String(cancel.args.pending_action_id), status: "cancelled" });
        speech.speak(response.reply);
        return response;
      } catch (e) {
        dispatch({ type: "error", text: e instanceof ApiError ? e.message : "Could not reach Ceevaa. Is the backend running?", at: now() });
        return null;
      } finally {
        dispatch({ type: "busy", busy: false });
        void refresh();
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [speech, refresh, state?.clock.now],
  );

  const onStep = async (step: GuidedStep) => {
    setTab("chat");
    const response = await run(step.message, { intent: step.intent, args: step.args, message: step.message });
    if (response) setCompleted((done) => new Set(done).add(step.key));
  };

  const clockAction = async (action: () => Promise<{ now: string; check?: { alerts: Alert[] } }>) => {
    try {
      const result = await action();
      result.check?.alerts.forEach(showAlert);
    } catch (e) {
      dispatch({ type: "error", text: e instanceof Error ? e.message : "Clock change failed", at: now() });
    }
    void refresh();
  };

  const onReset = async () => {
    speech.stop();
    await api.reset();
    dispatch({ type: "clear" });
    setCompleted(new Set());
    setToast(null);
    void refresh();
  };

  if (!state) {
    return (
      <div className="grid h-full place-items-center p-6 text-center text-sm text-muted">
        {loadError ? `Cannot reach the Ceevaa backend: ${loadError}` : "Loading Sweet Crumbs Bakery…"}
      </div>
    );
  }

  const busy = conv.busy;
  const voice = state.capabilities.voice;

  return (
    <div className="min-h-full">
      <Header
        liveVoice={voice.configured}
        clockNow={state.clock.now}
        unread={state.unread_alerts}
        link={link}
        speechSupported={speech.supported}
        speechOn={speech.enabled}
        onToggleSpeech={speech.toggle}
        onOpenAlerts={() => setInboxOpen(true)}
      />

      <main className="mx-auto grid max-w-6xl gap-4 px-4 py-4 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="space-y-4">
          <VoiceHero configured={voice.configured} reason={voice.reason} />

          <div className="grid grid-cols-2 rounded-xl border border-line bg-surface p-1 lg:hidden" role="tablist">
            {(["chat", "business"] as Tab[]).map((t) => (
              <button
                key={t}
                role="tab"
                aria-selected={tab === t}
                onClick={() => setTab(t)}
                className={`rounded-lg py-1.5 text-sm font-semibold ${tab === t ? "bg-accent text-accent-ink" : "text-muted"}`}
              >
                {t === "chat" ? "Conversation" : "Business"}
              </button>
            ))}
          </div>

          <section className={`card flex flex-col overflow-hidden ${tab === "chat" ? "" : "hidden lg:flex"}`}>
            <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
              <h2 className="text-sm font-bold">Conversation</h2>
              <span className="text-xs text-muted">
                {speech.supported && speech.enabled ? "Browser voice · not AI" : "Text replies"} · Hindi-English
              </span>
            </div>
            <div className="h-[46vh] min-h-[320px] overflow-y-auto lg:h-[50vh]">
              <Transcript
                turns={conv.turns}
                busy={busy}
                onConfirm={(id) => run("Haan, record karo", { intent: "confirm", args: { pending_action_id: id }, message: "Haan" })}
                onCancel={(id) => run("Nahi", { intent: "cancel", args: { pending_action_id: id }, message: "Nahi" })}
                resolvedAlerts={new Set(state.alerts.filter((a) => a.read_at).map((a) => a.id))}
                onDeliveryArrived={async (alertId) => {
                  await api.readAlert(alertId);
                  await run("Haan, delivery aa gayi", { intent: "record_receipt", message: "Haan, delivery aa gayi" });
                }}
                onDismissAlert={async (id) => {
                  await api.readAlert(id);
                  void refresh();
                }}
                onSpeak={speech.supported ? (text) => speech.speak(text) : undefined}
              />
            </div>
            <Composer disabled={busy} onSend={(text) => run(text, { message: text })} />
          </section>

          <div className={tab === "chat" ? "" : "hidden lg:block"}>
            <GuidedActions
              disabled={busy}
              completed={completed}
              onStep={onStep}
              onJumpToEvening={() => clockAction(() => api.setClock(`${state.clock.today}T18:10:00+05:30`))}
              onAdvanceHour={() => clockAction(() => api.advanceClock(60))}
              onReset={onReset}
            />
          </div>
        </div>

        <aside className={tab === "business" ? "" : "hidden lg:block"}>
          <BusinessPanel state={state} />
        </aside>
      </main>

      <footer className="mx-auto max-w-6xl px-4 pb-8 pt-2 text-center text-[11px] text-muted">
        Ceevaa prototype · fictional bakery data · numbers computed by deterministic business rules, never by the AI
      </footer>

      {toast && (
        <button
          onClick={() => {
            setToast(null);
            setTab("chat");
          }}
          className={`fixed inset-x-4 top-16 z-30 mx-auto max-w-md rounded-2xl border p-3 text-left text-sm shadow-lg animate-rise sm:bottom-4 sm:left-auto sm:right-4 sm:top-auto ${
            toast.severity === "critical" ? "border-crit/40 bg-crit-soft" : toast.severity === "warning" ? "border-warn/40 bg-warn-soft" : "border-info/30 bg-info-soft"
          }`}
        >
          <div className="font-semibold">{toast.title}</div>
          <div className="mt-0.5 line-clamp-2 text-muted">{toast.message}</div>
        </button>
      )}

      <AlertInbox
        open={inboxOpen}
        alerts={state.alerts}
        onClose={() => setInboxOpen(false)}
        onRead={async (id) => {
          await api.readAlert(id);
          void refresh();
        }}
      />
    </div>
  );
}
