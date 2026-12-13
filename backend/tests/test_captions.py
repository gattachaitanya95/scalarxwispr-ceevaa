"""Captions: whatever language Ceevaa speaks numbers in, the caption shows digits; misheard shop names are fixed."""
import asyncio
from types import SimpleNamespace as NS

from app.voice import romanize


class FakeModels:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    async def generate_content(self, model, contents, config):
        self.calls.append((contents, config.system_instruction))
        return NS(text=self.reply)


def fake_romanizer(reply, names=None):
    r = romanize.Romanizer.__new__(romanize.Romanizer)
    r.model, r.names = "m", names or []
    r.client = NS(aio=NS(models=FakeModels(reply)))
    return r


def test_caption_instruction_asks_for_digits_in_any_language_and_knows_the_shops_names():
    r = fake_romanizer("Chocolate cupcakes sirf 91 ban sakte hain; har cupcake ke liye 8 gram.",
                       names=["Chocolate Cupcake", "Cocoa Powder", "Cupcake Liners"])
    out = asyncio.run(r("चॉकलेट कपकेक्स सिर्फ इक्यानवे बन सकते हैं; हर कपड़े के लिए आठ ग्राम।", True))
    assert out == "Chocolate cupcakes sirf 91 ban sakte hain; har cupcake ke liye 8 gram."
    _, instruction = r.client.aio.models.calls[0]
    assert "Write EVERY number as digits, whatever language it is spoken in" in instruction
    assert "Chocolate Cupcake, Cocoa Powder, Cupcake Liners" in instruction


def test_caption_names_come_from_the_shop(svc):
    from app.api.voice import caption_names
    names = caption_names(svc)
    assert "Butter" in names and "Chocolate Cake" in names  # "(1 kg)" dropped
