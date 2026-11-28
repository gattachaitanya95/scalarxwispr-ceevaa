# Ceevaa: a real-time voice business assistant

> Talk to your business in Hindi-English. Ceevaa reads your real records, confirms before it changes anything,
> works out the knock-on effects nobody asked about, and keeps an eye on supplier promises.

Demo business: **Sweet Crumbs Bakery, Hyderabad** (fictional). The demo runs on **today's real date (India time)**:
today's orders, tomorrow's bookings and the last 8 same-weekday sales are generated relative to today, and a new day
starts a fresh demo.

## Quick start

```bash
docker compose up --build
```

Open **http://localhost:3000** in **Chrome or Edge**. No `.env` file and no API keys are needed.

- Interactive API docs: http://localhost:3000/api/docs
- Start over any time with **Reset demo** (sidebar → Demo), or `docker compose down -v` for a fresh volume

## The screen

Voice-first: one big mic, and the session captions below it. Everything else (tomorrow's outlook, stock,
deliveries, alerts, demo controls) is in the **sidebar** (top-right button, with the unread-alert badge).

## Conversations

Business data (stock, watches, alerts) is shared; transcripts are separate conversations, listed in the
left **history** panel (grouped Aaj / Kal / Purani, titled by your first sentence).

- A new conversation starts on page load or refresh, after 30 minutes of silence, on a new day, or with
  **New conversation**. It is created on your first words, so empty ones never appear.
- Opening a past conversation shows it read-only; speaking continues it, but any unconfirmed change from it
  has expired (a “haan” can never confirm something proposed in another conversation).
- Alerts that fire while nobody is talking wait in the inbox and open the next conversation.

## Try the story (keyless, about 2 minutes)

Tap the mic and speak, use **Type instead**, or tap the **Story prompts** in sidebar → Demo.
Every number is computed live from the data; nothing is scripted.

| Step | Say (or type) | Expected result |
|---|---|---|
| 1 | “Good morning, aaj ka business update” | 3 orders today, 24 cupcakes booked tomorrow, butter 2.4 kg, Lakshmi Dairy's 1 kg due today, *no shortage* (capacity 120 > typical 90) |
| 2 | “1.2 kg butter use hua bulk cake mein” | Ceevaa reads it back; **nothing changes until you confirm** |
| 3 | “Haan” | Butter 1.2 kg → can make **60**; ~**30 short** of a typical day; **110** if the pending delivery arrives. Saying haan twice never deducts twice |
| 4 | “Kal sirf 24 booked hain, worry kyun?” | The 24 booked are covered; the 90 is total sales for that weekday (incl. pre-orders), *not* 90 extra orders |
| 5 | “Lakshmi Dairy monitor karo, time par nahi aayi toh yaad dilana” | A watch is saved, tied to PO-501 and its promised time |
| 6 | Sidebar → Demo → **Jump past delivery deadline** | One live alert, spoken: delivery *“abhi tak confirm nahi hui”* (unconfirmed, never “failed”) |
| 7 | “Haan, aa gayi”, then “haan” | Receipt recorded → butter 2.2 kg → capacity 110 → back on track |

The delivery is due at 6 PM, or 2 hours from now if you start after 4 PM, so the story works at any hour.
Variations: “200 g butter use hua cake ke liye” (no risk) or “2 kg butter use hua” (bookings at risk → **critical** alert).

## Voice without keys (honest by design)

| | How | Notes |
|---|---|---|
| Listening | The browser's own speech recognition (Chrome/Edge, `en-IN`), labelled *“Browser speech · not AI”* | Understands the story phrases (Roman or Hindi script); anything else gets an honest “needs a Gemini key” reply |
| Speaking | The browser's speech synthesis, reading a **Devanagari** version of each reply with a Hindi voice | Captions stay in Roman Hinglish. **Edge** has natural Hindi voices (Microsoft Swara/Madhur); Chrome uses Google हिन्दी. The voice in use is shown in sidebar → Demo |
| Interrupting | Start talking (or tap the mic) while Ceevaa speaks: the reply stops and your new words are taken | Headphones work best: browsers do not echo-cancel their own speech, so Ceevaa filters out its own words |

## What is real vs. what needs keys

| | Keyless (default) | With `GEMINI_API_KEY` |
|---|---|---|
| Business data, calculations, stock updates, confirmations, monitoring, alerts | ✅ real | ✅ same tools |
| Understanding | Story phrases + guided prompts | Free-form Hindi / English / mixed |
| Voice | Browser speech in and out (labelled, not AI) | Gemini Live native audio: natural Hindi, streaming, barge-in |

To enable live voice: `cp .env.example .env`, set `GEMINI_API_KEY`, then `docker compose up --build`.

## Architecture

```
Browser (React + TS + Vite + Tailwind)  ──►  Nginx :3000  ──►  FastAPI :8000
  transcript · guided demo · business panel     /api/* + WebSocket      │
  alert inbox · browser read-aloud              upgrade proxy           ├── agent/tools.py      typed tools (validate → compute → explain)
                                                                        ├── agent/keyless.py    deterministic guided assistant
  ◄── /api/events WebSocket (alerts, state) ────────────────────────────├── agent/hinglish.py   owner-facing Hindi-English replies
                                                                        ├── domain/             capacity · forecast · impact · briefing
                                                                        ├── monitoring/         commitments · due checks · event hub
                                                                        ├── storage/            SQLite · CSV seed · pending actions · demo clock
                                                                        └── business_data/      BusinessRepository (local SQLite | Google Sheets*)
```

Design rules the code enforces:

- **The AI never does arithmetic.** Tools validate inputs and domain code computes every number.
- **Confirm before write.** State changes are *proposed* (with a read-back), then committed only after an explicit yes.
  The pending-action ID is the idempotency key, so retries, double "haan"s and reconnects never apply a change twice.
- **Honest monitoring.** Pending purchases never count as stock; a missing receipt is reported as *unconfirmed*;
  each missed deadline alerts exactly once; alerts persist for the next visit.
- **No double counting.** Historical weekday totals already include pre-orders, so expected demand =
  max(booked, typical), never the sum.
- **Keyless startup.** No `env_file`, empty-string defaults, and no API client created at import time.

\* Google Sheets repository is a planned adapter behind the same interface.

## Tests

```bash
docker compose exec backend pytest -v      # 95 backend tests: rules, tools, monitoring, API story, real date, Hindi speech, conversations
cd frontend && npm ci && npm test          # UI state + formatting (also run inside the Docker build)
```

## Configuration (`.env.example`)

| Variable | Default | Purpose |
|---|---|---|
| `BUSINESS_DATA_PROVIDER` | `local` | `local` (keyless SQLite snapshot) or `google_sheets` (planned) |
| `GEMINI_API_KEY` | empty | Enables live voice |
| `GEMINI_LIVE_MODEL`, `GEMINI_VOICE` | empty | Optional model/voice overrides |
| `GOOGLE_SHEET_ID`, `GOOGLE_CREDENTIALS_FILE` | empty | Google Sheets mode (credentials mounted, never committed) |
| `SESSION_SECRET` | auto | Signs short-lived voice session tokens |

## Project layout

```
docker-compose.yml       one-command launch (frontend :3000 → backend :8000)
backend/seeds/*.csv      bakery snapshot (same logical tabs as the Google Sheet)
backend/app/             FastAPI app (see architecture above)
backend/tests/           pytest suite
frontend/src/            React app: components/, hooks/ (events socket, speech), lib/ (API client, state)
PLAN.md                  milestones and decisions
```

## Seed facts (from the product blueprint)

Butter 2,400 g · cupcake recipe 20 g butter · 24 cupcakes booked for tomorrow · last 8 same weekdays
84, 88, 92, 95, 87, 89, 91, 94 (mean 90) · Lakshmi Dairy PO-501: 1,000 g butter due today 6:00 PM, not received.
