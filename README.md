# Ceevaa: a real-time voice business assistant

> Talk to your business in your own language. Ceevaa reads your real records, confirms before it changes anything,
> works out the knock-on effects nobody asked about, and keeps an eye on supplier promises.

Demo business: **Sweet Crumbs Bakery, Hyderabad** (fictional). The demo runs on a clearly labelled **simulated
clock: Tuesday 8 December 2026, from 08:00 IST** (so tomorrow is a Wednesday and the 8-Wednesday comparison is
exact). Reset returns to 08:00 on that day. Set `DEMO_CLOCK_MODE=real` to run on today's real date instead.

## Quick start

```bash
docker compose up --build
```

Open **http://localhost:3000** in **Chrome or Edge**. No `.env` file and no API keys are needed.

For **live AI voice** (Gemini Live), add a key and rebuild:

```bash
cp .env.example .env        # then set GEMINI_API_KEY=...
docker compose up --build
```

The *“Browser speech · not AI”* label under the mic then disappears, and you can speak in any language.

- Interactive API docs: http://localhost:3000/api/docs
- Start over any time with **Reset demo** (sidebar → Demo), or `docker compose down -v` for a fresh volume

## The screen

Voice-first: one big mic, and the session captions below it. Everything else (tomorrow's outlook, stock,
deliveries, alerts, demo controls) is in the **sidebar** (top-right button, with the unread-alert badge).

## Conversations

Business data (stock, watches, alerts) is shared; transcripts are separate conversations, listed in the
left **history** panel (grouped Today / Yesterday / Earlier, titled by your first sentence).

- A new conversation starts on page load or refresh, after 30 minutes of silence, on a new day, or with
  **New conversation**. It is created on your first words, so empty ones never appear.
- Opening a past conversation shows it read-only; speaking continues it, but any unconfirmed change from it
  has expired (a “haan” can never confirm something proposed in another conversation).
- Alerts that fire while nobody is talking wait in the inbox and open the next conversation.

## Try the story (about 2 minutes, with or without a key)

Tap the mic and speak, use **Type instead**, or tap the **Story prompts** in sidebar → Demo.
Every number is computed live from the data; nothing is scripted. Keyless mode understands these phrases;
with a Gemini key you can say them any way you like.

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
If you name a time that has already passed (“chhe baje tak” at 10 PM), Ceevaa says so and offers the supplier's
promised time instead of raising the alert straight away.
Variations: “200 g butter use hua cake ke liye” (no risk) or “2 kg butter use hua” (bookings at risk → **critical** alert).

## Voice without keys (honest by design, Hindi-English)

| | How | Notes |
|---|---|---|
| Listening | The browser's own speech recognition (Chrome/Edge, `en-IN`), labelled *“Browser speech · not AI”* | Understands the story phrases (Roman or Hindi script); anything else gets an honest “needs a Gemini key” reply |
| Speaking | The browser's speech synthesis, reading a **Devanagari** version of each reply with a Hindi voice | Captions stay in Roman Hinglish. **Edge** has natural Hindi voices (Microsoft Swara/Madhur); Chrome uses Google हिन्दी. The voice in use is shown in sidebar → Demo |
| Interrupting | Start talking (or tap the mic) while Ceevaa speaks: the reply stops and your new words are taken | Headphones work best: browsers do not echo-cancel their own speech, so Ceevaa filters out its own words |

## Live voice (with `GEMINI_API_KEY`)

One tap on the mic opens a streaming session with **Gemini Live** (native audio):

- **Any language.** Speak Telugu, Tamil, Hindi, English, Kannada, Marathi or a mix; Ceevaa replies in the
  language you last spoke (mixed with English the way people talk, numbers in English) and switches when you do.

- **The key never reaches the browser.** The browser gets a single-use token (60 s, signed with `SESSION_SECRET`),
  opens `WS /api/voice/ws`, and the backend relays 16 kHz mic audio to Gemini and 24 kHz speech back.
- **Same tools, same rules.** Gemini calls the typed business tools on the server; it never computes numbers itself.
  Stock changes are read back and wait for a clear “haan” before `confirm_pending_action` runs.
- **Interrupt any time.** Talk over Ceevaa and her audio stops at once.
- **Alerts are spoken.** A missed supplier deadline is sent into the open session, and Ceevaa tells you without being asked.
- **Captions in Roman letters** for every Indian script (Telugu, Tamil, Hindi, ...), both sides, saved to the
  conversation (audio is not stored). Other scripts are shown as they are.
- **Echo protection.** Browser echo cancellation, an echo gate that only passes your voice when it is clearly
  louder than Ceevaa's leaking back into the mic, and a rule to ask you to repeat (in your language) when
  it hears a fragment or something that doesn't fit the conversation, usually in an unexpected language. **Headphones** are still the most reliable setup for a demo.

Known limits: if the connection drops, the session ends and you tap the mic again (no automatic reconnect);
any unconfirmed change from the dropped session expires, so nothing is applied twice.

## What is real vs. what needs keys

| | Keyless (default) | With `GEMINI_API_KEY` |
|---|---|---|
| Business data, calculations, stock updates, confirmations, monitoring, alerts | ✅ real | ✅ same tools |
| Understanding | Story phrases + guided prompts (English / Hindi-English) | Free-form, any language |
| Voice | Browser speech in and out (labelled, not AI) | Gemini Live native audio: any language, streaming, barge-in, spoken alerts |

## Architecture

```
Browser (React + TS + Vite + Tailwind)  ──►  Nginx :3000  ──►  FastAPI :8000                              ┌──► Gemini Live
  mic worklet (16 kHz PCM) · echo gate          /api/* + WebSocket      │                                   │   (audio + tool calls)
  PCM player · captions · sidebar               upgrade proxy           ├── voice/              live relay ─┘ · tokens · prompt · romanize
                                                                        ├── agent/tools.py      typed tools (validate → compute → explain)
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
docker compose exec backend pytest -v      # 128 backend tests: rules, tools, monitoring, API story, real date, Hindi speech, conversations, live relay, multilingual captions
cd frontend && npm ci && npm test          # 34 UI tests: state, formatting, mic logic, audio + echo gate (also run inside the Docker build)
```

## Configuration (`.env.example`)

| Variable | Default | Purpose |
|---|---|---|
| `BUSINESS_DATA_PROVIDER` | `local` | `local` (keyless SQLite snapshot) or `google_sheets` (planned) |
| `GEMINI_API_KEY` | empty | Enables live voice |
| `GEMINI_LIVE_MODEL` | `gemini-3.8-live` | Live voice model |
| `GEMINI_VOICE` | `Kore` | Live voice |
| `GEMINI_TEXT_MODEL` | `gemini-3.5-flash-lite` | Converts Indian-script captions to Roman letters |
| `GOOGLE_SHEET_ID`, `GOOGLE_CREDENTIALS_FILE` | empty | Google Sheets mode (credentials mounted, never committed) |
| `SESSION_SECRET` | auto | Signs short-lived voice session tokens |

## Project layout

```
docker-compose.yml       one-command launch (frontend :3000 → backend :8000)
backend/seeds/*.csv      bakery snapshot (same logical tabs as the Google Sheet)
backend/app/             FastAPI app (see architecture above)
backend/tests/           pytest suite
frontend/src/            React app: components/, hooks/ (events socket, speech, live voice), lib/ (API client, state, audio)
frontend/public/worklets mic capture worklet (resamples to 16 kHz PCM16)
PLAN.md                  milestones and decisions
```

## Seed facts (from the product blueprint)

Butter 2,400 g · cupcake recipe 20 g butter · 24 cupcakes booked for tomorrow · last 8 same weekdays
84, 88, 92, 95, 87, 89, 91, 94 (mean 90) · Lakshmi Dairy PO-501: 1,000 g butter due today 6:00 PM, not received.
