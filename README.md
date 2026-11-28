# Ceevaa: a real-time voice business assistant

> Talk to your business in Hindi-English. Ceevaa reads your real records, confirms before it changes anything,
> works out the knock-on effects nobody asked about, and keeps an eye on supplier promises.

Demo business: **Sweet Crumbs Bakery, Hyderabad** (fictional). Demo clock starts **Tuesday 1 Dec 2026, 8:00 AM**.

## Quick start

```bash
docker compose up --build
```

Open **http://localhost:3000**. No `.env` file and no API keys are needed. The app starts in **keyless demo mode**
on a local SQLite snapshot of the bakery data, which is loaded automatically on first boot.

- Interactive API docs: http://localhost:3000/api/docs
- Start over at any time with **Reset demo** in the app (or `docker compose down -v` for a fresh volume)

## Try the story (keyless, about 2 minutes)

Use **Explore the demo** (the guided steps), or type in the message box in Hindi-English.
Every number below is computed live from the data; none of it is scripted.

| Step | Do this | Expected result |
|---|---|---|
| 1 | **Morning briefing** | 3 orders today, 24 cupcakes booked tomorrow, butter 2.4 kg, Lakshmi Dairy's 1 kg due 6 PM, *no shortage* (capacity 120 > typical 90) |
| 2 | **Record 1.2 kg butter use** (or type `1.2 kg butter use hua bulk cake mein`) | Ceevaa reads it back and **nothing changes until you confirm** |
| 3 | Click **Haan, record karo** (or type `haan`) | Butter 1.2 kg → can make **60**; ~**30 short** of a typical Wednesday; **110** if the pending delivery arrives. Confirming twice never deducts twice |
| 4 | **Explain Wednesday risk** | The 24 booked are covered; the 90 is total Wednesday sales (incl. pre-orders), *not* 90 extra orders |
| 5 | **Track Lakshmi Dairy delivery** | A watch is saved, tied to purchase order PO-501, with a 6:00 PM deadline |
| 6 | **Jump to 6:10 PM & check** (developer clock) | One live alert: delivery *"abhi tak confirm nahi hui"* (unconfirmed, never "failed"), with the 30-short risk |
| 7 | **Haan, aa gayi**, then confirm | Receipt recorded → butter 2.2 kg → capacity 110 → back on track |

Try variations: `200 g butter use hua cake ke liye` (no risk) or `2 kg butter use hua` (bookings at risk → **critical** alert).

## What is real vs. what needs keys

| | Keyless (default) | With `GEMINI_API_KEY` |
|---|---|---|
| Business data, calculations, stock updates, confirmations, monitoring, alerts | ✅ real | ✅ same tools |
| Replies | Hindi-English templates built from tool results | Gemini Live: natural speech in the owner's language |
| Voice | Browser read-aloud, labelled *"Browser voice · not AI"* | One-tap continuous conversation with interruption (barge-in) |
| Free-form understanding | Guided actions + a few unambiguous Hinglish phrases; anything else gets an honest "needs AI" reply | Full |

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
docker compose exec backend pytest -v      # 53 backend tests: business rules, tools, monitoring, API story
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

Butter 2,400 g · cupcake recipe 20 g butter · 24 cupcakes booked for Wednesday · last 8 Wednesdays
84, 88, 92, 95, 87, 89, 91, 94 (mean 90) · Lakshmi Dairy PO-501: 1,000 g butter due Tue 6:00 PM, not received.
