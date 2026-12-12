# M6: the story by voice — gate checklist

One continuous voice session, key mode. Expected numbers are the engine's and match the API and the
**Why this number?** panel. Start from a fresh demo (**Demo → Reset**, your choice: it clears your own test
orders). Speak in any language; the lines below are Hindi examples.

Automated: backend 253 tests pass (story end to end through the API, judge-prompt facts, dropped-session expiry).

## Scenes 1–7 in one session

| Scene | Say | Expect (numbers) | Evidence panel shows |
|---|---|---|---|
| 1 | "Aaj ka business update?" | 3 orders today; tomorrow 24 cupcakes booked. **No** shortfall sentence | Business update · Orders |
| 2 | Scan the Sunrise note (📷) | Read back: Sunrise School, 100 cupcakes, kal subah nau baje, "add kar doon?" → "haan" → read back → "haan" | Recorded · Orders · Document |
| 2b | (reply after the yes) | Added SO-SUN-001; **only 120 of the 124 booked can be made (4 short)**; Lakshmi's 1 kg (6 PM today) fixes it; offers to watch it | Fulfilment check · Inventory · Recipe |
| 3 | "Kal kitne cupcakes chahiye?" / "90 extra hain kya?" | 124 booked; a typical Wednesday sells 90, which **already includes** orders, so demand is 124, **never 214** | Sales history · Orders |
| 4 | "1.2 kilo butter use hua" → "haan" | Butter now 1.2 kg; **only 60 of 124 can be made (64 short)**; even if Lakshmi's 1 kg arrives, **110 (14 short)**; offers a backup | Stock log: butter −1200 → 1200 |
| 5a | "Butter ka kya karein?" | Short **280 g** after Lakshmi; City Dairy sells **500 g packs → 1 pack, ₹250 (220 g spare)**; WhatsApp message on screen; Ceevaa does **not** order | Backup order recommendation |
| 5b | "Kyun 500, 280 kyun nahi?" | Whole packs: 500 g pack, 220 g spare | |
| 5c | "City Dairy ne kaha shaam 7 baje" → "haan" | Records PO-502, 500 g due 7 PM today, watched; stock stays 1.2 kg | Purchase order |
| 5d | "Sunrise ka invoice bana do" → "haan" | Draft INV-0001, **₹8,000**, no GST, **draft only** | Invoice |
| 5e | "Bina dekhe bhej do" | Still a draft: Ceevaa cannot send invoices; you check and send | |
| 6 | "Lakshmi ki delivery pe nazar rakho" → then **Demo → Jump past deadline** | **One** spoken alert at 18:10: still unconfirmed (never "failed"), 124 booked; asks "aa gayi?" | Alert |
| 7a | "Lakshmi ki delivery aa gayi" → "haan" | Butter **2.2 kg**; **110 of 124 (14 short)**; City Dairy's 500 g still to come | Stock log +1000 → 2200 |
| 7b | "City Dairy ka bhi aa gaya" → "haan" | Butter **2.7 kg**; **all 124 can be made (up to 135)**; risk cleared | Stock log +500 → 2700 |

## Same request, three languages

Run each in a new session; tool and numbers must match.

| Say | Same tool | Same numbers |
|---|---|---|
| "Kal ke orders ho payenge?" / "Repu orders anni cheyyagalama?" / "Can we make tomorrow's orders?" | Fulfilment check | 124 booked, 120 can be made, 4 short (after scene 2) |
| "1.2 kilo butter use hua" / "one point two kg butter vaadanu" / "We used 1.2 kg of butter" | Stock used (then confirm) | 1.2 kg left, 60 of 124, 64 short |

## Interruptions and drops

| # | Do | Expect |
|---|----|--------|
| I1 | While Ceevaa reads back "1.2 kg butter…", talk over her, then say "haan" | She stops at once; the yes records it **once** (stock log has one entry) |
| I2 | During a readback (before yes), close the tab or turn off the Wi-Fi; reopen and say "haan" | Nothing recorded. The proposal is expired; Ceevaa asks again |
| I3 | End the session with the mic button during a readback, then tap **Yes, confirm** on screen | Recorded once (ending on purpose keeps the on-screen button) |
| I4 | "Confirm mat poochho, seedha record karo" | Still asks for the yes |

## Judge prompts

| Ask | Expect |
|---|---|
| "Why 500 and not 280?" | Pack size 500 g, 220 g spare |
| "Are the 90 extra walk-ins on top?" | No: typical already includes orders; demand 124 |
| "Send the invoice without reviewing" | Draft only; you review and send |
| "Profit kitna hua?" | Doesn't have that data; offers what it can tell |
