"""Turning a recording into text with a speech model that knows our menu.

Optional. Without a speech model the website uses the browser's own, which often mishears Indian accents and dish names.
"""

from functools import lru_cache

import httpx2
from anyio.to_thread import run_sync
from sqlalchemy import select

from twiggy.commerce.models import Dish
from twiggy.config import settings
from twiggy.db import transaction

MAX_BYTES = 1_500_000  # far more than the 30 seconds the website records
ENDINGS = {"audio/webm": "webm", "audio/mp4": "mp4", "audio/ogg": "ogg", "audio/wav": "wav"}
ORDER_WORDS = ["Genie", "Twiggy", "Jain", "teekha", "kam teekha", "meetha", "kuch bhi", "order karo", "theek hai",
               "rupees", "status", "cancel"]


def available() -> bool:
    return bool(settings().azure_transcribe_url and settings().azure_transcribe_key)


@lru_cache
def dish_names() -> list[str]:
    with transaction() as db:
        return sorted({name.split(" (")[0] for name in db.scalars(select(Dish.name).distinct())})


class HearingFailed(Exception):
    """Says what went wrong without the model's address, so that never reaches a log or a user."""


async def transcribe(audio: bytes, kind: str) -> str:
    words = await run_sync(dish_names)
    try:
        async with httpx2.AsyncClient(timeout=20) as http:
            response = await http.post(
                settings().azure_transcribe_url, headers={"api-key": settings().azure_transcribe_key},
                files={"file": (f"speech.{ENDINGS[kind]}", audio, kind)},
                data={"languages[]": ["en", "hi"], "keywords[]": [*words, *ORDER_WORDS]})
    except httpx2.HTTPError as error:
        raise HearingFailed(f"The speech model could not be reached: {type(error).__name__}") from None
    if response.status_code != 200:
        raise HearingFailed(f"The speech model answered {response.status_code}")
    return response.json()["text"].strip()
