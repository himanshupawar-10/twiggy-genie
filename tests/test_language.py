import pytest

from twiggy.genie.language import of, to_answer_in


@pytest.mark.parametrize("text,expected", [
    ("something nice", "English"), ("order 10 paneer biryanis for the office", "English"), ("a dessert under 150", "English"),
    ("chinese food, I am allergic to soy", "English"), ("bhai kuch teekha khana hai", "Hinglish (Hindi in English letters)"),
    ("haan", "Hinglish (Hindi in English letters)"), ("मुझे डोसा चाहिए", "Hindi, in Devanagari script"), ("ok", None)])
def test_language_of_a_message(text, expected):
    assert of(text) == expected


def test_a_short_answer_keeps_the_language():
    assert to_answer_in(["bhai kuch teekha khana hai", "ok"]).startswith("Hinglish")
    assert to_answer_in(["kuch bhi chalega yaar", "actually get me a masala dosa"]) == "English"
