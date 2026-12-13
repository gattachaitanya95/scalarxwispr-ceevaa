from app.agent.number_words import words_to_digits as digits
from app.agent.time_words import english_words


def test_spoken_amounts_show_as_digits_from_the_live_conversation():
    assert digits("butter three point seven eight seven kilo, eggs thirty one, walnuts eight hundred eighteen grams") \
        == "butter 3.787 kilo, eggs 31, walnuts 818 grams"
    assert digits("one hundred fifty walnut brownies mein se sirf sixty eight") == "150 walnut brownies mein se sirf 68"
    assert digits("one thousand five hundred grams chahiye") == "1500 grams chahiye"
    assert digits("Twenty-four cupcakes; one hundred and fifty grams") == "24 cupcakes; 150 grams"


def test_words_that_are_not_amounts_stay_words():
    assert digits("One thing: one of them is late.") == "One thing: one of them is late."
    assert digits("Bluebell ka order value 29,180 rupees hai") == "Bluebell ka order value 29,180 rupees hai"


def test_every_number_the_engine_asks_ceevaa_to_say_reads_back_as_the_same_digits():
    for n in (2, 13, 24, 60, 99, 100, 110, 124, 280, 818, 1500, 12750, 254385):
        assert digits(english_words(n)) == str(n)
    assert digits(english_words(1.2)) == "1.2" and digits(english_words(3.787)) == "3.787"


def test_weights_and_volumes_are_said_the_way_a_shop_says_them():
    from app.agent.time_words import natural_amounts
    assert natural_amounts("butter 4.126 kg; milk 1.355 litres; 13.945 litres") == \
        "butter 4 kilo 126 grams; milk 1 litre 355 ml; 13 litres 945 ml"
    assert natural_amounts("Each one needs 0.5 eggs; on hand 12.45 kg; 2 kg; 1.0 kg") == \
        "Each one needs half an egg; on hand 12 kilo 450 grams; 2 kg; 1 kilo"
    assert digits("four kilo one hundred twenty six grams") == "4 kilo 126 grams"  # the caption reads back
