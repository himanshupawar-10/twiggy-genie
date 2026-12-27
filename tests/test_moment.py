from datetime import datetime

import pytest

from twiggy.genie.moment import INDIA, Weather, ideas, meal


@pytest.mark.parametrize("hour,expected", [(8, "breakfast"), (13, "lunch"), (17, "evening snack"), (21, "dinner"),
                                           (1, "late-night bite")])
def test_meal_follows_indian_time(hour, expected):
    assert meal(datetime(2026, 12, 27, hour, tzinfo=INDIA)) == expected


@pytest.mark.parametrize("now,word", [(Weather(25, True), "rain"), (Weather(38, False), "light"),
                                      (Weather(12, False), "cold"), (Weather(26, False), "not tried"), (None, "not tried")])
def test_ideas_suit_the_weather(now, word):
    lunch = datetime(2026, 12, 27, 13, tzinfo=INDIA)
    assert word in ideas(lunch, now, None)[1]
    assert ideas(lunch, now, "Masala Dosa")[0] == "Order my usual, Masala Dosa"
