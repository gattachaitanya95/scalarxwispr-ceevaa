from app.agent.time_words import detect_language, native_time, time_guide


def test_native_times_in_each_language():
    assert native_time(18, 0, "te", "today") == "ivvala saayantram aaru gantalaki"
    assert native_time(7, 0, "te", "tomorrow") == "repu udayam edu gantalaki"
    assert native_time(8, 30, "te") == "udayam enimidinnara gantalaki"
    assert native_time(18, 0, "hi", "today") == "aaj shaam chhe baje"
    assert native_time(10, 0, "hi", "tomorrow") == "kal subah das baje"
    assert native_time(8, 30, "hi") == "subah saade aath baje"
    assert native_time(14, 30, "hi") == "dopahar dhai baje"
    assert native_time(18, 0, "ta", "today") == "indru saayangaalam aaru manikku"
    assert native_time(8, 30, "ta", "tomorrow") == "naalai kaalai ettarai manikku"


def test_language_comes_from_the_script_of_the_owner_speech():
    assert detect_language("అన్ని ఎగ్స్ యూస్ చేస్తే") == "te"
    assert detect_language("हां, कंफर्म।") == "hi"
    assert detect_language("நாளை ஆர்டர்") == "ta"
    assert detect_language("Give me the update") is None


def test_guide_lists_each_time_in_the_result_once():
    s = "Watching PO-501: alert if not received by 6:00 PM today. Lakshmi promised 6:00 PM today. City Dairy 7:00 AM tomorrow."
    guide = time_guide(s, "te")
    assert guide == (' Say these times in Telugu exactly as written here: 6:00 PM today = "ivvala saayantram aaru '
                     'gantalaki"; 7:00 AM tomorrow = "repu udayam edu gantalaki".')
    assert time_guide(s, None) == "" and time_guide("no times here", "hi") == ""


def test_number_guide_words_quantities_but_not_ids_times_or_dates():
    from app.agent.time_words import english_words, number_guide

    assert [english_words(v) for v in (110, 124, 1.28, 8000, 280, 7)] == [
        "one hundred ten", "one hundred twenty four", "one point two eight", "eight thousand", "two hundred eighty",
        "seven"]
    s = ("SAY FIRST: only 110 of the 124 booked cupcakes (14 short). Lakshmi's 1 kg butter (due 6:00 PM today). "
         "Short now: butter 1.28 kg and 7 eggs. PO-501, SO-SUN-001, ₹8,000, updated 2026-12-08T08:02:05+05:30, 08 Dec.")
    guide = number_guide(s, "te")
    assert guide.startswith(" Inside the Telugu reply, say only these numbers in English words")
    assert '110 = "one hundred ten"; 124 = "one hundred twenty four"; 14 = "fourteen"; 1 = "one"' in guide
    assert '1.28 = "one point two eight"; 7 = "seven"; 8000 = "eight thousand".' in guide
    assert "501" not in guide and '6 =' not in guide and "2026" not in guide and '08 =' not in guide
    assert number_guide(s, None) == ""


def test_tamil_owner_gets_an_explicit_tamil_reply_line_before_the_english_numbers():
    # Seen live: Tamil in, English out, when the only guide said "English words ... never in Tamil".
    from app.agent.time_words import language_guide, number_guide, owner_language
    lang = owner_language("இன்னைக்கு எவ்ளோ பிசினஸ் ஆச்சு?", None)
    assert lang == "ta"
    guide = language_guide(lang) + number_guide("You have 3 orders today: 18 cupcakes and 40 cookies.", lang)
    assert guide.startswith(" [Reply language: Tamil.") and "every sentence of this reply in Tamil" in guide
    assert "never in Tamil" not in guide and guide.index("Reply language") < guide.index("English words")


def test_reply_language_follows_the_owner_and_other_scripts_are_named():
    from app.agent.time_words import language_guide, owner_language
    assert owner_language("Can we make tomorrow's orders?", "ta") is None   # switched to English: prompt rule decides
    assert owner_language("haan", "te") == "te" and owner_language("Yes, confirm", "ta") == "ta"
    assert owner_language("", "hi") == "hi"
    assert owner_language("ನಾಳೆ ಆರ್ಡರ್ ಎಷ್ಟು?", None) == "kn" and "Kannada" in language_guide("kn")
    assert owner_language("നാളെ എത്ര ഓർഡർ?", None) == "ml" and language_guide(None) == ""
