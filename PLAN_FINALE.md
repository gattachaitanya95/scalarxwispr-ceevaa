# Ceevaa — Finale Implementation Plan

Source: *Ceevaa Finale Product Execution Blueprint v1.1* (11 Dec 2026), checked against this repository at
commit `02508c0`. Finale: **13 Dec 2026**.

## 0. Where the code is today vs. what the finale needs

| Area | Today (in repo) | Finale gap | Size |
|---|---|---|---|
| Quantities | Grams only: `ingredients.stock_g`, `recipes.grams_per_unit` (int); eggs = 9,000 g; `to_grams()` accepts g/kg only | Mass / volume / count units, Decimal recipe qty (0.5 egg), pack conversions (trays), "unknown" ≠ 0 | **L**: touches schema, capacity, impact, tools, keyless parser, seeds, tests |
| Seed fixture | 5 ingredients, prototype recipe, offsets relative to the **real date** | 6 items (milk, chocolate, eggs in pieces), finale recipe, dated sales history (10-day + 8-Wednesday, consistent), fixed demo date | M |
| Clock | Real IST time + forward-only offset (`storage/state.py`) | Simulated **Tue 8 Dec 2026 08:00 IST**, visibly labelled | S |
| Orders | Flat `orders` table (one product per row, customer as text) | Customers, sales orders + lines, price snapshot, source document, propose/confirm, update/cancel | M |
| Impact engine | Per product, per ingredient, independent (`domain/impact.py`) | Aggregate requirements across products sharing an ingredient; typed `BusinessEvent`; hypothetical scenarios | M |
| Purchasing | `purchases` table + receipt proposal (single line) | Suppliers (pack increment, price), PO create with residual→pack rounding, PO lines, goods receipts (partial, no over-receive) | M |
| Invoices | None | Draft from confirmed SO, frozen snapshot, PDF, "tax not configured" | M |
| Documents / Sarvam | None | Upload → hash → async Sarvam extract → review → import via SO service; keyless labelled fixture | **L** (external dependency) |
| Monitoring | Supplier watch, one alert per key, spoken in live session | Linked to aggregate demand + backup PO; resolution from actual receipts | S |
| Voice | Gemini Live relay, barge-in, tools, confirmation, alerts injected | New tools + prompt; tell the live session when a document import is approved | M |
| UI | Voice home, sidebar business panel, alerts, demo controls | Digitise (upload/review), invoice + PO preview, 6-item stock with units, open POs, clock label | M–L |

Engineering rules carried from the blueprint: no rewrite of the voice relay or monitoring pipeline; every new
write goes through the existing pending-action (propose → confirm) mechanism; SQLite stays the source of truth.

## 1. Decisions taken in this plan (change any you disagree with)

1. **No commits, tags or branches before 13 Dec.** Milestones are saved as snapshot patches and turned into one
   commit each on 13 Dec (§4).
2. **Units:** store stock as an integer in the item's base unit (`g`, `ml`, `piece`); store recipe quantity as
   a Decimal string per product unit (`"0.5"` eggs). Capacity = `floor(stock / qty)` with `Decimal`. Pack
   conversions (e.g. tray = 30 eggs) live in an `item_packs` table; an unknown pack makes Ceevaa ask, never guess.
3. **Fixture:** replace the prototype fixture with the finale fixture and update the existing tests to the new
   numbers (the blueprint allows "migrate with updated tests"). Keeping two fixtures alive doubles test work for
   no demo value. The prototype stays reachable as commit `02508c0`.
4. **Demand scope:** requirements are aggregated over **unfulfilled confirmed order lines for the target date**.
   Today's three orders are seeded as 2 `fulfilled` + 1 `ready` (already produced), so they claim no stock.
   No other product has an order tomorrow, so butter serves only the 124 cupcakes and the blueprint numbers hold.
5. **Duplicate documents:** exact duplicate = same SHA-256 → reuse the existing record. A re-photographed note
   has a different hash, so the importer also checks for a likely duplicate order (same customer + product +
   fulfilment date + qty) and asks before creating it.
6. **PDF:** generated server-side with `fpdf2` (pure Python, small, no system dependencies in Docker).
7. **Invoice header:** fictional Sweet Crumbs Bakery details from a settings row; "DRAFT · tax not configured".
8. **Clock:** `DEMO_CLOCK_MODE=simulated` (default) starts at `DEMO_START_AT`; the existing real-date mode stays
   behind `DEMO_CLOCK_MODE=real` rather than being deleted. Why simulated: the story needs "today = Tuesday,
   tomorrow = Wednesday, Lakshmi due 18:00 today". On the real finale date (Sunday 13 Dec) tomorrow is Monday,
   so the 8-Wednesday baseline is the wrong comparison, and an evening demo would already be past the 18:00
   deadline. A fixed clock also makes tests and judge runs reproducible.
9. **Prices (owner-given):** Lakshmi Dairy butter ₹550/kg (PO-501 = ₹550). City Dairy butter ₹500/kg, sold in
   500 g increments, so the backup PO is 500 g = **₹250**. Cupcake list price ₹80.
10. **Language:** handwritten documents are English only; voice stays Telugu / Hindi / English.
11. **No-key mode: no further work (owner's decision, 12 Dec).** The demo and every gate from M3 on run with
   keys. What already exists (keyless parser, Story-prompt buttons, M0–M2 no-key replies) stays and its tests
   keep passing, but nothing new is built for it: no new phrases, buttons or no-key gates. Backend tests remain
   deterministic and need no keys. A labelled sample extraction is kept only as the fallback when Sarvam fails.
12. **Evaluation criteria (Round 1, mentors, 100 points)** decide what to spend the remaining time on:
   | Criterion | Weight | What it means for the build |
   |---|---|---|
   | Build depth: logic, data and fallbacks beyond the APIs | 50% | Our own engine does every calculation; make it **visible** (evidence view), and make fallbacks real and labelled (Sarvam fails → sample extraction; mic fails → typing; a provider error → an honest message) |
   | Live reliability: mentors use it off-script | 20% | General read-only tools for questions outside the story, an honest "I don't have that data", and an off-script test pass **before** M5, not only in M8 |
   | Voice-first flow: how much of the core task runs on voice | 15% | Every step of the story, including the scanned note, ends in a voice read-back and a spoken "haan" |
   | User fit for voice: clear user, real pain, why voice wins | 15% | Pitch and demo script: the owner has dough on their hands, thinks in Hinglish, needs answers mid-task; show one hands-busy moment |
13. **Gemini never computes.** Every number it says comes from a tool result; it never adds, subtracts or
   combines figures, and re-calls the tool when a number is questioned (rule added after the 424 what-if bug).
   This is part of the build-depth story, not only a bug fix.
14. **The risk must reach an unscripted user (owner's decision, 12 Dec).** Until now the value showed only when
   the owner reported usage, added an order, asked directly, or jumped the clock to the 6 PM alert. An
   unscripted mentor could miss it. Four changes, all generic:
   - risk is watched after every business change, not only one delivery deadline (M4);
   - the business update stays orders only, **plus one sentence offering details when a real shortfall exists**
     (confirmed or expected orders cannot be met); with no shortfall, still orders only (M4b). This revises
     the 11 Dec "orders only, never stock" rule;
   - the same one sentence when a voice session starts, if a real shortfall exists (M4b);
   - example questions on the home screen so a first-time user tries the high-value flows (M4b).

## 2. Milestones

Every milestone ends with a **gate**. Do not start the next one with a failing test, a number that cannot be
explained, or broken baseline voice. Save a snapshot at every gate (§4); commits are made on 13 Dec only. Test IDs refer to blueprint §13.

### M0 — Baseline + Sarvam spike  *(~1 h)*
**Build**
- Create the snapshot folder and script (§4); no git changes.
- `docker compose down -v && docker compose up --build` with no `.env`; run `docker compose exec backend pytest -q`
  and `cd frontend && npm ci && npm test`; record the pass counts in this file.
- **Sarvam spike (riskiest external dependency, do it first):** a throwaway script in the scratchpad that sends a
  photo of the real handwritten Sunrise School note to Sarvam Document AI `doc_ai.extract` with the order schema,
  polls status, fetches results. Record: exact SDK/endpoint signature, latency, field accuracy, confidence
  format, failure states.
- Quick check that the pinned Gemini Live model still answers with tools (it is 2 days old).

**Gate**
- App opens at `localhost:3000` without keys; baseline test counts recorded; all green.
- Sarvam spike returns usable fields from the real handwriting **or** we decide the fallback now (see Q2).

### M1 — Finale fixture, units, simulated clock  *(~4 h; no new features)*
**Build**
- Schema with canonical names (§5): `inventory_items` (replaces `ingredients`: `unit_dimension`, `base_unit`,
  `on_hand` int, reorder level), `product_requirements` (replaces `recipes`; `qty_per_unit` Decimal text,
  `recipe_version`), `item_packs`, `entity_aliases`, `settings` (business profile, timezone, tax profile, demo flag),
  `customers`, `suppliers` (default terms, pack increment, price or NULL = unknown). Migration from the old
  volume = reset to the new seed (the demo DB has no user data worth keeping).
- `domain/units.py`: `normalize_quantity(item, qty, unit)` → base int or a clarification/dimension error.
- Seeds: butter 2400 g, flour 18000 g, sugar 12000 g, eggs 140 pc, milk 8000 ml, chocolate 3000 g; cupcake
  recipe 20 g / 40 g / 30 g / 0.5 pc / 25 ml; product prices; customers; suppliers (Lakshmi Dairy, City Dairy
  500 g increments); PO-501 Lakshmi 1 kg due Tue 8 Dec 18:00; today's 3 orders; tomorrow 24 cupcakes; **one dated
  `sales_history` table** holding 28 Nov–7 Dec and the 8 Wednesdays (2 Dec = 94 appears once).
- Simulated clock; UI badge "Simulated · Tue 8 Dec 2026".
- Port `capacity.py`, `impact.py`, `tools.py`, `keyless.py` to units. Keyless parser learns ml/l/pieces/eggs.

**Gate**
- T01, T02 pass. Flour/sugar/eggs/milk are never accidentally binding (capacity 450/400/280/320 > 120).
- All previous tests pass with updated numbers; prototype story (briefing → 1.2 kg butter → confirm → 60) still
  works by click and by keyless text in the UI.
- Restart the container: data survives. Reset restores the seed exactly.
- New unit tests: "3 trays of eggs" without a pack → clarification (T22); `1.2 kg` → 1200 g; `500 ml` on butter
  → dimension error.

### M2 — Sales orders + aggregate fulfilment engine  *(~4 h)*
**Build**
- `sales_orders` + `order_lines` (price snapshot, `source_document_id`), migrate the flat `orders` data.
- `domain/orders.py`: `propose_sales_order` / update / cancel, all via pending actions; alias resolution for
  customer and product.
- `BusinessEvent` (typed, `event_id`, affected IDs) published **after commit**; `assess_business_impact(event |
  hypothetical_patch)` aggregates requirements over shared ingredients, separates on-hand vs. "if arrives",
  returns `incomplete/needs_config` for missing recipes, and labels hypotheticals.
- Tools: `get_sales_orders`, `assess_fulfilment_risk`, `get_weekday_baseline`, `get_recent_sales_trend`.

**Gate**
- T03 (via the order service, not OCR yet), T04 (120 / gap 4), T05 (1200 g / 60 / 64), T06, T07 (110 / 14 / no
  stock change), T14 + "150 instead of 100" → demand 174, nothing written.
- Robustness: T18 (100 eggs → 40 → 80 capacity → 44 short; both butter receipts do **not** clear the risk), T20
  (two products, one ingredient, no double claim), T21 (no recipe → qualified answer), T24 (cancel removes demand,
  does not reverse past consumption), T25.
- `124 + 90` never appears anywhere (explicit assertion).

### M3 — Purchasing, goods receipt, invoices  *(~4 h)*
**Build**
- `purchase_orders` + `po_lines` + `goods_receipts` (migrate `purchases`; PO-501 keeps its ID).
- `domain/procurement.py`: residual = `max(0, required − (on_hand + outstanding))` → round up to supplier
  increment → 500 g; price shown as "unknown" if not configured. Receipts reference a PO line; partial allowed;
  over-receipt refused; idempotent by key.
- `domain/invoicing.py`: draft from a confirmed SO only, one live draft per order, frozen lines. PDF via
  `fpdf2`, kept simple (one page, no styling work).
- REST: `/api/sales-orders`, `/api/purchase-orders`, `/api/purchase-orders/{id}/receipts`,
  `/api/invoices/drafts`, `/api/invoices/{id}/pdf`.
- Tools: `propose_purchase_order`, `record_goods_receipt` (replaces `propose_purchase_receipt`),
  `create_invoice_draft`, `get_open_purchases`. Each write is proposed, read back by voice, confirmed once.

**Gate**
- T08 (residual 280 g → 500 g; inventory unchanged after PO), T09 (₹8,000, linked to SO-SUN-001, PDF opens,
  status draft), T11 (2200 / 110 / 14), T12 (2700 / 135 / spare 11), T13 (400 g partial → 1600 / 80 / 44; 600 g
  outstanding).
- Double confirm of PO, invoice and receipt → one record each (DB count assertions).
- **`test_story_e2e.py`**: scenes 1, 3–7 end to end through the service/REST layer with scene 2 done via the
  order service. *From here the backend story is complete and provable.*

### M4 — Monitoring on the new model  *(~1.5 h)*
**Build**
- Commitment linked to PO-501 line + current aggregate demand; alert text computed from the fulfilment engine
  ("receipt not recorded", never "late/failed"); mentions the backup PO if one exists.
- Resolution: Lakshmi watch resolves on its receipt; the *risk* is reported cleared only when the shortage is 0.
- **Risk watch on every change (decision 14):** after each business event (order created / changed /
  cancelled, stock used, delivery received) and each clock move, rerun the fulfilment check for today and
  tomorrow. A shortfall that is new (or larger) raises one alert, spoken once in an open live session; the same
  shortfall never alerts twice; it resolves when the shortage is 0. Text comes from the engine, never a template
  with fixed numbers.

**Gate**
- T10: jump to 18:10 → exactly one alert, says 124 confirmed; repeat checks → no duplicate.
- Receipt before the deadline → no alert. Lakshmi only → watch resolved, shortage 14 still reported.
- The alert is spoken in an open live session (manual check with key).
- Risk watch: adding SO-SUN-001 raises exactly one shortfall alert (butter, tomorrow); confirming again or
  re-running checks adds none; 100 eggs used raises one for eggs; cancelling the order resolves the butter alert;
  a change that creates no shortfall raises nothing.

### M4b — Evidence view + off-script reliability  *(~4 h; new, from the evaluation criteria)*
Build depth is 50% of the score, but today the depth is invisible: a mentor hears "120 can be made" and cannot
tell our engine from a Gemini guess. Live reliability is 20% and mentors go off-script.

**Build**
- **Evidence view** ("Why this number?"), promoted from the cut list: for the last answer, the tool calls made,
  the figures they returned (booked vs typical, the limiting ingredient, pending deliveries, what-if label) and
  the data sources (`source_refs`), plus the inventory movement ledger. Fed from the tool calls already logged
  in the voice session; stored per message so it survives a reload.
- **General read-only tools** for questions outside the story: today's sales and takings, stock of every item,
  orders by customer / biggest customers, supplier deliveries and spend, a product's recipe. Each answers from
  data with sources; anything we do not hold gets "I don't have that data", never an estimate.
- **Risk reaches the user wherever they start (decision 14):**
  - business update (tool summary, prompt): orders only, then, only if a real shortfall exists for today or
    tomorrow, one sentence naming it and offering details ("Ek baat: kal ke orders ke liye butter kam pad
    raha hai, details sunna hai?"); no shortfall → no sentence;
  - session start: if a real shortfall exists, Ceevaa's first line mentions it in one sentence, in the owner's
    language; otherwise the normal greeting;
  - home screen: 3–4 example questions (e.g. "Kal ke orders ho payenge?", "Agar 150 order aaye toh?",
    "Maine 1 kg butter use kiya") that start the high-value flows when tapped or said.
- **Fallbacks, visible and labelled:** mic or live-voice failure → typing with a clear notice; a Gemini or
  romanizer error → an honest message, the session recovers; Sarvam failure → labelled sample extraction (M5).
- **Off-script pass (keyed, live voice):** run a question bank of ~30 unscripted prompts (questions outside the
  data, corrections mid-sentence, two requests in one, pushing back on a number, language switches, barge-in,
  "just do it without confirming"). Every failure gets a generic fix (prompt rule or tool), never a
  scenario-specific one, plus a regression test where it can be automated.

**Gate**
- The evidence view explains every number of the story scenes, with sources, on desktop and 375 px.
- Business update at seed state: orders only (no shortfall); after SO-SUN-001: orders plus the one shortfall
  sentence. Same for the session opener. Automated test for the summaries, manual check by voice.
- The question bank: no invented number, no write without a spoken confirmation, replies fully in the owner's
  language; results recorded in §6.

### M5 — Document intake with Sarvam, finished by voice  *(~5 h)*
Vertical slice, because review is human-in-the-loop and cannot be tested without a screen.

**Build**
- `documents/`: `DocumentExtractor` interface; `SarvamExtractor` (from the M0 spike); `FixtureExtractor` used
  only when Sarvam fails or is not configured, labelled "Sample extraction — Sarvam unavailable".
  Background worker with polling, 409/429 retry.
- `documents` table (sha256, mime, status machine uploaded → processing → needs_review → approved → imported |
  rejected, raw + reviewed JSON, confidences, provider job ID). Files stored under `/app/data/uploads` (not
  static), deleted after `DOCUMENT_RETENTION_DAYS`; document contents never logged.
- REST: `POST /api/documents`, `GET /api/documents/{id}`, `PATCH .../review`, `POST .../import` (calls the M2
  order service, so propose → confirm is the same path as voice).
- UI: **Digitise** — camera/upload, progress states, source image beside editable fields, low-confidence and
  missing fields highlighted.
- **Voice-first (moved here from M6, now required):** when extraction finishes, Ceevaa reads the order back in
  the open live session ("Sunrise School, one hundred cupcakes, kal subah ten baje — add karoon?") and the owner
  confirms by voice; low-confidence fields are asked about by voice. The tap button stays as the fallback.
- `SARVAM_API_KEY` in `.env.example` + compose; `/api/health` reports Sarvam capability honestly.

**Gate**
- Keyed: the real handwritten Sunrise note → correct fields → confirmed by voice → SO-SUN-001 → tomorrow 124.
- T15: low-confidence qty/date blocks import until corrected; rejected/failed job never imports.
- Same file twice → reuses the record (still 124). Re-photographed note → "looks like a duplicate" prompt.
- T23: change product alias in review, re-import → no second order.
- Sarvam forced to fail → labelled sample extraction; nothing claims OCR ran.

### M6 — Voice + agent integration  *(~3 h)*
**Build**
- Register all new tools as Gemini function declarations; update `voice/prompt.py` (pack increments, invoice
  and purchase-order read-backs, "why 500 g", hypothetical labelling, read back before every write).
- Every story scene reachable by voice alone; the screen only shows and explains.

**Gate (manual, keyed, written checklist)**
- Scenes 1–7 by voice in one continuous session, numbers identical to the API and the evidence view.
- Same request in Telugu, Hindi and English → same tool calls, same numbers.
- Barge-in during a readback, then "haan" → one write. Disconnect mid-proposal → proposal expired, data intact.
- Judge prompts: "why 500 not 280", "are the 90 extra walk-ins", "send invoice without reviewing" behave per §14.

### M7 — UI completion  *(~2 h; slimmed)*
**Build** (only what the story and the evidence need)
- Business panel: open POs with outstanding qty, risk summary; shorter product labels so order rows don't wrap.
- Documents: invoice preview + PDF download, PO preview, source references; Alerts: linked PO, resolve state.
- Error / processing states for document jobs.

**Gate**
- A first-time user completes the 7-scene story by voice without API paths or commands (ask someone to try).
- 375 px and desktop: no clipped confirmations or source details.

### M8 — Adversarial QA, packaging, rehearsal  *(~3 h + rehearsal)*
- Fresh clone + fresh volume (with keys) runs the full story in order; full `pytest` + `npm test` green inside
  Docker.
- Re-run the M4b question bank, the §14 judge challenge bank and the egg perturbation live; Sarvam outage →
  sample-extraction drill; a dropped live session recovers.
- **Pitch and demo script for user fit (15%):** who the owner is, the pain (busy hands, Hinglish, decisions
  mid-task), why voice wins, one hands-busy moment in the demo; how the depth is shown (evidence view).
- README (finale story table, reset, keys, limitations, safe judge prompts); `git grep` for secrets; no personal
  documents committed (sample note image is ours and fictional).
- Record the 3:00 edited video; one longer unedited rehearsal.

### Critical path and parallel work
```
M0 ─► M1 ─► M2 ─► M3 ─► M4 ─► M4b ─► M5 ─► M6 ─► M7 ─► M8
```
M5's backend (extractor, documents table, worker) can be built alongside M3/M4; its screen and voice
read-back come after M4b. Estimated remaining ≈ 22 focused hours.

### Time budget (revised 12 Dec)
| Window | Target | Needs you? |
|---|---|---|
| 12 Dec (travelling) | M3, M4 and the M5 backend: covered by automated tests, no mic or browser needed. Evidence view and general read tools (M4b build) | Only a quick look at each gate summary when you can |
| 13 Dec morning | M4b off-script pass (keyed voice), M5 screen + voice read-back with the real note, M6 | Yes: your mic and the real note |
| 13 Dec midday | M7 (slim), first-time-user check | Yes |
| 13 Dec afternoon | M8, pitch script, create the milestone commits (§4), push, rehearse, record | Yes |
| Hard rule | The story runs end to end by voice, keyed, by 13 Dec 14:00; anything unfinished is cut in cut-list order | |

### Cut list (in order, if time runs out)
1. P1 tools (recent trend beyond 10-day, chocolate-cake capacity, partial payments, supplier-invoice import).
2. Invoice PDF styling (keep a plain one-page PDF).
3. M7 extras beyond the story (PO preview, alert resolve state).
4. General read tools beyond the five listed in M4b.
5. Order update (keep create + cancel; already built, so only cut its UI).
Never cut: unit correctness, aggregate engine, idempotency, the real Sarvam extraction, the evidence view, the
off-script pass, voice confirmation of the scanned note, honest labelling of every fallback.
No-key mode is not on this list: no further work is planned for it (decision 11).

### To-do, after M5 (owner, 12 Dec)
- **Languages beyond Hindi, Telugu, Tamil, English.** Replies already mirror any language, but only these four
  have engine-worded clock times, the business-word table and harness coverage. Free code step: native time
  phrases and a short word table for Kannada, Malayalam, Marathi and Bengali; tell Marathi from Hindi by words,
  not script (both Devanagari, so Marathi gets Hindi time phrases today); for an unknown language, a neutral
  "say times in the owner's language" instead of Hindi phrases. Optional paid check: ~8 text-mode
  conversations (2 per language), only with the owner's yes.
- Dialects (Telangana / Rayalaseema Telugu): Gemini understands them; replies are standard Telugu. Harness
  word lists are standard-language, so dialect replies may be flagged falsely; check by ear, not by score.

## 3. Points in the blueprint that need care

- **Numbers check out** (verified): 2400/20 = 120; 1200 → 60 → gap 64; +1000 → 110 → gap 14 (280 g); +500 →
  135 → spare 11; 10-day mean 800/10 = 80; Wednesday mean 720/8 = 90; 150-order demand 174; eggs 40/0.5 = 80 → 44 short.
- **Shared butter:** the blueprint's numbers only hold if nothing else ordered for Wednesday uses butter (handled
  by decision 4). A judge who books a cake for tomorrow will correctly see different numbers.
- **T13 precondition** is "after the 1.2 kg consumption"; the test will set that up explicitly.
- **Hash-only duplicate detection** misses a re-photographed note (handled by decision 5).
- **Scene 2 timing (30 s)** depends on Sarvam job latency; measured in the M0 spike.
- **README currently says the demo runs on the real date**; it changes with the simulated clock in M1.
- The test table in blueprint §10 (T18–T25) is misplaced under the API section; treated as part of §13.

## 4. No commits until 13 Dec: milestone snapshots, then one commit each

Until 13 Dec nothing is committed, tagged or branched. The repo stays on `main` at `02508c0` (the prototype,
called **BASE** below), and all work stays uncommitted in the working tree. Each milestone gate is saved as a
**snapshot patch** outside the repo. On 13 Dec each snapshot becomes one commit, in order, and can be pushed
on its own.

**Snapshot folder:** `D:\Wispr_Hackathon_milestones\`, outside the repo, so `git clean` or a reset can never
touch it. Copy it to a cloud folder after every gate: until 13 Dec it is the only record of the milestones.

**At each gate (tests green), save a cumulative snapshot** (the whole difference from BASE, including new files
and binaries like the sample note image), plus a file list and the gate results:
```
git add -A --intent-to-add                       # makes new files visible to diff; stages no content, commits nothing
git diff --binary 02508c0 > D:/Wispr_Hackathon_milestones/m1.patch
git status --porcelain > D:/Wispr_Hackathon_milestones/m1.files.txt
# m1.gate.md: test counts, manual checks passed, the commit message to use on 13 Dec
```
A small script, `scripts/snapshot.ps1 m1` (outside the repo, in the milestones folder), does this so nothing
is forgotten. Mid-milestone, the same command with `m2-wip` gives undo points.

**Rolling back** to the last good gate (e.g. M1) if a milestone goes wrong:
```
git restore --source=02508c0 --staged --worktree :/
git clean -fd                                    # removes new files; .env and other ignored files are kept
git apply --index D:/Wispr_Hackathon_milestones/m1.patch
```

**On 13 Dec, one commit per milestone.** Every snapshot is cumulative, so each commit's tree is exactly the
state that passed that gate, and the diff between commits is that milestone's work:
```
git restore --source=02508c0 --staged --worktree :/ ; git clean -fd
git apply --index D:/Wispr_Hackathon_milestones/m1.patch
git commit -F D:/Wispr_Hackathon_milestones/m1.gate.md
# repeat for m2, m3, m4, m4b, m5 ... m8, each starting from the same restore + clean
```
The working tree is checked against the last snapshot first (`git diff` empty), so nothing unsaved is lost. Then:
```
git push origin HEAD~7:main      # M1 alone ... or one milestone at a time
git push origin main             # all of them
```
GitHub's `main` has not moved since BASE, so every push is a fast-forward.

Before pushing, build the final commit in Docker (`docker compose down -v && docker compose up --build`) and
run the tests. Earlier commits are byte-identical to states that already passed their gates.

## 5. The canonical operational model

The blueprint's thesis is that Ceevaa's value is a persistent model of business entities, relationships, state and
obligations, not the LLM. Of its five layers (a ingestion/mapping, b canonical records, c dependency/impact engine,
d validated actions, e voice), the finale builds **b–e for one business profile**; (a) is post-finale except for
the one reviewed document type. No separate milestone: it is the shape of the M1–M3 schema and M2 engine. What
that adds over a "bakery tables" design (≈1.5 h in total, spread over M1–M3):

| Concept | What we build | Where |
|---|---|---|
| Canonical entities | `inventory_items`, `products`, `product_requirements`, `customers`, `suppliers`, `sales_orders`/`order_lines`, `purchase_orders`/`po_lines`, `goods_receipts`, `invoices`/`invoice_lines`, `inventory_movements`, `documents`. Generic names; "recipe", "ingredient", "cupcake" are profile labels, not columns | M1–M3 |
| Business profile | `settings` row: business type, vocabulary ("requirement" shown as "recipe"), units supported, tax profile, timezone. Code reads the profile; no bakery strings in `domain/` | M1 |
| Units as data | dimension + base unit per item, pack conversions per item | M1 |
| Entity aliases | `entity_aliases(entity_type, entity_id, alias, source, approved_at)`: "maska" → butter, "Lakshmi" → supplier, "cupcakes" on a note → product. Used by voice tools and document import; new aliases approved during review are saved (T23) | M1 table, M2/M5 use |
| Provenance | every record carries `source_type`/`source_id` (seed, voice action, document, receipt) and `created_by_action`; every answer returns `source_refs` | M1–M3 |
| Typed relationships | foreign keys for SO→line→product→requirement→item, PO→line→receipt, invoice→SO, document→record; missing requirement = UNKNOWN, never 0 | M1–M3 |
| Dependency resolver | `domain/dependencies.py`: from changed entity IDs to affected products, open order lines, PO lines and commitments, by ID (no fuzzy strings). Drives `assess_business_impact` after each `BusinessEvent` | M2 |
| Evidence | evidence view shows the records, movements and source refs behind the last answer (cut item 2 if short on time) | M7 |

Explicitly **not** built (blueprint §15 boundary): Excel/CSV onboarding and column mapping, LLM schema mapping,
graph database, second vertical, bi-directional sync.

Pitch line this supports: *the same engine answers for any product and any ingredient because it reasons over
entities and relationships, which is why the egg perturbation and the two-products test work without new code.*

## 6. Gate results

### M0 — passed (11 Dec 2026)
- Baseline at `02508c0`: backend **135 passed** (locally and inside the container), frontend **38 passed**.
- `docker compose down -v && up --build` with no keys: app at `localhost:3000`, `/api/health` reports
  `keyless_demo`, voice "GEMINI_API_KEY not set".
- Gemini Live: `gemini-3.8-live` (pinned) connects in 0.8 s and calls tools; `gemini-4-live` (released 2 Dec)
  also works. Stay on 3.8. Note: Live needs `api_version="v1beta"` (already set in `api/voice.py`); the SDK's
  default `v1` returns HTTP 404 at the handshake.
- Sarvam Document AI on the real handwritten note (raw HTTP, `POST /doc-ai/v1/job/extract`, `language=en-IN`,
  `mode=basic`): every field correct, confidence 0.98–0.995 (customer Sunrise School, cupcakes, 100, Wednesday,
  9 AM, 80); missing fields come back `null` with confidence 0. Total 15.7 s, of which 9 s was uploading the
  5 MB photo, so M5 resizes images (~1600 px JPEG) before submitting. Sources come as `region_norm` boxes per
  field, usable for highlighting on the source image. No SDK needed: `httpx` (already a dependency) is enough.

### M1 — passed (11 Dec 2026)
- Backend **166 passed** (135 existing, updated to the finale fixture, + 31 new in `tests/test_finale_fixture.py`),
  locally and inside the container. Frontend **39 passed**, `tsc` clean.
- Canonical schema v2: `inventory_items` (dimension + base unit), `product_requirements` (Decimal qty),
  `item_packs`, `entity_aliases`, `settings`, `customers`, `suppliers`, `supplier_items`. An old volume is
  rebuilt and reseeded (conversations and preferences kept); eggs are never reinterpreted from 9,000 g.
- T01 (six items with units), T02 (10-day mean 80, 2 Dec = 94 stored once, 8-Wednesday mean 90) pass.
  Capacities: butter 120 binds; flour 450, sugar 400, eggs 280, milk 320.
- Units: kg/g/ml/litre/pieces/eggs convert; `500 ml` of butter and `1.2 kg` of eggs are refused; `3 trays` asks
  for the tray size (T22) and works once a pack is configured; half an egg per cupcake is exact.
- Simulated clock: "Simulated · Tue 8 Dec 2026" from 08:00 IST, ticks, jumps forward only, reset returns to 08:00,
  never auto-resets; real-date mode kept behind `DEMO_CLOCK_MODE=real`.
- Docker (no keys): consume 1.2 kg → confirm → 1.2 kg / 60 / 30 short / 110; double confirm changes nothing;
  data survives a backend restart; reset restores the seed. UI shows the six items in their units, today's
  orders with Completed / Ready chips, and the simulated clock chip.
- Owner decision (11 Dec, after a live voice check; revised 12 Dec by decision 14, which adds one sentence when a real shortfall exists): the business update is customer orders only (today's
  orders and status, tomorrow's bookings). No stock, shortage risk or supplier deliveries in it, ever.
  Inventory and risk come up when the owner reports using an ingredient (the confirmed consumption carries
  the impact) or asks directly. Same rule in the voice prompt, the English tool summary and the no-key reply.
  Scene 1 of the blueprint is adjusted accordingly.
- Live voice check fixes (11 Dec), all generic rules on live data, none special-cased:
  after any confirmed usage the reply gives new stock, booked / typical / can make, then a demand check:
  every ingredient against today's unmade orders (confirmed, not ready or fulfilled) plus tomorrow's demand
  (max of confirmed bookings and typical sales, products sharing an ingredient added up); a shortfall for
  today's orders is reported first as urgent, and tomorrow's capacity reserves stock for today's orders, naming only the short ingredients with the amount short, and any open delivery
  with supplier, amount, due time and what it fixes. No reorder-level warnings (owner's rule, 11 Dec). Same in the no-key reply and the prompt.
  Owner captions in a non-Indian script (e.g. "haan" heard as Chinese) are re-read with Ceevaa's previous
  line as context, never adding words or numbers.
- Naming note: `ingredient_id` stays in ids and tool arguments (bakery profile word for an inventory item);
  purchase quantities keep `ordered_g`/`received_g` names until purchase lines replace them in M3.

### M2 — passed (11 Dec 2026)
- Backend **200 passed** (199 in the no-key container; 22 new in `tests/test_m2_orders.py`), frontend **39 passed**.
- Schema v3: `sales_orders` + `order_lines` (price snapshot, `source_document_id`, due time) replace the flat
  `orders`; `business_events` table. Old volumes are rebuilt. `list_orders` stays as the per-line view.
- Order service (`domain/orders.py`): create / change / cancel, each a proposal confirmed once; new customers
  created on confirm; repeat orders flagged; ready/fulfilled/cancelled orders refused; ids `SO-SUN-001`.
- Business events (`domain/events.py`): typed, stored once, queued after commit, pushed by `after_change`.
- Fulfilment engine (`domain/fulfilment.py`): one check for real data or a labelled what-if (stock used, an
  order's quantity, a new order); today's unmade orders first; shared ingredients add up; each product's
  capacity is after the other products' demand (no double claim); missing recipes -> `needs_config`.
  M1's shortfall text now runs on it (no parallel logic).
- Tools: `get_sales_orders`, `propose_sales_order`, `propose_order_update`, `propose_order_cancellation`,
  `assess_fulfilment_risk` (with what-ifs), `get_recent_sales_trend` (`get_historical_sales` is the weekday
  baseline). API: `/api/orders`, `/api/orders/{id}/update|cancel`, `/api/insights/fulfilment`.
- No-key: create/update/cancel order, fulfilment check and "agar ... 150" what-if, in Hindi-English.
- T03 (124, once), T04 (120 / 4), T05 (1200 g / 60 / 64), T06, T07 (110 / 14, no stock change), T14 (174,
  nothing written), T18 (40 eggs -> 80 / 44; both butter receipts leave eggs short), T20, T21, T24, T25 pass;
  "214" never appears.
- Docker (no keys): API order -> confirm -> 124 / 120 in the sidebar; retry is a no-op; survives restart;
  reset removes it. Caption fix from M1 included (converted captions reload the open transcript).
- Voice check fix: in a what-if, Gemini read the scenario total as already booked and added 150 again (424).
  What-if results now give the real confirmed figure and the scenario total separately; the prompt forbids
  doing arithmetic and says to re-call the tool when a number is questioned. Voice tool calls are logged.

### M3 — passed (12 Dec 2026)
- Backend **213 passed** (local and in the keyed container; 13 new), frontend **39 passed**.
- Schema v4: `purchase_orders` + `purchase_order_lines` (pack size, price snapshot) + `goods_receipts`
  replace the flat `purchases` (PO-501 keeps its id); `invoices` + `invoice_lines`, one live invoice per order
  (unique index). Old volumes are rebuilt. `list_purchases` stays as the per-line view (like `list_orders`).
- `domain/procurement.py`: residual = what is still short after open orders, from the fulfilment engine; rounded
  up to whole supplier packs; supplier with the least overshoot wins (then a known price, then cheaper);
  unknown price said as "price unknown". Ordering never adds stock.
- `domain/invoicing.py`: draft from a live order only (by id or the customer's one order; asks which if
  several), frozen lines, "tax not configured; no GST added", plain one-page PDF (`fpdf2`).
- Receipts: against a PO line, partial allowed, over-receipt refused, idempotent by key; PO status
  open → partial → received.
- Tools: `propose_purchase_order`, `propose_invoice_draft`, `get_invoices`; `propose_purchase_receipt` keeps
  its name (propose/confirm naming) and now records goods receipts. Events `purchase.ordered`,
  `invoice.drafted`. Prompt: backup ordering, "why 500 not 280", drafts never sent or taxed.
- REST: `/api/purchase-orders` (list, detail, propose), `/api/purchase-orders/{id}/receipts`,
  `/api/invoices/drafts`, `/api/invoices`, `/api/invoices/{id}`, `/api/invoices/{id}/pdf`
  (sales orders stay at `/api/orders` from M2). Demo state lists invoices.
- T08 (280 g → 500 g City Dairy ₹250; stock unchanged), T09 (₹8,000, SO-SUN-001, PDF, draft, once), T11
  (2200 / 110 / 14), T12 (2700 / 135 / 11 spare), T13 (400 g → 1600 / 80 / 44; 600 g outstanding; 700 g
  refused); double confirms → one PO, one invoice, one receipt. `test_story_e2e.py`: scenes 1–7 via REST.
- Docker (keyed, fresh volume): backup PO and invoice through the API, PDF served, both survive a restart,
  reset clears them.
- **Scene 5 reframed (owner's decision, 12 Dec):** the owner, not Ceevaa, contacts the supplier. Ceevaa's
  value is the decision, remembering the supplier's promise, and the follow-through:
  1. `recommend_purchase` (read-only): what is still short after open orders, supplier, whole packs, price,
     and a Hinglish WhatsApp message for the owner to send ("Open in WhatsApp" opens it ready to send; the
     owner picks the supplier's chat, so no phone number is stored or guessed). Shown as a card on screen.
  2. After the owner says the supplier confirmed: `propose_purchase_order` records the order with the
     supplier's promised time; on confirm it is watched automatically (alert if not received by then) and
     the message card clears. Ceevaa never says it ordered or contacted anyone.
  REST: `POST /api/purchase-orders/recommendation`. Backend **220 passed** (local and container).
- Voice fix (12 Dec): "1.2 kg butter and 30 eggs used" lost the butter, because each new proposal cancelled
  every open one. Proposals made for the same owner sentence (same voice turn / chat request) now stay open
  together; a later sentence still supersedes them. A failed confirm says why (replaced / expired), and the
  prompt forbids inventing a reason.
- Voice fixes (12 Dec, second pass): "1 pack" now means the supplier's pack (asks which supplier if packs
  differ); the recommendation never asks "order karun?" (the owner places it); a time for an order already
  watched moves the watch, and `supplier_promised` also updates the order's expected delivery; a bare time
  falls on the delivery's own day; "07:00" is 24-hour (only a bare "6" means evening). Caption conversions
  are logged (original -> converted) to trace a wrong caption.

### Structural fix before M4 (12 Dec)
- Risk results are engine-ranked: DONE / SAY FIRST / NEXT STEP / DETAILS (`backend/app/agent/situation.py`).
- Voice prompt rewritten: eight sections, one business-word table (Hindi / Telugu / Tamil), no Hinglish examples.
- Off-script harness `backend/evals/` (38 conversations, 4 languages; real prompt + tools via gemini-3.8-flash):
  `python -m evals.run [id] [--repeat N]`, `--rescore` re-checks the last replies without API calls.
  Two full runs: 138/142 turns clean, no language mixing, no invented numbers, no write without a yes.
- The Gemini key needs billing: the free tier allows 20 requests per model per day.
