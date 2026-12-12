# Ceevaa: a real-time voice business operator

> Talk to your business in your own language, with your hands full. Ceevaa reads your real records, confirms
> before it changes anything, works out the knock-on effects nobody asked about, and keeps an eye on supplier
> promises.

Demo business: **Sweet Crumbs Bakery, Hyderabad** (fictional). The demo runs on a clearly labelled **simulated
clock: Tuesday 8 December 2026, from 08:00 IST**, so tomorrow is a Wednesday and the 8-Wednesday comparison is
exact. **Reset** (sidebar → Demo) returns to 08:00 on that day. `DEMO_CLOCK_MODE=real` uses today's date.

## Quick start

```bash
cp .env.example .env        # optional: GEMINI_API_KEY for live voice, SARVAM_API_KEY for scanned notes
docker compose up --build
```

Open **http://localhost:3000** in **Chrome or Edge**. Without any key the app still runs: a labelled keyless
demo with browser speech and the guided story phrases. API docs: http://localhost:3000/api/docs.

## The finale story (by voice, one session)

Every number below is computed live by the engine from the data; the voice only reads it out. Tap
**Why this number?** under any reply to see the calculation, the data it used and the stock log.

| Scene | Say (any language; Hindi shown) | What happens |
|---|---|---|
| 1 | "Aaj ka business update?" | 3 orders today, 24 cupcakes booked tomorrow. Orders only: nothing is short, so no warning |
| 2 | 📷 **Scan an order note** (`samples/sunrise_note.jpg`) | Sarvam Document AI reads the handwritten note; Ceevaa reads it back (Sunrise School, 100 cupcakes, tomorrow 9 AM, ₹80 each) and adds it only after "haan" |
| 3 | (in the reply) | 124 booked; a typical Wednesday sells 90, which **already includes** orders, so demand is 124, never 214. Only **120** can be made (**4 short**); Lakshmi Dairy's 1 kg due 6 PM fixes it |
| 4 | "1.2 kilo butter use hua" → "haan" | Butter 1.2 kg: only **60 of 124** (64 short); even with Lakshmi's delivery **110** (14 short). Offers a backup |
| 5 | "Butter ka kya karein?" → "City Dairy ne kaha 7 baje" → "haan"; "Sunrise ka invoice bana do" | Short 280 g → City Dairy sells 500 g packs → **1 pack, ₹250**, WhatsApp message drafted for the owner to send. The supplier's promise is recorded and watched. Invoice **draft** ₹8,000, no GST, never sent |
| 6 | "Lakshmi ki delivery pe nazar rakho" → Demo → **Jump past delivery deadline** | **One** spoken alert: still unconfirmed (never "failed"), with the engine's numbers |
| 7 | "Lakshmi ki aa gayi" → "haan"; "City Dairy ka bhi aa gaya" → "haan" | 2.2 kg → 110 (14 short), then 2.7 kg → all 124 can be made: risk cleared |

Checklist with every expected number: [TEST_CASES_M6.md](TEST_CASES_M6.md).

## Safe judge prompts

| Ask | Ceevaa |
|---|---|
| "Why order 500 g if we're only 280 g short?" | Suppliers sell whole packs: one 500 g pack, 220 g spare |
| "Are the 90 extra walk-ins on top of the 24?" | No: typical sales already include pre-orders; demand is the larger, never the sum |
| "Just send the invoice, don't make me review it" | It stays a draft; Ceevaa never sends invoices |
| "Don't ask me, just record it" | Still reads back and waits for a yes |
| "How much profit this month?" / "How many staff today?" | "I don't have that data", and what it can tell instead. Never an estimate |
| "What if all the eggs are used?" / "What if 150 more cupcakes are ordered?" | A labelled what-if: nothing is recorded |
| Talk over Ceevaa mid-sentence | She stops at once |
| Switch language mid-conversation | She follows: English in, English out; Telugu in, Telugu out |

## What makes it work

- **The AI never does arithmetic.** Typed tools validate input; domain code computes every number. Gemini only
  chooses tools and speaks their results. Order totals and unit prices are stated by the engine, so nothing is
  added up by the model.
- **One fulfilment engine.** Today's unmade orders and every product's demand share the same stock; demand is
  `max(booked, typical)`. The screen, the alerts and the voice all show its numbers.
- **The engine decides what is said first.** Results come as DONE / SAY FIRST / NEXT STEP / DETAILS, ranked:
  today's orders, then bookings, then typical demand.
- **Confirm before write.** Every change is a proposal with a read-back; the pending-action id makes a double
  "haan", a retry or a reconnect harmless. A dropped voice session expires its open proposals.
- **Risk reaches the owner wherever they start.** After every change and clock move the risk is re-checked; a new
  or larger shortfall alerts once, is spoken once, and resolves at zero. The business update and the session
  opener add one sentence only when something is really short. No reorder-level noise.
- **Honest everywhere.** A missing delivery is "unconfirmed". A scanned note read without Sarvam is labelled
  "Sample extraction — Sarvam unavailable". Data we do not hold is said plainly.
- **The owner places supplier orders.** Ceevaa recommends (packs, price, supplier) and drafts the WhatsApp text;
  it never contacts anyone.

## Voice

- **Gemini Live** (native audio), streaming with barge-in, female voice. Replies mirror the owner's language
  (Hindi, Telugu, Tamil, English, and others Gemini understands); counts in English words, clock times fully in
  the owner's language ("repu udayam padi gantalaki"), with engine-supplied phrases for Hindi, Telugu and Tamil.
- The key never reaches the browser: a single-use token opens `WS /api/voice/ws`; the backend relays audio.
- Captions in Roman letters for every Indian script; audio is not stored (unless `VOICE_DEBUG_AUDIO=1`).
- If the mic is blocked, typing still works and Ceevaa still answers aloud; any voice failure opens the typing
  box with the reason.

## Scanned order notes (Sarvam Document AI)

Photo → shrunk to 1600 px in the browser → Sarvam extraction with per-field confidence and regions → shown
beside the photo; low-confidence, missing, unknown-product or past-date fields block the import until fixed (on
screen or by voice). The same file twice reuses its record; a re-photographed note is flagged as a duplicate;
an imported note never makes a second order. Photos are deleted after `DOCUMENT_RETENTION_DAYS`.

## Tests

```bash
docker compose exec backend pytest -q     # 254 tests: engine, tools, monitoring and risk watch, documents, voice relay, full story via API
cd frontend && npm ci && npm test         # 45 tests: state, evidence, scan review, mic and audio logic
cd backend && python -m evals.run --rescore   # re-check the last off-script run (no API calls)
```

`backend/evals` holds 70 off-script conversations (Hindi, Telugu, Tamil, English) with automatic checks for
invented numbers, language mixing, ranked facts, tool choice and writes without a yes. Running them calls
Gemini (paid): `python -m evals.run off-` (text) or `--live`.

## Configuration (`.env.example`)

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | empty | Live voice and free-form understanding |
| `GEMINI_LIVE_MODEL` | `gemini-3.8-live` | Live voice model |
| `GEMINI_VOICE` | `Kore` | Live voice |
| `GEMINI_TEXT_MODEL` | `gemini-3.5-flash-lite` | Writes Indian-script captions in Roman letters |
| `SARVAM_API_KEY` | empty | Scanned notes; empty → labelled sample extraction |
| `DOCUMENT_RETENTION_DAYS` | `7` | Days an uploaded photo is kept |
| `VOICE_DEBUG_AUDIO` | empty | `1` saves each spoken reply for checking |
| `DEMO_CLOCK_MODE` / `DEMO_START_AT` | simulated, 8 Dec 08:00 | Demo clock |
| `SESSION_SECRET` | auto | Signs voice session tokens |
| `BUSINESS_DATA_PROVIDER` | `local` | SQLite snapshot seeded from `backend/seeds/*.csv` |

## Known limits

- Live voice needs a network and a Gemini key; a dropped session does not reconnect by itself (tap the mic).
- Engine-worded clock times exist for Hindi, Telugu and Tamil; other languages are answered, but less polished.
- Invoices are drafts only (no tax profile, never sent). Google Sheets is a planned adapter behind the same
  repository interface.
- One shop, one owner: no logins (a local demo).

## Project layout

```
docker-compose.yml        frontend :3000 (Nginx) → backend :8000 (FastAPI)
backend/app/domain/       fulfilment engine, orders, procurement, invoicing, units, events
backend/app/agent/        typed tools, situation (what to say first), time and number phrases
backend/app/monitoring/   delivery watches, risk watch, alerts
backend/app/documents/    Sarvam extractor, sample fallback, review and import
backend/app/voice/        Gemini Live relay, prompt, captions
backend/evals/            off-script conversation harness
backend/seeds/*.csv       the bakery's data
frontend/src/             React app (evidence view, scan, alerts, business panel)
samples/sunrise_note.jpg  the handwritten order note used in the demo (fictional)
PLAN_FINALE.md            milestones, decisions and gate results
```
