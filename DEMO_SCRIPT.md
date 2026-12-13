# Ceevaa: pitch and demo script (3:00)

Setup before going on: headphones on, Chrome, `http://localhost:3000`, `DEMO_DATASET=bakery` (the default),
**Reset demo** (sidebar → Demo), sidebar closed, the note photo `samples/sunrise_note.jpg` ready to pick, speaker
volume up. Switch on **Hands-free** under the mic (allow the microphone once); the pill should read
*Say "Hi Ceevaa"*. Then **New conversation**.

Numbers below are the engine's for this order of steps on a freshly reset bakery (choosing **vanilla**).

## 0:00–0:25 · Who and why (talking to the judges, app on screen)

> "Meet the owner of Sweet Crumbs, a bakery in Hyderabad. Her day is flour on her hands, an oven timer, a
> customer at the counter, and a supplier who said 'six o'clock'. She thinks in Telugu and Hindi. She does not
> have time to open a spreadsheet — but every decision she makes depends on one: can I make tomorrow's orders?
>
> Ceevaa is a voice operator for her business. It runs the numbers on her real records — 14 products, 30
> customers, 7 suppliers — tells her what matters first, and never changes anything without her yes."

## 0:25–2:35 · The day, by voice

| Time | Do / say | Point to make (one line, while Ceevaa talks or right after) |
|---|---|---|
| 0:25 | Hands off the laptop: **"Hi Ceevaa, aaj ka business update?"** | A chime, and she answers: 3 orders today, 12 vanilla cupcakes booked tomorrow. Nothing short, so no warning |
| 0:45 | 📷 **Scan an order note** → pick the photo | "A school's order came on paper." Sarvam reads the handwriting; the panel opens beside the conversation |
| 0:55 | She asks **"chocolate ya vanilla?"** → **"Vanilla"** → she reads it back → **"Haan"** | The note only says "cupcakes" and there are two kinds: she **asks instead of guessing**. Order added; butter is now 126 g short for a typical Wednesday — Lakshmi Dairy's 1 kg at 6 PM covers it. She didn't ask; Ceevaa checked |
| 1:20 | **Hands-busy moment:** turn away, keep "working": **"1.2 kilo butter use hua"** → **"haan"** | No screen, no typing. Now short **326 grams** even with Lakshmi's delivery |
| 1:40 | **"Butter ka kya karein?"** | City Dairy sells 500 g packs → **one pack, ₹250** (174 g spare). The WhatsApp message is already on screen; **she** sends it — Ceevaa never orders |
| 1:55 | **"Kaise calculate kiya?"** | The engine's own working, item by item: needed, for which products, on hand, short. Tap **Why?** to show it laid out |
| 2:10 | **"City Dairy ne bola kal subah 7 baje"** → **"haan"** | The supplier's promise is recorded and watched. The banner flips to "deliveries together cover it" |
| 2:20 | Demo → **Jump past delivery deadline** | Ceevaa speaks up on her own: Lakshmi's delivery is **unconfirmed** (never "failed"), and the backup no longer counts on it |

If short on time, skip the explanation (1:55) and say it in the Q&A instead.

## 2:35–3:00 · How it's built (show, don't tell)

Open the sidebar: the **risk banner** ("at risk" / "how to avert it") and **Records** (every order, customer,
invoice and supplier order).

> "Gemini Live handles the conversation in any language — but it never does arithmetic. Every number comes from
> a fulfilment engine that plans stock the way a bakery does: today's orders, then tomorrow's bookings by time,
> then walk-in demand. You can see the working behind every number. Every change is read back and waits for a
> yes; a late delivery is never counted on. 286 backend tests and 70 off-script conversations in four languages
> checked automatically. Ceevaa: her business, in her voice."

## Judge Q&A (rehearse these)

| Question | Answer |
|---|---|
| Why not just a chatbot over a spreadsheet? | The model picks tools; the engine computes. Numbers are reproducible, explained under "Why?", and never guessed |
| What if it mishears "haan"? | Changes wait for a clear yes about *that* proposal; a double yes or a reconnect never applies twice; a dropped session expires the proposal |
| Typical sales plus bookings — isn't that double? | No: typical sales already include pre-orders. Demand is the larger of the two, never the sum |
| Why 500 g if only 326 g short? | Suppliers sell whole packs; she says the spare (174 g) |
| What if the delivery doesn't come? | After the deadline she says it is unconfirmed, and the backup is recalculated without it (1 kg, ₹500) |
| Two orders, not enough butter — who gets it? | The order due first. Then walk-in demand shares what is left |
| What if Sarvam is down? | The note is filled from a clearly labelled sample; the owner still reviews it, and nothing is added without her yes |
| Is it always listening? | Only with Hands-free on: the browser listens for "Hi Ceevaa"; Gemini connects only after the wake word, and a quiet session closes itself. Tap to talk always works |
| Other languages? | She replies in the owner's language and follows a switch; numbers in English or the owner's language, captions always in digits |
| Real business? | Fictional bakery, real flow; data sits behind a repository interface (Google Sheets adapter next) |

## Recording notes

- 3:00 edited video: record the day twice, keep the cleaner take, cut only pauses (never Ceevaa's numbers).
- One longer unedited rehearsal, including an interruption (talk over a read-back) and a switch to English
  mid-story — it shows it is live, not scripted.
- Before each take: **Reset demo** (that wipes the demo data — fine for recordings, not during anyone's testing).
