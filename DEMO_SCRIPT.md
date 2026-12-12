# Ceevaa: pitch and demo script (3:00)

Setup before going on: headphones on, Chrome, `http://localhost:3000`, **Reset demo** (sidebar → Demo), sidebar
closed, the note photo `samples/sunrise_note.jpg` ready to pick, speaker volume up. One practice tap on the mic
to grant permission, then **New conversation**.

## 0:00–0:25 · Who and why (talking to the judges, app on screen)

> "Meet the owner of Sweet Crumbs, a small bakery in Hyderabad. Her day is flour on her hands, an oven timer, a
> customer at the counter, and a supplier who said 'six o'clock'. She thinks in Telugu and Hindi with English
> numbers. She does not have time to open a spreadsheet — but every decision she makes depends on one: can I make
> tomorrow's orders?
>
> Ceevaa is a voice operator for her business. It doesn't chat about the business; it runs the numbers on her real
> records, tells her what matters first, and never changes anything without her yes."

## 0:25–2:35 · The story, by voice

| Time | Do / say | Point to make (one line, while Ceevaa talks or right after) |
|---|---|---|
| 0:25 | Tap mic: **"Aaj ka business update?"** | Short, in her language: today's orders, tomorrow's bookings. Nothing short, so no warning |
| 0:40 | 📷 **Scan an order note** → pick the photo | "A school's order came on paper." Sarvam reads her handwriting; low-confidence fields would be flagged |
| 0:55 | Ceevaa reads it back → **"Haan"** | Nothing is added until she says yes. Now: **only 120 of the 124 can be made, 4 short** — she didn't ask, Ceevaa checked |
| 1:15 | **Hands-busy moment:** turn away from the screen, keep "working": **"1.2 kilo butter use hua"** → **"haan"** | No screen, no typing. **60 of 124**; even with Lakshmi's delivery only **110** |
| 1:35 | **"Butter ka kya karein?"** | 280 g short → City Dairy sells 500 g packs → **one pack, ₹250**. WhatsApp text drafted; **she** sends it — Ceevaa never orders |
| 1:55 | **"Sunrise ka invoice bana do"** → **"haan"** | Draft invoice ₹8,000, no GST, never sent. Show the PDF link in the sidebar for a second |
| 2:05 | **"Lakshmi ki delivery pe nazar rakho"**, then Demo → **Jump past delivery deadline** | Ceevaa speaks up on her own: delivery **unconfirmed**, never "failed", with what it means for tomorrow |
| 2:20 | **"Haan, aa gayi"** → **"haan"** | 2.2 kg → 110. Then City Dairy's pack → **all 124**: risk cleared |

If short on time, skip the invoice (1:55) and the City Dairy receipt.

## 2:35–3:00 · How it's built (show, don't tell)

Tap **Why this number?** under the last reply.

> "Gemini Live handles the conversation in any language — but it never does arithmetic. Every number comes from
> a fulfilment engine over her real orders, stock, recipes and suppliers; you can see the calculation and the
> rows it used. Every change is read back and waits for a yes. Alerts fire once and are checked after every change.
> 254 backend tests, and 70 off-script conversations in four languages checked automatically for invented
> numbers. Ceevaa: her business, in her voice."

## Judge Q&A (rehearse these)

| Question | Answer |
|---|---|
| Why not just a chatbot over a spreadsheet? | The model picks tools; the engine computes. Numbers are reproducible, explained (evidence view) and never guessed |
| What if it mishears "haan"? | Changes wait for a clear yes about *that* proposal; a double yes or reconnect never applies twice; a dropped session expires the proposal |
| Typical 90 plus 24 booked — isn't that 114? | No: typical sales already include pre-orders. Demand is the larger of the two |
| Why 500 g if only 280 g short? | Suppliers sell whole packs; it says the spare (220 g) |
| What if Sarvam is down? | The note is filled from a clearly labelled sample extraction; the owner still reviews it, and nothing is added without her yes |
| Other languages? | Gemini understands them; Hindi, Telugu and Tamil also get engine-worded clock times. More are on the roadmap |
| Real business? | Fictional bakery, real flow; data sits behind a repository interface (Google Sheets adapter next) |

## Recording notes

- 3:00 edited video: record the story twice, keep the cleaner take, cut only pauses (never Ceevaa's numbers).
- One longer unedited rehearsal, including an interruption (talk over a readback) and a language switch to
  English mid-story — shows it is live, not scripted.
- Before each take: **Reset demo** (that wipes the demo data — fine for recordings, not during anyone's testing).
