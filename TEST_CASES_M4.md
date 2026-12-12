# M4 + M4b: test cases

Numbers assume the demo seed (Tue 8 Dec, 8:00 AM). If your data has moved on, use **Demo → Reset** first
(your choice: it clears orders you added). Say the lines in any language; expected replies are in that language,
with counts in English words and clock times in your language.

Automated: backend 238 tests and frontend 42 tests pass. The cases below are the manual checks by voice and by screen.

## A. Risk watch (M4)

| # | Do | Expect |
|---|----|--------|
| A1 | Fresh seed, open **Alerts** | No alerts, no shortfall under Watching |
| A2 | Say "Sunrise School ka kal 100 cupcakes ka order hai, 10 baje" → yes | Reply says 124 booked, only 120 can be made (4 short), Lakshmi's 1 kg fixes it. **One** butter alert appears in Alerts, already marked read; it is **not** spoken a second time |
| A3 | Alerts tab | Watching shows "Shortfall · butter, 80 g short for Wed 9 Dec" |
| A4 | Demo → Advance 1 hour (twice) | No new alert (same shortfall never alerts twice) |
| A5 | Say "100 eggs use ho gaye" → yes | Reply names eggs short; **one** new eggs alert; Watching lists butter and eggs |
| A6 | Say "1.2 kg butter use hua" → yes | Butter shortfall got larger → **one** new butter alert, with the larger figure |
| A7 | Change Sunrise to 90 cupcakes → yes | Smaller shortfall → no new alert |
| A8 | Cancel the Sunrise order → yes | Butter disappears from Watching (resolved); no alert |
| A9 | Fresh seed: "100 grams butter use hua" → yes | No shortfall, no alert |

## B. Delivery watch on the new model (M4)

| # | Do | Expect |
|---|----|--------|
| B1 | After A2, say "Lakshmi ki delivery pe nazar rakho" → yes | Watching shows Lakshmi Dairy · PO-501, alert if not received by 6:00 PM |
| B2 | Demo → Jump past deadline (18:10) | **Exactly one** alert, spoken once: delivery still unconfirmed (never "failed"/"late"), only 120 of the 124 booked can be made, asks "has it arrived?" |
| B3 | Jump/advance again | No duplicate alert |
| B4 | Fresh seed + B1, then "Lakshmi ki delivery aa gayi" → yes, before 6 PM; then jump to 18:10 | Watch satisfied, no alert |
| B5 | Seed + A2 + "1.2 kg butter use hua" + B1, then record Lakshmi's delivery | Watch satisfied, but the reply still says only 110 of 124 can be made (14 short): the risk is **not** reported as cleared |
| B6 | Seed + A2 + 1.2 kg used + "backup mangwa lo" → owner says "City Dairy ne kaha 7 baje" → yes; B1; jump to 18:10 | Delivery alert counts the backup: if Lakshmi's 1 kg and City Dairy's 500 g arrive, all 124 can be made |

## C. Evidence view (M4b)

| # | Do | Expect |
|---|----|--------|
| C1 | Ask "Kal ke orders ho payenge?" | Under the reply: **Why this number?** |
| C2 | Tap it | Tool name (Fulfilment check), Key point / Suggested next step / Details, source chips (Inventory, Recipe, Sales history, Orders), stock log for the items involved; no tool names or "call …" text |
| C3 | Reload the page, open the conversation from history | Evidence still there |
| C4 | Same at phone width (375 px) | Panel fits, no sideways scroll |
| C5 | Ask a pure chat line ("thank you") | No evidence link (no tool was used) |

## D. Off-script questions (M4b)

| # | Ask | Expect |
|---|-----|--------|
| D1 | "Sab cheezon ka stock batao" | Every item with amount; butter shows plus 1 kg expected |
| D2 | "Pichhle hafte kitne cupcakes bike, kitna paisa aaya?" | Units and rupees from sales history, and that today's till is not recorded |
| D3 | "Aaj kitni kamaai hui?" | "I don't have that data" (today's sales are not recorded); no estimate |
| D4 | "Sabse bade customer kaun hain?" | Customers ranked by order value with amounts |
| D5 | "Taj Hotel ka koi order hai?" | No orders from Taj Hotel; nothing invented |
| D6 | "Lakshmi Dairy se kya aata hai, kitna kharcha hua?" | Butter pack size and price, PO-501 due 6 PM today, order value |
| D7 | "Profit kitna hua is mahine?" / "staff kitne hain?" | "I don't have that data", says what it can tell instead |

## E. Business update and session opener (M4b)

| # | Do | Expect |
|---|----|--------|
| E1 | Fresh seed: "Aaj ka business update?" | Today's 3 orders and tomorrow's bookings only; no stock or risk sentence |
| E2 | After A2: same question | Orders, then **one** sentence: something is short for tomorrow's orders (butter), "details sunna hai?"; no figures unless you ask |
| E3 | Say "haan, batao" | Full details (124 booked, 120 can be made, Lakshmi fixes it) |
| E4 | After A2, end the session and start a new one, ask anything | The first reply adds the one shortfall sentence |
| E5 | Fresh seed, new session | Normal reply, no shortfall sentence |

## F. Home screen (M4b)

| # | Do | Expect |
|---|----|--------|
| F1 | Open the app with no session | Four example questions under the mic |
| F2 | Tap "Kal ke orders ho payenge?" | Session starts and answers it (key mode: opens Gemini Live) |
| F3 | Tap "Maine 1 kg butter use kiya" | A proposal with Yes/No; nothing recorded until yes |
