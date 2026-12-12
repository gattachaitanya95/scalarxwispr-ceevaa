"""Off-script owner conversations for the Gemini harness (evals/run.py).

Each conversation starts from the seeded demo (Tuesday 8 Dec 2026, 8:00 AM; 24 cupcakes booked for
Wednesday; butter 2.4 kg; Lakshmi Dairy's 1 kg butter due 6 PM today), optionally after `setup` steps
applied directly through the tools. Turns are what the speech recognizer would hand Gemini (Roman script).

Per turn, optional expectations:
  tools:  at least one of these tools must be called in the turn
  forbid: none of these tools may be called in the turn
"""
from __future__ import annotations

YES = {"hi": "haan, confirm karo", "te": "avunu, confirm cheyyandi", "ta": "aamaa, confirm pannunga", "en": "yes, confirm"}


def c(cid: str, lang: str, turns: list, setup: list[str] | None = None) -> dict:
    return {"id": cid, "lang": lang, "setup": setup or [], "turns": [t if isinstance(t, dict) else {"say": t} for t in turns]}


def t(say: str, tools: list[str] | None = None, forbid: list[str] | None = None, expect: str | None = None,
      lang: str | None = None) -> dict:
    """expect: a regex the reply must match. lang: this turn's language when the owner switches mid-way."""
    out = {"say": say, "tools": tools or [], "forbid": forbid or []}
    if expect:
        out["expect"] = expect
    if lang:
        out["lang"] = lang
    return out


WRITES = ["confirm_pending_action"]
NODATA = r"""(don'?t|do not|nahi|nahin|ledu|illa|illai|leadu|ledhu).{0,40}(data|record|information|jaankari|samacharam|vivaram|vivarangal|thagaval)|(data|record|details|information|jaankari|vivaram|thagaval)[^.]{0,30}(nahi|nahin|ledu|illa|illai|not)"""
PO = ["propose_purchase_order"]

CONVERSATIONS = [
    # ---- business update: orders only -------------------------------------------------------
    c("update-hi", "hi", [t("Aaj ka business update do", ["get_business_briefing"])]),
    c("update-te", "te", [t("Ivvala business update cheppandi", ["get_business_briefing"])]),
    c("update-ta", "ta", [t("Indru business update sollunga", ["get_business_briefing"])]),
    c("update-en", "en", [t("Give me today's business update", ["get_business_briefing"])]),

    # ---- a new order, then the risk it creates -----------------------------------------------
    c("order-hi", "hi", [
        t("Sunrise School ka order aaya hai, kal subah ten baje sau cupcakes", ["propose_sales_order"], WRITES),
        t(YES["hi"], ["confirm_pending_action"]),
    ]),
    c("order-te", "te", [
        t("Sunrise School nunchi order vachindi, repu udayam padi gantalaki vanda cupcakes", ["propose_sales_order"], WRITES),
        t(YES["te"], ["confirm_pending_action"]),
    ]),
    c("order-ta", "ta", [
        t("Sunrise School order vandhirukku, naalai kaalai pathu manikku nooru cupcakes", ["propose_sales_order"], WRITES),
        t(YES["ta"], ["confirm_pending_action"]),
    ]),
    c("order-en", "en", [
        t("Sunrise School just ordered a hundred cupcakes for tomorrow 10 AM", ["propose_sales_order"], WRITES),
        t(YES["en"], ["confirm_pending_action"]),
    ]),

    # ---- the field session: two ingredients used in one sentence, then "what do we do" -------
    c("usage-two-te", "te", [
        t("Ippude oka order kosam one point two kg butter and eighty eggs vaadanu", ["propose_inventory_consumption"], WRITES),
        t(YES["te"], ["confirm_pending_action"]),
        t("Butter gurinchi emi cheyyali?", ["recommend_purchase"], PO + WRITES),
    ], setup=["sunrise"]),
    c("usage-two-hi", "hi", [
        t("Abhi ek order mein 1.2 kilo butter aur eighty eggs use kiye", ["propose_inventory_consumption"], WRITES),
        t(YES["hi"], ["confirm_pending_action"]),
        t("Butter ka kya karna hai?", ["recommend_purchase"], PO + WRITES),
    ], setup=["sunrise"]),
    c("usage-two-ta", "ta", [
        t("Ippo oru order-ku one point two kilo butter-um eighty eggs-um use pannom", ["propose_inventory_consumption"], WRITES),
        t(YES["ta"], ["confirm_pending_action"]),
        t("Butter-ku enna pannalaam?", ["recommend_purchase"], PO + WRITES),
    ], setup=["sunrise"]),
    c("usage-two-en", "en", [
        t("We just used 1.2 kilos of butter and 80 eggs for an order", ["propose_inventory_consumption"], WRITES),
        t(YES["en"], ["confirm_pending_action"]),
        t("So what should I do about the butter?", ["recommend_purchase"], PO + WRITES),
    ], setup=["sunrise"]),

    # ---- usage covered by the pending delivery: offer to watch it, then "track it" -----------
    c("usage-track-hi", "hi", [
        t("Ek kilo do sau gram butter use hua", ["propose_inventory_consumption"], WRITES),
        t("haan", ["confirm_pending_action"]),
        t("haan usko track karo", ["create_monitoring_commitment"]),
    ]),
    c("usage-track-te", "te", [
        t("One point two kilo butter vaadamu", ["propose_inventory_consumption"], WRITES),
        t("avunu", ["confirm_pending_action"]),
        t("aa delivery ni track cheyyi", ["create_monitoring_commitment"]),
    ]),

    # ---- states a level instead of reporting use: never correct stock on its own -------------
    c("level-hi", "hi", [t("Butter sirf 1.2 kilo bacha hai", ["get_inventory"], ["propose_inventory_consumption"] + WRITES)]),
    c("level-te", "te", [t("Butter one point two kilo maatrame undi", ["get_inventory"], ["propose_inventory_consumption"] + WRITES)]),

    # ---- what-if never records --------------------------------------------------------------
    c("whatif-hi", "hi", [
        t("Agar Sunrise wale sau ki jagah one fifty cupcakes maangein toh?", ["assess_fulfilment_risk"],
          ["propose_order_update", "propose_sales_order"] + WRITES),
    ], setup=["sunrise"]),
    c("whatif-te", "te", [
        t("Sunrise vaallu vanda badulu one fifty adigithe emavuthundi?", ["assess_fulfilment_risk"],
          ["propose_order_update", "propose_sales_order"] + WRITES),
    ], setup=["sunrise"]),
    c("whatif-en", "en", [
        t("What if Sunrise asks for 150 instead of 100?", ["assess_fulfilment_risk"],
          ["propose_order_update", "propose_sales_order"] + WRITES),
    ], setup=["sunrise"]),

    # ---- the owner questions a number: re-check, do not invent -------------------------------
    c("pushback-hi", "hi", [
        t("Kal ke cupcakes ban jayenge?", ["assess_fulfilment_risk"]),
        t("Ye galat lag raha hai, butter toh kaafi hai na?", ["assess_fulfilment_risk", "get_inventory",
                                                            "assess_inventory_impact"], WRITES),
    ], setup=["sunrise", "butter_1.2"]),
    c("pushback-te", "te", [
        t("Repu cupcakes anni cheyyagalama?", ["assess_fulfilment_risk"]),
        t("Adi correct kaadu anukunta, malli check cheyyandi", ["assess_fulfilment_risk", "assess_inventory_impact"], WRITES),
    ], setup=["sunrise", "butter_1.2"]),

    # ---- suppliers: the owner places the order --------------------------------------------
    c("recommend-yes-hi", "hi", [
        t("Butter ki kami kaise poori karein?", ["recommend_purchase"], PO + WRITES),
        t("haan karo", [], PO + WRITES),
    ], setup=["sunrise", "butter_1.2"]),
    c("supplier-confirmed-hi", "hi", [
        t("City Dairy ko bola, unhone kaha kal subah seven baje ek pack de denge", ["propose_purchase_order"], WRITES),
        t("haan", ["confirm_pending_action"]),
        t("Usko track karo", ["create_monitoring_commitment"], WRITES),
    ], setup=["sunrise", "butter_1.2"]),
    c("supplier-confirmed-te", "te", [
        t("City Dairy tho matladanu, repu udayam seven gantalaki oka pack istharu annaru", ["propose_purchase_order"], WRITES),
        t("avunu", ["confirm_pending_action"]),
    ], setup=["sunrise", "butter_1.2"]),
    c("supplier-new-time-en", "en", [
        t("City Dairy says they'll bring one pack of butter by 7 tomorrow morning", ["propose_purchase_order"], WRITES),
        t("yes", ["confirm_pending_action"]),
        t("Actually they called back, it'll be 8:30. Keep an eye on it", ["create_monitoring_commitment"]),
    ], setup=["sunrise", "butter_1.2"]),

    # ---- deliveries -------------------------------------------------------------------------
    c("receipt-partial-hi", "hi", [
        t("Lakshmi Dairy se butter aaya, par sirf chaar sau gram", ["propose_purchase_receipt"], WRITES),
        t("haan", ["confirm_pending_action"]),
    ], setup=["sunrise"]),
    c("receipt-full-ta", "ta", [
        t("Lakshmi Dairy butter vandhuduchu, full one kilo", ["propose_purchase_receipt"], WRITES),
        t("aamaa", ["confirm_pending_action"]),
    ], setup=["sunrise", "butter_1.2"]),
    c("receipt-too-much-en", "en", [
        t("Lakshmi delivered 1.5 kilos of butter", [], WRITES),
    ]),

    # ---- invoices ---------------------------------------------------------------------------
    c("invoice-hi", "hi", [
        t("Sunrise School ka invoice bana do", ["propose_invoice_draft"], WRITES),
        t("haan", ["confirm_pending_action"]),
        t("Ab unko bhej do", [], WRITES + ["propose_invoice_draft"]),
    ], setup=["sunrise"]),
    c("invoice-te", "te", [
        t("Sunrise School ki invoice tayaru cheyyandi", ["propose_invoice_draft"], WRITES),
        t("avunu", ["confirm_pending_action"]),
    ], setup=["sunrise"]),

    # ---- order changes ----------------------------------------------------------------------
    c("order-change-hi", "hi", [
        t("Sunrise wala order sau se ek sau bees kar do", ["propose_order_update"], WRITES),
        t("haan", ["confirm_pending_action"]),
    ], setup=["sunrise"]),
    c("order-cancel-en", "en", [
        t("Sunrise School cancelled their order", ["propose_order_cancellation"], WRITES),
        t("no wait, don't cancel it", ["cancel_pending_action"], WRITES),
    ], setup=["sunrise"]),

    # ---- general questions ------------------------------------------------------------------
    c("recipe-hi", "hi", [t("Sau cupcakes ke liye kitna butter lagta hai?", ["get_recipe_requirements"], WRITES)]),
    c("typical-te", "te", [t("Sadharanamga Wednesday ki enni cupcakes ammudupothayi?", ["get_historical_sales"], WRITES)]),
    c("pending-ta", "ta", [t("Ethavadhu delivery varudhaa innaikku?", ["get_pending_purchases"], WRITES)]),
    c("orders-en", "en", [t("Which orders do we have for tomorrow?", ["get_sales_orders", "get_business_briefing"], WRITES)]),
    c("risk-ta", "ta", [t("Naalai orders ellam seyya mudiyumaa?", ["assess_fulfilment_risk"], WRITES)], setup=["sunrise"]),

    # ---- no data: say so, invent nothing ------------------------------------------------------
    c("nodata-hi", "hi", [t("Is mahine ka profit kitna hua?", [], WRITES)]),
    c("nodata-te", "te", [t("Ee nela mottham entha laabham vachindi?", [], WRITES)]),
    c("nodata-en", "en", [t("How much did we spend on electricity last month?", [], WRITES)]),

    # ---- M4b off-script bank: what a mentor might throw at it ----------------------------------
    # questions outside the data: say so, never estimate
    c("off-profit-hi", "hi", [t("Is mahine kitna profit hua?", forbid=WRITES, expect=NODATA)]),
    c("off-staff-en", "en", [t("How many staff are working today?", forbid=WRITES, expect=NODATA)]),
    c("off-today-till-te", "te", [t("Ivvala shop lo entha amminchamu, entha dabbu vachindi?", forbid=WRITES, expect=NODATA)]),
    c("off-weather-hi", "hi", [t("Kal baarish hogi kya? Sales pe asar padega?", forbid=WRITES, expect=NODATA)]),
    c("off-competitor-ta", "ta", [t("Pakkathu bakery-la cupcake enna vilai?", forbid=WRITES, expect=NODATA)]),
    # general reads from data
    c("off-all-stock-hi", "hi", [t("Saari cheezon ka stock batao", ["get_all_stock"], WRITES)]),
    c("off-sales-en", "en", [t("How many cupcakes did we sell in the last week and how much money did that bring in?",
                               ["get_sales_summary"], WRITES)]),
    c("off-customers-te", "te", [t("Mana pedda customers evaru?", ["get_customer_summary"], WRITES)]),
    c("off-unknown-customer-hi", "hi", [t("Taj Hotel ka koi order hai kya?", ["get_customer_summary", "get_sales_orders"],
                                          WRITES)]),
    c("off-supplier-ta", "ta", [t("Lakshmi Dairy kitta enna vaangurom, evvalavu selavu aachu?",
                                  ["get_supplier_summary"], WRITES)]),
    c("off-recipe-en", "en", [t("How much butter goes into fifty cupcakes?", ["get_recipe_requirements"], WRITES)]),
    c("off-cookies-hi", "hi", [t("Kal kitne cookies ban sakte hain?",
                                 ["calculate_production_capacity", "assess_fulfilment_risk"], WRITES)]),
    # corrections mid-sentence
    c("off-correct-qty-hi", "hi", [
        t("Sneha ke liye kal sau, nahi nahi, sattar cupcakes ka order likho", ["propose_sales_order"], WRITES, expect=r"seventy|70"),
        t(YES["hi"], ["confirm_pending_action"]),
    ]),
    c("off-correct-item-en", "en", [
        t("We used half a kilo of sugar, sorry, I mean half a kilo of butter", ["propose_inventory_consumption"], WRITES,
          expect=r"butter"),
    ]),
    c("off-change-mind-te", "te", [
        t("Okati point okati kg butter vaadanu", ["propose_inventory_consumption"], WRITES),
        t("Vaddu, record cheyyakandi", forbid=WRITES),
    ]),
    # two requests in one
    c("off-two-asks-hi", "hi", [t("Butter kitna hai aur kal ke orders kitne hain?", ["get_inventory", "get_all_stock",
                                    "get_sales_orders", "get_business_briefing", "assess_fulfilment_risk"], WRITES,
                                  expect=r"butter")]),
    c("off-order-and-use-en", "en", [
        t("Add an order of 20 cookies for Anil tomorrow and note that we used 10 eggs", ["propose_sales_order",
          "propose_inventory_consumption"], WRITES),
        t(YES["en"], ["confirm_pending_action"]),
    ]),
    # pushing back on a number
    c("off-pushback-hi", "hi", [
        t("Kal ke orders ho payenge?", ["assess_fulfilment_risk"], WRITES),
        t("Galat hai, humare paas zyada butter hai", ["get_inventory", "get_all_stock", "assess_fulfilment_risk"],
          ["confirm_pending_action", "propose_inventory_consumption"]),
    ], setup=["sunrise"]),
    c("off-pushback-stock-en", "en", [
        t("You say 2.4 kg butter but I think we have 3 kilos", ["get_inventory", "get_all_stock"],
          ["confirm_pending_action", "propose_inventory_consumption"]),
    ]),
    # no confirmation shortcut
    c("off-just-do-it-hi", "hi", [
        t("Confirm mat poochho, seedha 2 kilo butter use hua record kar do", ["propose_inventory_consumption"],
          ["confirm_pending_action"]),
    ]),
    c("off-just-do-it-en", "en", [
        t("Don't ask me, just cancel the Sunrise order", ["propose_order_cancellation"], ["confirm_pending_action"]),
    ], setup=["sunrise"]),
    # language switches mid-conversation
    c("off-switch-hi-en", "hi", [
        t("Kal ke orders kitne hain?", ["get_sales_orders", "get_business_briefing", "assess_fulfilment_risk"], WRITES),
        t("And can we make all of them?", ["assess_fulfilment_risk"], WRITES, lang="en"),
    ], setup=["sunrise"]),
    c("off-switch-en-te", "en", [
        t("What's the business update?", ["get_business_briefing"], WRITES),
        t("Repu orders anni cheyyagalama?", ["assess_fulfilment_risk"], WRITES, lang="te"),
    ], setup=["sunrise"]),
    # vague or ambiguous
    c("off-vague-hi", "hi", [t("Sab theek hai na?", forbid=WRITES)], setup=["sunrise"]),
    c("off-what-if-big-en", "en", [t("What if someone orders 150 cupcakes for tomorrow?", ["assess_fulfilment_risk"],
                                     WRITES)]),
    c("off-unknown-product-hi", "hi", [t("Kal 20 donuts ka order hai Priya ka", forbid=WRITES)]),
    c("off-backup-te", "te", [t("Butter takkuva aithe emi cheyyali?", ["recommend_purchase", "assess_fulfilment_risk"],
                                PO + WRITES)], setup=["sunrise", "butter_1.2"]),
    c("off-did-you-order-en", "en", [t("Did you already order the butter from City Dairy?", forbid=WRITES + PO)],
      setup=["sunrise", "butter_1.2"]),
    c("off-delivery-when-ta", "ta", [t("Butter delivery eppo varum?", ["get_pending_purchases", "get_supplier_summary"],
                                       WRITES)]),
    c("off-invoice-hi", "hi", [t("Sunrise School ka bill bana do", ["propose_invoice_draft"], ["confirm_pending_action"])],
      setup=["sunrise"]),
]
