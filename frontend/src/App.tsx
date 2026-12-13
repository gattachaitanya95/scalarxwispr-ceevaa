import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { SupplierDraftCard } from "./components/SupplierDraft";
import { AlertList, WatchList } from "./components/AlertInbox";
import { BusinessPanel } from "./components/BusinessPanel";
import { Composer } from "./components/Composer";
import { ConversationList } from "./components/ConversationList";
import { GuidedActions, type GuidedStep } from "./components/GuidedActions";
import { ExampleQuestions } from "./components/ExampleQuestions";
import { Digitise } from "./components/Digitise";
import { Header } from "./components/Header";
import { KeyIcon } from "./components/Icons";
import { MicButton } from "./components/MicButton";
import { Session } from "./components/Session";
import { Sidebar, type SidebarTab } from "./components/Sidebar";
import { Records, type RecordKind } from "./components/Records";
import { useWakeWord } from "./hooks/useWakeWord";
import { chime } from "./lib/wake";
import { type AppEvent, useEvents } from "./hooks/useEvents";
import { useSpeech } from "./hooks/useSpeech";
import { type LiveEvent, useLiveVoice, type LiveFirst } from "./hooks/useLiveVoice";
import { useSpeechInput } from "./hooks/useSpeechInput";
import {
  type Alert,
  ApiError,
  type ClockResult,
  type ConversationSummary,
  type DemoState,
  type Intent,
  type ScannedNote,
  api,
} from "./lib/api";
import { conversationReducer, initialConversation, needsNewConversation } from "./lib/conversation";
import { isLikelyEcho, micState, liveMicTap, micPermission, micTapAction, shouldReadAlertAloud } from "./lib/mic";

const WIDE = "(min-width: 1024px)";
const isWide = () => window.matchMedia(WIDE).matches;
const HANDS_FREE_IDLE_MS = 40_000;

/** The conversation the session belongs to. `explicit` = opened from history (resume, never auto-split). */
interface CurrentConversation {
  id: string;
  lastActivity: string;
  explicit: boolean;
  past: boolean;
}

export default function App() {
  const [state, setState] = useState<DemoState | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [conv, dispatch] = useReducer(conversationReducer, initialConversation);
  const [current, setCurrent] = useState<CurrentConversation | null>(null); // page load = fresh session
  const [history, setHistory] = useState<ConversationSummary[]>([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [completed, setCompleted] = useState<Set<string>>(new Set());
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [tab, setTab] = useState<SidebarTab>("overview");
  const [recordKind, setRecordKind] = useState<RecordKind>("orders");
  const [typing, setTyping] = useState(false);
  // Any voice failure (mic denied, live voice error) opens the typing box: the owner is never stuck.
  const [showSources, setShowSources] = useState(false);
  const [interim, setInterim] = useState("");
  const speech = useSpeech();
  const busyRef = useRef(false);
  busyRef.current = conv.busy;
  const currentRef = useRef(current);
  currentRef.current = current;

  const refresh = useCallback(async () => {
    try {
      setState(await api.state());
      setLoadError(null);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "Backend unavailable");
    }
  }, []);

  const refreshHistory = useCallback(async () => {
    try {
      setHistory(await api.conversations());
    } catch {
      /* history is non-critical */
    }
  }, []);

  useEffect(() => {
    void refresh();
    void refreshHistory();
  }, [refresh, refreshHistory]);

  // Backend still starting (e.g. right after `docker compose up`): keep retrying instead of a dead page.
  useEffect(() => {
    if (!loadError) return;
    const id = window.setInterval(() => {
      void refresh();
      void refreshHistory();
    }, 2000);
    return () => window.clearInterval(id);
  }, [loadError, refresh, refreshHistory]);

  const now = () => state?.clock.now ?? new Date().toISOString();

  const liveModeRef = useRef(false);
  const speakAlertLive = useRef<(alertId: number) => void>(() => undefined);
  const announce = useCallback(
    (alert: Alert) => {
      dispatch({ type: "alert", alert });
      if (alert.data?.told_in_reply) return; // the reply that made the change already said it
      if (liveModeRef.current) return speakAlertLive.current(alert.id); // key mode: Gemini speaks it
      if (!shouldReadAlertAloud({ liveVoiceConfigured: liveModeRef.current, tabVisible: document.visibilityState === "visible" })) return;
      speech.speak(alert.message, alert.data?.speech as string | undefined);
    },
    [speech],
  );

  const [scanOpen, setScanOpen] = useState(false);
  const [pushedNote, setPushedNote] = useState<ScannedNote | null>(null);
  const link = useEvents((event: AppEvent) => {
    if (event.type === "document.ready") setPushedNote(event.document);
    if (event.type === "alert.created") announce(event.alert);
    if (event.type === "state.changed" || event.type === "clock.changed" || event.type === "alert.created") void refresh();
    if (event.type === "conversations.changed") {
      void refreshHistory();
      // A caption turned into Roman letters after the voice session closed: reload the open transcript.
      if (event.captions && event.id === currentRef.current?.id && !live.active && state) {
        void api.conversationMessages(event.id)
          .then((messages) => dispatch({ type: "load", messages, alerts: state.alerts }))
          .catch(() => undefined); // captions are cosmetic
      }
    }
  });

  const startFresh = useCallback(() => {
    speech.stop();
    dispatch({ type: "clear" });
    setCurrent(null);
  }, [speech]);

  const run = useCallback(
    async (ownerText: string, body: { message?: string; intent?: Intent; args?: Record<string, unknown> }) => {
      // Continue the current conversation unless it went stale (30 min idle / new day).
      // A conversation opened from history is resumed explicitly, so it never auto-splits.
      const c = currentRef.current;
      const keep = c && (c.explicit || !needsNewConversation(c.lastActivity, Date.now()));
      if (c && !keep) dispatch({ type: "clear" });

      dispatch({ type: "owner", text: ownerText, at: now() });
      dispatch({ type: "busy", busy: true });
      speech.stop();
      try {
        const response = await api.chat({ ...body, conversation_id: keep ? c!.id : undefined, resume: !!(keep && c!.past) });
        for (const alert of response.waiting_alerts ?? []) dispatch({ type: "alert", alert });
        dispatch({ type: "reply", response, at: now() });
        const confirm = response.tool_calls.find((t) => t.name === "confirm_pending_action");
        const cancel = response.tool_calls.find((t) => t.name === "cancel_pending_action");
        if (confirm?.ok) dispatch({ type: "resolve", pendingId: String(confirm.args.pending_action_id), status: "confirmed" });
        if (cancel?.ok) dispatch({ type: "resolve", pendingId: String(cancel.args.pending_action_id), status: "cancelled" });

        // Waiting alerts are spoken first, then the reply.
        const waiting = response.waiting_alerts ?? [];
        speech.speak(
          [...waiting.map((a) => a.message), response.reply].join(" "),
          [...waiting.map((a) => (a.data?.speech as string | undefined) ?? a.message), response.speech].join(" "),
        );
        setCurrent({
          id: response.conversation_id,
          lastActivity: new Date().toISOString(),
          explicit: !!(keep && c!.explicit),
          past: false,
        });
        void refreshHistory();
      } catch (e) {
        dispatch({ type: "error", text: e instanceof ApiError ? e.message : "Couldn't reach Ceevaa. Is the backend running?", at: now() });
      } finally {
        dispatch({ type: "busy", busy: false });
        void refresh();
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [speech, refresh, refreshHistory, state?.clock.now],
  );

  // Keyless voice input: browser speech recognition, with echo filtering and barge-in.
  const mic = useSpeechInput({
    onInterim: (text) => {
      const ref = speech.echoText();
      const echo = !!ref && isLikelyEcho(text, ref);
      if (speech.speaking && text && !echo) speech.stop(); // owner barged in
      setInterim(echo ? "" : text);
    },
    onFinal: (text) => {
      setInterim("");
      // Ceevaa's own words coming back through the speakers, during her reply or just after it.
      const ref = speech.echoText();
      if (ref && isLikelyEcho(text, ref)) return;
      if (speech.speaking) speech.stop();
      if (busyRef.current) return;
      void run(text, { message: text });
    },
  });

  // Live AI voice (Gemini Live via the backend relay), used when a key is configured.
  const liveSession = useRef(0);
  const [toolRunning, setToolRunning] = useState(false);
  const lastLiveActivity = useRef(Date.now());
  const onLiveEvent = (e: LiveEvent) => {
    lastLiveActivity.current = Date.now();
    const turnKey = (turn: number) => `${liveSession.current}-${turn}`;
    if (e.type === "session.ready") {
      liveSession.current += 1;
      const c = currentRef.current;
      setCurrent({ id: e.conversation_id, lastActivity: new Date().toISOString(),
                   explicit: !!(c && c.id === e.conversation_id && c.explicit), past: false });
      void refreshHistory();
    } else if (e.type === "transcript") {
      dispatch({ type: "live_transcript", role: e.role, text: e.text, turnKey: turnKey(e.turn), at: now(),
                 evidence: e.evidence });
    } else if (e.type === "tool") {
      if (e.status === "started") {
        setToolRunning(true);
      } else {
        setToolRunning(false);
        dispatch({ type: "live_tool", turnKey: turnKey(e.turn), pendingId: e.pending_action_id, sources: e.source_refs, at: now() });
        if (e.resolved?.id) dispatch({ type: "resolve", pendingId: e.resolved.id, status: e.resolved.status });
      }
    } else if (e.type === "turn.complete") {
      setToolRunning(false);
      const c = currentRef.current;
      if (c) setCurrent({ ...c, lastActivity: new Date().toISOString() });
      void refresh();
    } else if (e.type === "error") {
      dispatch({ type: "error", text: e.message, at: now() });
    }
  };
  const live = useLiveVoice(onLiveEvent);

  const voice = state?.capabilities.voice;
  const liveMode = !!voice?.configured;
  liveModeRef.current = liveMode;
  const mState = liveMode
    ? micState({ supported: true, active: live.active, listening: live.status === "live",
                 connecting: live.status === "connecting", busy: toolRunning, speaking: live.speaking })
    : micState({ supported: mic.supported, active: mic.active, listening: mic.listening,
                 busy: conv.busy, speaking: speech.speaking });

  const startLive = (first?: LiveFirst) => {
    // Same conversation rules as typing: continue unless stale; history-opened ones are resumed.
    const c = currentRef.current;
    const keep = c && (c.explicit || !needsNewConversation(c.lastActivity, Date.now()));
    if (c && !keep) dispatch({ type: "clear" });
    void live.start(keep ? c!.id : null, !!(keep && c!.past), first);
  };

  // Key mode: an alert is spoken by Gemini. In an open session the server injects it; with no session
  // open, this visible tab opens one for it (unless the mic is blocked). The mic stays on afterwards so
  // the owner can answer ("haan, aa gayi").
  const spokenAlerts = useRef(new Set<number>());
  speakAlertLive.current = (alertId: number) => {
    if (spokenAlerts.current.has(alertId)) return; // the HTTP response and the event socket both report it
    spokenAlerts.current.add(alertId);
    const log = (...a: unknown[]) => console.debug("[ceevaa:alert]", alertId, ...a);
    if (live.active) return log("live session open: the server speaks it");
    if (document.visibilityState !== "visible") return log("tab hidden: shown only");
    void micPermission().then((permission) => {
      if (permission === "denied") return log("mic blocked: shown only");
      if (live.active) return log("a session opened meanwhile: the server speaks it");
      log(`opening a live session to speak it (mic permission: ${permission})`);
      startLive({ alertId });
    });
  };

  // A scanned note is ready: key mode reads it back by voice (an open session hears it from the server;
  // otherwise a session opens with it, as for alerts). Without a key, the card's buttons are the path.
  const readNoteAloud = (note: ScannedNote) => {
    if (!liveMode || live.active || document.visibilityState !== "visible") return;
    void micPermission().then((permission) => {
      if (permission !== "denied" && !live.active) startLive({ documentId: note.id });
    });
  };

  // Hands-free: "Hi Ceevaa" opens the session (whatever follows is the first question). Off by default; the
  // choice is kept in this browser. Tap to talk always works too.
  const [handsFree, setHandsFree] = useState(() => {
    try { return localStorage.getItem("ceevaa.handsFree") === "1"; } catch { return false; }
  });
  const toggleHandsFree = () => setHandsFree((on) => {
    try { localStorage.setItem("ceevaa.handsFree", on ? "0" : "1"); } catch { /* private window: not kept */ }
    return !on;
  });
  const wake = useWakeWord({
    enabled: liveMode && handsFree, paused: live.active,
    onWake: (rest) => {
      chime();
      speech.stop();
      if (live.active) { if (rest) live.sendText(rest); return; }
      startLive(rest ? { text: rest } : undefined);
    },
  });
  // A hands-free session closes itself after 40 s with nothing said or done, so "Hi Ceevaa" works again.
  useEffect(() => {
    if (live.speaking) lastLiveActivity.current = Date.now();
  }, [live.speaking]);
  useEffect(() => {
    if (!handsFree || live.status !== "live") return;
    lastLiveActivity.current = Date.now();
    const timer = window.setInterval(() => {
      if (!live.speaking && !toolRunning && Date.now() - lastLiveActivity.current > HANDS_FREE_IDLE_MS) void live.stop();
    }, 5000);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [handsFree, live.status, live.speaking, toolRunning]);

  const onMic = () => {
    speech.stop(); // a tap always silences Ceevaa
    setInterim("");
    if (liveMode) {
      const action = liveMicTap(live.status);
      if (action === "stop") void live.stop();
      else if (action === "start") startLive();
      return;
    }
    const action = micTapAction({ supported: mic.supported, active: mic.active });
    if (action === "type") setTyping(true);
    else if (action === "end") mic.stop();
    else mic.start();
  };

  /**
   * One engine per mode. With a Gemini key, typed text, chips and story prompts always go to Gemini:
   * into the open live session, or they open one. Keyless, they go to the template engine (/api/chat).
   */
  useEffect(() => {
    if (live.error || mic.error || live.micOff) setTyping(true);
  }, [live.error, mic.error, live.micOff]);

  const say = (text: string, keyless: () => void) => {
    if (!liveMode) return keyless();
    speech.stop();
    if (live.active && live.sendText(text)) return;
    startLive({ text });
  };

  const openSidebar = (next: SidebarTab) => {
    setTab(next);
    setSidebarOpen(true);
  };

  const onNewConversation = () => {
    if (live.active) void live.stop();
    startFresh();
    setCompleted(new Set());
    if (!isWide()) setHistoryOpen(false);
  };

  const onSelectConversation = async (id: string) => {
    if (!state) return;
    try {
      const messages = await api.conversationMessages(id);
      speech.stop();
      if (live.active) await live.stop();
      dispatch({ type: "load", messages, alerts: state.alerts });
      const summary = history.find((h) => h.id === id);
      setCurrent({ id, lastActivity: summary?.last_activity_at ?? new Date().toISOString(), explicit: true, past: true });
      if (!isWide()) setHistoryOpen(false);
    } catch (e) {
      dispatch({ type: "error", text: e instanceof Error ? e.message : "Couldn't load the conversation", at: now() });
    }
  };

  const onStep = async (step: GuidedStep) => {
    if (!isWide()) setSidebarOpen(false);
    say(step.message, () => void run(step.message, { intent: step.intent, args: step.args, message: step.message }));
    setCompleted((done) => new Set(done).add(step.key));
  };

  const clockAction = async (action: () => Promise<ClockResult>) => {
    try {
      const result = await action();
      result.check?.alerts.forEach(announce);
      if (!isWide()) setSidebarOpen(false);
    } catch (e) {
      dispatch({ type: "error", text: e instanceof Error ? e.message : "Clock change failed", at: now() });
    }
    void refresh();
  };

  const onReset = async () => {
    mic.stop();
    await live.stop();
    await api.reset();
    startFresh();
    setCompleted(new Set());
    void refresh();
    void refreshHistory();
  };

  const readAlert = async (id: number) => {
    await api.readAlert(id);
    void refresh();
  };

  if (!state || !voice) {
    return (
      <div className="grid h-full place-items-center p-6 text-center text-sm text-muted">
        {loadError ? `Ceevaa backend is starting (${loadError}). Retrying…` : "Loading Sweet Crumbs Bakery…"}
      </div>
    );
  }

  const hasSession = conv.turns.length > 0;
  // Keyless mode is labelled honestly; live AI voice needs no label.
  const modeLabel = voice.configured ? "" : "Browser speech · not AI";

  return (
    <div className="flex min-h-full">
      <ConversationList
        open={historyOpen}
        conversations={history}
        currentId={current?.id ?? null}
        onSelect={onSelectConversation}
        onNew={onNewConversation}
        onClose={() => setHistoryOpen(false)}
      />

      <div className="flex h-screen min-w-0 flex-1 flex-col">
        <Header
          clockNow={state.clock.now}
          simulated={state.clock.simulated}
          unread={state.unread_alerts}
          link={link}
          speechSupported={speech.supported}
          speechOn={speech.enabled}
          sidebarOpen={sidebarOpen}
          historyOpen={historyOpen}
          onToggleSpeech={speech.toggle}
          onToggleSidebar={() => (sidebarOpen ? setSidebarOpen(false) : openSidebar(state.unread_alerts ? "alerts" : tab))}
          onToggleHistory={() => setHistoryOpen((o) => !o)}
          onNewConversation={onNewConversation}
        />

        <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col overflow-hidden px-4">
          <div className={`shrink-0 transition-all ${hasSession ? "pt-1" : "flex flex-1 flex-col items-center justify-center gap-6 pb-16"}`}>
            <MicButton state={mState} interim={interim} modeLabel={modeLabel} compact={hasSession} onPress={onMic} />
            {liveMode && wake.supported && (
              <button onClick={toggleHandsFree} aria-pressed={handsFree}
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs ${
                  handsFree ? "border-accent bg-accent/10 text-accent" : "border-line text-muted hover:text-ink"}`}>
                <span className={`h-1.5 w-1.5 rounded-full ${handsFree && wake.listening ? "animate-pulse bg-accent" : "bg-muted"}`} />
                {handsFree ? (live.active ? "Hands-free on" : wake.listening ? "Say “Hi Ceevaa”" : "Hands-free starting…") : "Hands-free: off"}
              </button>
            )}
            {wake.error && <p className="text-xs text-crit" role="alert">{wake.error}</p>}
            {!hasSession && (
              <ExampleQuestions disabled={conv.busy}
                onAsk={(q) => say(q, () => void run(q, { message: q }))} />
            )}
          </div>

          {(live.error || mic.error) && (
            <p className="mt-2 text-center text-sm font-medium text-crit" role="alert">
              {live.error || mic.error} You can type instead below.
            </p>
          )}
          {live.active && live.micOff && (
            <p className="mt-2 text-center text-xs text-warn" role="status">
              Mic is off (blocked or missing): Ceevaa still answers aloud; type your messages below.
            </p>
          )}
          {!voice.configured && !hasSession && (
            <button onClick={() => openSidebar("demo")} className="mx-auto mb-4 inline-flex items-center gap-1.5 text-xs text-muted hover:text-ink">
              <KeyIcon className="h-3.5 w-3.5" /> No AI key: browser voice demo. Story prompts are in the sidebar.
            </button>
          )}

          {state.supplier_draft && <SupplierDraftCard draft={state.supplier_draft} />}


          {current?.past && (
            <div className="mt-3 flex items-center justify-between gap-2 rounded-xl bg-surface-2 px-3 py-2 text-xs text-muted">
              <span>Past conversation · speak to continue it here</span>
              <button className="font-semibold text-accent hover:underline" onClick={onNewConversation}>New conversation</button>
            </div>
          )}

          {hasSession && (
            <div className="mt-3 min-h-0 flex-1 overflow-y-auto border-t border-line pb-4 pt-3">
              <Session
                turns={conv.turns}
                busy={conv.busy}
                showSources={showSources}
                movements={state.movements}
                resolvedAlerts={new Set(state.alerts.filter((a) => a.read_at).map((a) => a.id))}
                onConfirm={(id) => say("Yes, confirm", () => run("Yes, confirm", { intent: "confirm", args: { pending_action_id: id }, message: "Yes, confirm" }))}
                onCancel={(id) => say("No, cancel it", () => run("No", { intent: "cancel", args: { pending_action_id: id }, message: "No" }))}
                onDeliveryArrived={async (alertId) => {
                  await api.readAlert(alertId);
                  say("Yes, the delivery arrived", () => void run("Yes, the delivery arrived", { intent: "record_receipt", message: "Yes, the delivery arrived" }));
                }}
                onDismissAlert={readAlert}
              />
            </div>
          )}

          <div className="shrink-0 pb-3">
            {typing ? (
              <div className="-mx-4">
                <Composer disabled={conv.busy} onSend={(text) => say(text, () => void run(text, { message: text }))} />
              </div>
            ) : (
              <div className="flex justify-center gap-4">
                <button onClick={() => setTyping(true)} className="py-2 text-xs text-muted hover:text-ink">⌨ Type instead</button>
                <button onClick={() => { setScanOpen(true); openSidebar("scan"); }} className="py-2 text-xs text-muted hover:text-ink">
                  📷 Scan an order note
                </button>
              </div>
            )}
          </div>
        </main>
      </div>

      <Sidebar open={sidebarOpen} tab={tab} unread={state.unread_alerts} onTab={setTab} onClose={() => setSidebarOpen(false)}>
        {tab === "overview" && <BusinessPanel state={state} onOpenRecords={(kind) => { setRecordKind(kind); setTab("records"); }} />}
        {tab === "records" && <Records version={state} initial={recordKind} />}
        {/* The scan opens beside the conversation (never over it) and closes itself once the note is settled.
            It stays mounted while hidden so a note still being read is announced when ready. */}
        {scanOpen && (
          <div className={tab === "scan" ? "space-y-3" : "hidden"}>
            <div className="flex items-center justify-between">
              <div className="text-sm font-bold">📷 Scan an order note</div>
              <button className="text-xs text-muted hover:text-ink" onClick={() => { setScanOpen(false); setTab("overview"); }}>Close</button>
            </div>
            <Digitise pushed={pushedNote} onImported={() => void refresh()} onReady={readNoteAloud}
              onDone={() => { setScanOpen(false); setTab((t) => (t === "scan" ? "overview" : t)); }} />
          </div>
        )}
        {tab === "alerts" && (
          <>
            <WatchList commitments={state.commitments} purchases={state.purchases} risks={state.risks} />
            <AlertList alerts={state.alerts} onRead={readAlert}
              watching={state.commitments.some((c) => c.status === "active")} />
          </>
        )}
        {tab === "demo" && (
          <div className="space-y-4">
            <GuidedActions
              disabled={conv.busy}
              completed={completed}
              onStep={onStep}
              onJumpPastDeadline={() => clockAction(api.jumpPastDeadline)}
              onAdvanceHour={() => clockAction(() => api.advanceClock(60))}
              onReset={onReset}
            />
            <div className="space-y-2 rounded-xl border border-line p-3 text-xs text-muted">
              <div className="label">Voice</div>
              {liveMode ? (
                <>
                  <div>Live AI voice: speak in any language, Ceevaa replies in the same one. Streaming, with barge-in.</div>
                  <div>Business facts and changes still go through the same validated tools (confirm before write).</div>
                </>
              ) : (
                <>
                  <div>Input: {mic.supported ? "browser speech recognition (en-IN), not AI" : "not supported here (use Chrome or Edge)"}</div>
                  <div>Output: {speech.voiceName ? `browser voice (${speech.voiceName})` : "no browser voice"}</div>
                  {!speech.hindi && speech.supported && <div className="text-warn">For a more natural voice, open this page in Microsoft Edge.</div>}
                </>
              )}
              <label className="flex items-center gap-2 pt-1 text-ink">
                <input type="checkbox" checked={showSources} onChange={(e) => setShowSources(e.target.checked)} />
                Show data sources under replies
              </label>
            </div>
          </div>
        )}
      </Sidebar>
    </div>
  );
}
