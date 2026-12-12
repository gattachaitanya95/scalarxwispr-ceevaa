# M5: scanned order notes, test cases

**Your data now:** tomorrow has 24 cupcakes booked (Sneha 12 + Green Valley 12); your Sunrise order is cancelled.
One real scan is waiting: `DOC-FD3051F3` (Sunrise School, 100 cupcakes, Wednesday 9 AM).
The photo used below is the real note: `D:\Wispr_Hackathon_milestones\spikes\sunrise_note.jpg`.

Automated: backend 250 and frontend 43 tests pass. Sarvam is mocked in those. The cases below are manual.

**Costs:** each upload uses one Sarvam page. In key mode a finished scan opens a Gemini voice session.

## A. Scan and read (Sarvam)

| # | Do | Expect |
|---|----|--------|
| A1 | Tap **📷 Scan an order note** → **Take photo / upload** → pick the note | "Uploading…", then "Reading the note with Sarvam Document AI…" (about 10–15 s) |
| A2 | When it finishes | Photo on the left with boxes around the text. Fields: Sunrise School / cupcakes / 100 / Wednesday / 9 AM, each with a % (≈98–99%). No red fields, no "sample" banner |
| A3 | Same at phone width (375 px) | Photo above the fields, nothing cut off |

## B. Confirm by voice (the main gate)

| # | Do | Expect |
|---|----|--------|
| B1 | Upload the note with no voice session open | A session opens by itself. Ceevaa reads it back in Hindi: Sunrise School, one hundred cupcakes, kal subah nau baje, "add kar doon?" |
| B2 | Say "haan" | Ceevaa reads back what will be recorded and asks once more (propose → confirm) |
| B3 | Say "haan, confirm" | Order added (SO-SUN-…). Ceevaa says the risk: 124 booked, only 120 can be made (4 short), Lakshmi's 1 kg fixes it |
| B4 | Overview / "kal ke orders?" | 124 cupcakes booked tomorrow, Sunrise from the note at 9 AM |
| B5 | Upload during an open session, speaking Telugu | Read back in Telugu, times native ("repu udayam tommidi gantalaki") |
| B6 | Instead of uploading, say "scan wala order add karo" (the waiting DOC-FD3051F3) | Ceevaa finds the note, reads it back, adds it on yes |

## C. Corrections and blocked fields

| # | Do | Expect |
|---|----|--------|
| C1 | Write a note with no day on it, photograph, upload | "Day" is red ("missing"). Ceevaa asks which day before adding |
| C2 | Answer "kal" | Day filled, order proposed, added on yes |
| C3 | Note with a smudged or unclear quantity | Quantity red with "low confidence (N%)". **Add this order** refuses until you change it |
| C4 | Correct it by voice: "sau hai, 100" | Added with 100 |
| C5 | Note for "20 donuts" | Product red ("not a product we make"). Nothing added |
| C6 | Note dated a past day | Day red ("date is in the past") |
| C7 | Edit a field on screen, tap **Add this order** → **Yes, add** | Added with your edited value |

## D. Duplicates and repeats

| # | Do | Expect |
|---|----|--------|
| D1 | After B3, upload the **same file** again | "This exact photo was already added as SO-SUN-…". No new Sarvam call, no new order |
| D2 | Take a **new photo** of the same note | Orange "Looks like a duplicate of order SO-SUN-…". Ceevaa asks if it's a repeat |
| D3 | Say "nahi, same hai" | Nothing added; still 124 |
| D4 | After an import, ask to change the product on that note to cookies | "Already imported as order SO-SUN-…; change that order instead". No second order |

## E. Reject, failures and the labelled fallback

| # | Do | Expect |
|---|----|--------|
| E1 | Upload, then tap **Reject** | "Rejected: this note will not be added." Saying "add karo" afterwards adds nothing |
| E2 | Upload a .txt or other non-image file | "Upload a photo (JPEG, PNG, WebP) or a PDF of the order note" |
| E3 | Upload a PDF of a note | Read like a photo; an "Open the PDF" link instead of the preview |
| E4 | Empty `SARVAM_API_KEY` in `.env`, run `docker compose up -d backend`, upload | Orange banner "Sample extraction — Sarvam unavailable (Sarvam is not configured)". No % shown. Ceevaa says these are sample values. `/api/health` shows `"provider": "sample_extraction"` |
| E5 | Put the key back and restart | `/api/health` shows `"provider": "sarvam_document_ai"` |
| E6 | Turn the Wi-Fi off, then upload | Falls back to the labelled sample with "Sarvam failed: …". Nothing claims OCR ran |

## F. Without a voice session (tap path)

| # | Do | Expect |
|---|----|--------|
| F1 | Block the microphone in the browser, upload | No session opens. The card shows **Add this order** / **Reject** |
| F2 | **Add this order** → readback → **No** | Nothing recorded |
| F3 | **Add this order** → **Yes, add** | "Added as order SO-…", and the Overview updates |
