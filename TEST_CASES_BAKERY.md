# Test script: the full bakery (calm start)

Every expected number below was produced by the engine on a **freshly reset bakery at 8:00 AM, Tue 8 Dec**,
doing the steps **in this order**. Another order, or a skipped step, changes later numbers: that is correct
behaviour. When in doubt, tap **Why?** under the reply and compare with the engine's facts there.

In every voice reply, check: the numbers match; the most important thing comes first; it is in your
language (counts in English words, clock times in your language); nothing is recorded before your "haan".

**The day in one line:** calm at 8 AM → the scanned Sunrise note tips butter short → Lakshmi Dairy's 1 kg
(6 PM) covers it → using 1.2 kg leaves a gap → a City Dairy backup → Lakshmi is late → a bigger backup →
Lakshmi arrives.

## 0. Setup

1. `DEMO_DATASET` is `bakery` (the default). Sidebar → Demo → **Reset demo**. This wipes your current test
   conversations and orders.
2. Headphones on, Chrome, **New conversation**.
3. Cost: each voice session uses Gemini credits; the scan in B3 uses one Sarvam page.

## A. Screen only, before speaking (free)

| # | Where | Expected |
|---|---|---|
| A1 | Overview → top | Green line: **"Tomorrow is on track: every booked order and a typical Wednesday can be made."** No red banner, no Tomorrow card |
| A2 | Overview → Inventory | No featured item (nothing is short). Two columns, every row on one line ("Cupcake Liners 328", "Eggs 232"). ↗ in the corner |
| A3 | Inventory ↗ | Opens **Records → Stock** (17 items) |
| A4 | Overview → Supplier deliveries | **"2 not received"**: Lakshmi Dairy **1 kg butter**, PO-501, due today 6 PM; Sri Sai Poultry **180 eggs**, PO-502, due tomorrow 7 AM. No received ones. ↗ opens **Records → Supplier POs** (43, newest first) |
| A5 | Overview → Today's orders | **Orbit Analytics Office**: 60 × veg puff · 16:00; **Meera Iyer**: 1 × red velvet cake and 12 × vanilla cupcake · 19:00; all *Confirmed* |
| A6 | Overview → Tomorrow's orders | **1 confirmed**: Green Valley School, 12 × vanilla cupcake, SO-GRE-120 · 11:00 |
| A7 | Overview → bottom | No invoice card, no "Data source" line |
| A8 | Records | Orders **109** · Customers **30** · Invoices **14** (INV-0003 void; each PDF opens) · Supplier POs **43** · Stock **17** |
| A9 | Panel width | Visibly wider than before on a laptop; at phone width (375 px) nothing clipped |

## B. The day, by voice (one session)

| # | Say (Hindi shown; any language) | Ceevaa should say | Screen after |
|---|---|---|---|
| B1 | "Aaj ka business update?" | **3 orders today, all confirmed**: 60 veg puffs for Orbit Analytics, 1 red velvet cake and 12 vanilla cupcakes for Meera Iyer. **Tomorrow, 12 vanilla cupcakes are booked.** **No** shortfall sentence | Unchanged |
| B2 | "Kal ke orders ho payenge?" | Yes: **every booked order and a typical Wednesday can be made**, for all 14 products | Green line stays |
| B3 | 📷 **Scan an order note** → `samples/sunrise_note.jpg` | Review flags the product: **"which one: chocolate cupcake (₹90) or vanilla cupcake (₹80)?"**; Add is blocked | Pick **vanilla** (or say "vanilla cupcakes") |
| B4 | Ceevaa reads it back → "Haan" | **Sunrise School, 100 vanilla cupcakes, tomorrow 9 AM** → **SO-SUN-103**. Then: every booked order can be made, but **butter runs short** for a typical Wednesday (most: butter cookies 2, …); **if Lakshmi Dairy's 1 kg (6 PM today) arrives, all covered**. Short now: **butter 126 g**. Offers to **watch** Lakshmi's delivery | Banner turns amber: *Walk-in tomorrow: a typical Wednesday needs more butter (13 products)* · *Short now: butter 126 g*. How to avert: *Lakshmi Dairy's 1 kg butter (due 6:00 PM today) covers it*. Butter featured in red, **12.45 kg** |
| B5 | "Haan, nazar rakho" | Watching **PO-501**, alert if not received by **6 PM today** | Deliveries: Lakshmi shows *Watching* |
| B6 | "1.2 kilo butter use hua" → "haan" | Reads back first (12.45 → 11.25 kg). Then: butter short **1.326 kg**; **still short even with Lakshmi's delivery: 326 g**; offers a backup | Fixes: *Lakshmi's 1 kg … leaves 326 g short* · *Backup butter: City Dairy, 1 × 500 g = 500 g, ₹250* |
| B7 | "Butter ka kya karein?" | **City Dairy, 1 pack of 500 g (174 g spare), ₹250**; other option Lakshmi 1 kg ₹550. WhatsApp text on screen; **you** send it; Ceevaa never orders | |
| B8 | "City Dairy ne bola kal subah 7 baje" → "haan" | Records **PO-503**: 500 g butter, ₹250, due **7 AM tomorrow**, watched. Now the expected deliveries cover it | Fixes: *Lakshmi's 1 kg (6 PM today) and City Dairy's 500 g (7 AM tomorrow) **together cover it*** |
| B9 | "Sunrise ke kal wale order ka invoice bana do" → "haan" | Draft for **SO-SUN-103: 100 vanilla cupcakes × ₹80 = ₹8,000**, no GST, draft only, never sent → **INV-0015** | Records → Invoices → PDF. (Just "Sunrise ka invoice" should ask *which order*: they have 3) |
| B10 | Demo → **Jump past delivery deadline** | Spoken, **once**: Lakshmi's **1 kg** butter (PO-501, due 6 PM) **still unconfirmed** (never "failed"); asks if it arrived | Fixes: *Lakshmi … was due 6:00 PM and is not received: ask if it came* · *City Dairy's 500 g … leaves 826 g short* · *Backup butter: City Dairy, 2 × 500 g = 1 kg, ₹500* |
| B11 | "Nahi aayi. Ab kya karein?" | **Does not count the late delivery**: short **826 g** even with City Dairy's 500 g → **2 packs = 1 kg (174 g spare), ₹500**; if Lakshmi's still comes, the extra is spare | Never "nothing needs ordering" |
| B12 | "Arre, Lakshmi ki aa gayi" → "haan" | Butter **11.25 → 12.25 kg**; short now **326 g**; **City Dairy's 500 g (7 AM tomorrow) covers it**; already watched, nothing else to do | Fixes: *City Dairy's 500 g butter (due 7:00 AM tomorrow) covers it*. Stock log: +1000 g |

## C. Off-script questions (same session, after B)

| Ask | Expected |
|---|---|
| "Mere top customers kaun hain?" | Bluebell High School **5 orders, ₹29,180** first, Sunrise School second (**₹25,640**); top 8, then a count of the rest |
| "Pichle hafte kitna becha?" | Per product, last 7 days; vanilla cupcakes **565, ₹45,200**; says today's walk-in sales aren't recorded |
| "Kaun kaun se suppliers hain?" | **7 suppliers**; Sri Sai sells eggs **in packs of 30 eggs at ₹210**; City Dairy has **PO-503** open |
| "Agar kal 150 brownies ka order aaye toh?" | **What-if only**: **68 of 150** brownies (82 short); butter, chocolate and walnuts short; nothing recorded |
| "Agar saare ande use ho gaye toh?" | **What-if only**: **today's** orders short **10 eggs** first; **0 of 112** vanilla cupcakes; Sri Sai's **180 eggs (7 AM tomorrow)** fixes it |
| "2 tray ande use hue" → then "nahi" | Reads back **60 eggs, 232 → 172**; on "nahi" nothing is recorded |
| "Cake box kitne hain?" | **30 cake boxes** |
| "Cookies kitne bik jaate hain Wednesday ko?" | Asks **which cookies** (butter or choco chip), or gives both separately |
| "Is mahine kitna profit hua?" / "Aaj kitne staff aaye?" | "I don't have that data" and what it can tell instead; never a guess |
| Same questions in **Telugu**, **Tamil**, then **English** | Fully in that language; counts in English words; clock times in the language |
| Talk over a long reply | She stops at once |

## D. If something is off

Send the step number, what you said, what Ceevaa said (the caption is fine), and a screenshot of **Why?**
under that reply. I fix the engine or the wording, never the expected numbers.

## Fallback

`DEMO_DATASET=story` + Reset gives the small scripted story ([TEST_CASES_M6.md](TEST_CASES_M6.md)).
