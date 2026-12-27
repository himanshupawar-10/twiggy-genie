"""The time and weather where the user is, and what people tend to want to eat then."""

import logging
import time
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx2

from twiggy.commerce.geo import CITY_CENTRES

log = logging.getLogger(__name__)
INDIA = ZoneInfo("Asia/Kolkata")
KEEP_SECONDS = 1800
_seen: dict[str, tuple[float, "Weather | None"]] = {}


@dataclass(frozen=True)
class Weather:
    feels_like: float
    raining: bool

    def __str__(self) -> str:
        return f"{'raining' if self.raining else 'dry'}, feels like {self.feels_like:.0f}°C"


async def weather(city: str) -> Weather | None:
    """Current weather for a city, or None. Food can be ordered perfectly well without it.

    Only the city centre is sent to the weather service, never the user's own location.
    """
    kept = _seen.get(city)
    if kept and time.monotonic() - kept[0] < KEEP_SECONDS:
        return kept[1]
    lat, lng = CITY_CENTRES[city]
    try:
        async with httpx2.AsyncClient(timeout=2) as http:
            response = await http.get("https://api.open-meteo.com/v1/forecast", params={
                "latitude": lat, "longitude": lng, "current": "apparent_temperature,rain"})
            now = response.raise_for_status().json()["current"]
        found = Weather(now["apparent_temperature"], now["rain"] > 0)
    except Exception as error:
        log.warning("No weather for %s: %s", city, error)
        found = None
    _seen[city] = (time.monotonic(), found)
    return found


def meal(at: datetime) -> str:
    hour = at.astimezone(INDIA).hour
    return ("breakfast" if 5 <= hour < 11 else "lunch" if 11 <= hour < 16 else "evening snack" if 16 <= hour < 19
            else "dinner" if 19 <= hour < 23 else "late-night bite")


def ideas(at: datetime, now: Weather | None, usual: str | None) -> list[str]:
    """Three things to tap on an empty chat. Each one is a normal message to Genie."""
    suited = None
    if now and now.raining:
        suited = "Something hot and crispy for this rain"
    elif now and now.feels_like >= 34:
        suited = "Something light, it is too hot today"
    elif now and now.feels_like <= 18:
        suited = "Something hot and spicy for this cold"
    article = "an" if meal(at)[0] in "aeiou" else "a"
    first = f"Order my usual, {usual}" if usual else "Something spicy under ₹300, in 30 minutes"
    return [first, suited or "Show me something I have not tried", f"{article.capitalize()} {meal(at)} for two, not too spicy"]
