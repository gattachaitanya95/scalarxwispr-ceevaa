# Ceevaa — Implementation Plan (hackathon prototype)

Source: *Ceevaa Real-Time Voice Execution Blueprint v4* + hackathon submission rules.

## 0. How this plan differs from the blueprint

The blueprint is good on product and architecture, but its milestone list is too big per step for a
build-test-proceed approach (e.g. "Google Sheets + native real-time voice" in one milestone, three
voice adapters in another). Changes:

| Blueprint | This plan | Why |
|---|---|---|
| Monitoring is milestone 6 | Moved into the backend milestone (M3) | The keyless guided demo ("Track supplier", "Run check") needs it, and judges will most likely run keyless |
| Google Sheets in milestone 2/4 | **Stretch** (S1), behind the same `BusinessRepository` interface | Not needed for judging; adds credentials and non-transactional-write work |
| Gemini Live + OpenAI + Sarvam | **Gemini Live only** is core; OpenAI and Sarvam adapters are stretch (S3/S4) | Each adapter is a different transport, not a key swap. One voice stack done well beats three half-done |
| Voice in one milestone | Split into M5 audio plumbing → M6 tools/confirmation → M7 barge-in/alerts/reconnect | Each part fails in a different way and needs its own test |

**Key insight:** judges run `docker compose up --build` with **no keys**. What they see is the keyless
mode (M1–M4). The live voice experience is shown in the **video**. So M4 must be polished, and the
repository is a valid submission as soon as M4 passes. Push to GitHub at that point as insurance.

## 1. Fixed technical decisions (defaults — change only if you object)

- **Frontend:** React + TypeScript + Vite, Tailwind CSS, built into static files served by **Nginx on container port 3000** (`3000:3000`). Nginx proxies `/api/*` and WebSocket upgrades to `backend:8000`.
- **Backend:** Python 3.12, FastAPI, Pydantic v2, `sqlite3` (no ORM), `pytest`. Gemini SDK (`google-genai`) imported lazily, only when a key exists.
- **Data:** checked-in CSVs in `seeds/` → SQLite on first boot (Docker volume). Reset re-seeds.
- **Demo clock:** stored in SQLite, starts **Tue 1 Dec 2026 08:00 IST**. All "now" logic uses it, never the wall clock. Advancing it is a clearly labelled dev control.
- **Alert delivery:** one app-level WebSocket `/api/events` (alerts, state changes), separate from the voice socket.
- **Voice config:** model ID, voice name, and sample rates come from env vars (`GEMINI_LIVE_MODEL`, …) with defaults verified against current Gemini docs when M5 starts. Nothing provider-specific leaks outside `app/voice/gemini_live.py`.
- **Confirmation protocol:** two tools. `propose_inventory_consumption` returns a `pending_action_id` and a read-back sentence; `confirm_pending_action(id)` commits only if that pending action exists, has not expired, and has not been used. The idempotency key is the pending action ID, so retries do nothing.
- **Startup with no `.env`:** compose uses `${VAR:-}` defaults, there is no `env_file:`, and no API client is created at import time.

## 2. Milestones

Each milestone ends with a **gate**: automated tests plus a short manual check. Do not start the next
milestone until the gate passes. Commit at every gate.

### M1 — Repo + Docker skeleton
**Build**
- `git init`, `.gitignore` (excludes `.env`, `*.db`, credentials), `.env.example`, root `docker-compose.yml`.
- Backend: FastAPI app with `GET /api/health` → `{status, mode:"local", voice:{configured:false}}`, and a `WS /api/events` that sends a hello message.
- Frontend: Vite React TS shell showing "Ceevaa · Sweet Crumbs Bakery · No-key demo", calling `/api/health`.
- `frontend/Dockerfile` (multi-stage node build → nginx), `nginx.conf` (SPA fallback, `/api` proxy, Upgrade headers, listens on 3000).

**Gate**
- `docker compose down -v && docker compose up --build` with **no `.env`** → `http://localhost:3000` shows the Ceevaa shell (not the Nginx default page).
- `curl localhost:3000/api/health` returns JSON through Nginx.
- The browser receives the WS hello through Nginx (proves the Upgrade proxy works; this is needed later for voice).

### M2 — Data layer + business rules (no UI, no AI)
**Build**
- `seeds/*.csv`: products, ingredients (butter 2400 g; flour, eggs, sugar seeded high so butter is the binding input), recipes (cupcake butter 20 g), orders (3 today, 24 cupcakes Wednesday), purchases (Lakshmi Dairy 1000 g, expected Tue 18:00, received 0), sales_history (8 past Wednesdays: 84, 88, 92, 95, 87, 89, 91, 94).
- `business_data/base.py` (`BusinessRepository` protocol), `local_sqlite.py`, `storage/seed.py` (load on first boot, reset).
- `domain/`: capacity = min over recipe ingredients; weekday mean forecast; impact assessment (baseline, capacity now, capacity if pending arrives, gap); consumption with idempotency key → `InventoryMovements` row.

**Gate (pytest, run inside the backend container)** — directly from blueprint §10:
- 2400 g → capacity 120 → no shortage flagged against 90.
- Consume 1200 g → stock 1200, capacity 60, gap 30.
- The same idempotency key replayed → no second deduction.
- Pending 1000 g not counted; full receipt → capacity 110; partial 400 g → capacity 80, gap 10.
- The 24 booked units are not added on top of 90.
- Reset restores the seed state exactly.

### M3 — Tool registry, assistant state, monitoring, REST API
**Build**
- `agent/tool_registry.py`: the 10 blueprint tools plus `propose_inventory_consumption` and `confirm_pending_action`, all with typed Pydantic args/results, each result carrying `source_refs`. Read-only tools vs. write tools that need confirmation.
- SQLite state tables: conversations/messages, pending_actions, commitments, alerts (with a unique `alert_key`), preferences, demo_clock.
- `monitoring/checks.py`: `check_due_commitments(as_of)` re-queries receipts and recomputes risk; one alert per `alert_key`; wording says "unconfirmed". A background asyncio loop runs checks whenever the demo clock moves. `publisher.py` pushes to `/api/events`.
- Endpoints: `GET /api/demo/state`, `POST /api/chat` (keyless: guided intents → tools → templated reply), `POST /api/inventory/consume`, `POST /api/monitoring/create`, `POST /api/demo/clock` (advance), `POST /api/demo/checks`, `POST /api/demo/reset`, `GET /api/alerts`.

**Gate (pytest + FastAPI TestClient)**
- Propose → confirm commits once; a second confirm, an expired action, or an unknown ID changes nothing.
- Commitment created → clock advanced to 18:10 with no receipt → exactly one alert, saying "unconfirmed"; running the check again creates no new alert.
- Receipt recorded before the deadline → no alert.
- The four guided intents return the expected numbers (90/60/30, 110).

### M4 — Keyless React UI (submission-ready checkpoint)
**Build**
- Mobile-first main screen: brand/business header, mode and voice-status badges, large **Start Conversation** (disabled with a "Configure live AI voice" explanation when there is no key), transcript, text input, alert inbox, demo-clock badge.
- "Explore demo" panel: Morning briefing · Record butter use (with a confirm dialog) · Explain Wednesday risk · Track supplier delivery · Advance clock / Run monitoring check · Reset.
- "Show sources" disclosure on each reply (the records and arithmetic behind it).
- Live alert arrives over `/api/events`; it persists and shows again on reload.
- README first draft: `docker compose up --build` → `http://localhost:3000`, plus the expected outputs for each guided step.

**Gate**
- Fresh clone and fresh volume, no `.env`: the full 4-scene story can be clicked through, numbers match the blueprint, Reset works, and it works at 375 px width.
- Small Vitest suite for UI state reducers. Run `cloc` to confirm ≥300 original lines (comfortably exceeded by now).
- **Create the public GitHub repo and push.** This is now a valid submission.

### M5 — Gemini Live: audio plumbing only (no tools)
**Starts with a ~1-hour spike** (can be done in parallel with M2–M4): a standalone script confirming the current Live model ID, Hindi-English code-mixed recognition (and Telugu as a secondary check) and speech quality, function calling on that model, and audio formats. If Hinglish quality is poor, fall back to English replies with Hindi understanding.

**Build**
- Browser: `getUserMedia` (echoCancellation, noiseSuppression) → AudioWorklet → 16 kHz PCM16 frames → `WS /api/voice/ws`. A playback worklet with a jitter queue for the provider's output PCM.
- Backend: `voice/base.py` (`VoiceSession` contract and canonical events), `voice/gemini_live.py` relay; canonical events `session.ready`, `transcript.partial/final`, `assistant.audio`, `assistant.text`, `session.ended`, `error`.
- UI state machine: idle → connecting → listening → thinking → speaking → ended/error; waveform, mute, end.

**Gate**
- One tap, then **3+ consecutive spoken exchanges** with no further button presses.
- Audio starts playing before the reply is fully generated (log the time to first chunk).
- Transcripts shown for both sides; End releases the mic (browser mic indicator turns off).
- No key → the voice endpoint refuses cleanly, and the UI was already disabled.

### M6 — Voice + business tools + confirmation
**Build**
- Register the tool registry as Gemini function declarations; route tool calls to server-side execution; send results back with the same call ID; emit `tool.started/completed` to the UI (shown as "checking inventory…" chips plus sources).
- System prompt: bakery persona, language mirroring, "never compute numbers yourself", "always read back and wait for an explicit yes before confirm_pending_action".
- Persist the final transcripts and confirmed tool outcomes (not raw audio).

**Gate**
- Scenes 1 and 2 work by voice: the briefing numbers are correct, the 1.2 kg update is read back, nothing changes until "yes", then the 60/30 risk is spoken.
- Saying "yes" twice, or a replayed tool event, deducts only once (check the DB).
- Saying "no" leaves stock unchanged.

### M7 — Barge-in, live alerts, reconnect
**Build**
- On the provider's interruption signal (and on local VAD while speaking): stop playback immediately, flush the queue, drop stale chunks by turn ID, emit `response.interrupted`.
- While a voice session is open, an alert from `/api/events` is injected into the live session as a system turn so Ceevaa speaks it; it is also added to the transcript and inbox.
- Disconnect handling: stop the mic, show Reconnect, rejoin with confirmed state intact, and never replay a pending write.

**Gate**
- Scene 3: interrupting mid-reply stops audio in under ~300 ms, and the follow-up question is answered in context.
- Scene 4: "monitor Lakshmi Dairy, remind me if not by six" → commitment saved → advance clock → alert spoken within the open session.
- Killing the backend container mid-session shows Reconnect; after rejoin, stock is unchanged.

### M8 — Polish, tests, recording
- Final README (quick start, architecture diagram, modes, env switches, expected outputs, known limits), error states, loading states, visual polish.
- Full regression: pytest + Vitest + the manual checklist from blueprint §10/§11 on a fresh clone.
- Rehearse and record the 2:50 video (headphones recommended to avoid echo-triggered barge-in).

### Stretch (only after M8, in this order)
- **S1** `GoogleSheetsRepository` (service account, mounted credentials, same tests run against it, mode shown in UI).
- **S2** Keyed `POST /api/chat`: text chat using the same tools through Gemini text.
- **S3** OpenAI Realtime adapter (WebRTC + ephemeral token).
- **S4** Sarvam chained STT → LLM → TTS adapter.

## 3. Decisions (resolved 28 Nov 2026)

| # | Topic | Decision |
|---|---|---|
| 1 | Deadline | Submit by **30 Nov 2026**. About 48 h total, with ~12 h kept for video and pitch. See schedule below. |
| 2 | Voice provider | **Gemini Live, single integration.** One WebSocket covers speech in, reasoning with function calls, speech out, built-in voice-activity detection and interruptions. Sarvam has excellent Indic STT/TTS, but it is only the ears and mouth: it needs a separate LLM, plus our own turn-taking, barge-in and text-to-speech chunking. That is 3 integrations and the riskiest engineering, which doesn't fit 48 h. Sarvam stays a post-hackathon adapter (S4). |
| 3 | Language | Demo in **Hindi-English (Hinglish)**. It is the strongest-supported Indic code-mix on Gemini Live. Telugu stays a language preference we test but don't promise. No key yet → **get a free Gemini API key from Google AI Studio before M5** (it takes minutes). |
| 4 | Keyless audio | Both: text replies **and** read-aloud through the browser's built-in `speechSynthesis` (hi-IN voice if available), labelled "Browser voice · not AI". Mute toggle. |
| 5 | Auth | Backend-only secrets. The browser gets a short-lived signed session token from `POST /api/voice/session`, and `WS /api/voice/ws` rejects missing or expired tokens and foreign Origins. Write tools need a confirmed pending action. No login screen. |
| 6 | Google Sheets | You have a service account. Stays **S1 stretch**, done only after M7. The video can show it only if time allows. |
| 7 | Repo | `github.com/gattachaitanya95/scalarxwispr-ceevaa` (public, currently empty). Commit at every gate, push from M1 onward. `gh` is not logged in locally, so pushes use your git credentials. |
| 8 | Brand | A design task in M4: wordmark plus a simple SVG mark (a speech-wave forming a "C"), warm palette (saffron/terracotta accent on cream; dark mode supported), **Plus Jakarta Sans** for Latin and **Noto Sans Devanagari** for Hindi. The same assets get reused in the pitch deck. |

## 4. 48-hour schedule

| Window | Work |
|---|---|
| 28 Nov (today, evening) | M1, M2 |
| 29 Nov morning | M3, plus the Gemini key and the M5 spike in parallel |
| 29 Nov afternoon | M4 (brand + keyless UI) → **push a valid submission** |
| 29 Nov night | M5, M6 |
| 30 Nov morning | M7, M8 polish and regression |
| 30 Nov afternoon | Record video, pitch deck, submit. S1 only if everything else is done |

**Cut order if time runs short:** S1 → reconnect polish (M7) → source-details disclosure → Vitest. Never cut: the keyless story, confirmation and idempotency, barge-in.

## 5. Revision after M4 review (28 Nov 2026)

| Topic | Decision |
|---|---|
| Layout | Voice-first: one big mic + session captions on the main screen; business details, alerts and demo controls moved to a sidebar (docked on desktop, sheet on phones), closed by default |
| Keyless voice input | Browser speech recognition (Chrome/Edge, en-IN), labelled "not AI"; matcher also accepts Hindi script |
| Hindi speech | Replies carry a Devanagari `speech` rendering (closed vocabulary, `agent/speech.py`); browser picks the best Hindi voice (Edge neural first). Natural Hindi still comes from Gemini Live in M5 |
| Date | Demo runs on the real current date (IST); seed CSVs are relative; developer clock = real time + offset; a new day resets the demo |
| Late demos | Today's pending delivery is due 6 PM, or now + 2 h (rounded to 15 min) when the demo starts after 4 PM |
