"""Turning a recording into text with a speech model that knows our menu.

Optional. Without a speech model the website uses the browser's own, which often mishears Indian accents and dish names.
"""

from functools import lru_cache

import httpx2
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


async def transcribe(audio: bytes, kind: str) -> str:
    async with httpx2.AsyncClient(timeout=20) as http:
        response = await http.post(
            settings().azure_transcribe_url, headers={"api-key": settings().azure_transcribe_key},
            files={"file": (f"speech.{ENDINGS[kind]}", audio, kind)},
            data={"languages[]": ["en", "hi"], "keywords[]": [*dish_names(), *ORDER_WORDS]})
    return response.raise_for_status().json()["text"].strip()
