"""Genie's web API. Answers are streamed as server-sent events."""

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Annotated

from anyio.to_thread import run_sync
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from twiggy.commerce import service
from twiggy.commerce.api import UserId, sse
from twiggy.commerce.models import now
from twiggy.db import transaction
from twiggy.genie import hearing, moment, store
from twiggy.genie.agent import run_turn
from twiggy.genie.llm import default_llm

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/genie")
_running: set[asyncio.Task] = set()  # keeps background tasks from being garbage collected


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    spoken: bool = False
    # What else the browser thought it might have heard.
    maybe: list[Annotated[str, Field(max_length=300)]] = Field(default=[], max_length=4)


def _history(user_id: str, chat: store.Chat, db) -> dict:
    entries = [{"id": e.id, "kind": e.kind, **e.data} for e in store.entries(db, chat.id) if e.kind != "heard"]
    # A saved card shows the order as it was in that moment. Whoever opens the chat later needs to see it as it is now.
    cards = [e for e in entries if "order_id" in (e.get("card") or {})]
    current = service.orders_now(user_id, {e["card"]["order_id"] for e in cards}) if cards else {}
    for entry in cards:
        if order := current.get(entry["card"]["order_id"]):
            entry["card"] = order.model_dump(mode="json")
    return {"chat_id": chat.id, "ready": default_llm() is not None, "hears": hearing.available(),
            "working": store.is_working(chat), "entries": entries}


@router.get("/chat")
def current_chat(user_id: UserId) -> dict:
    with transaction() as db:
        return _history(user_id, store.latest_chat(db, user_id), db)


@router.get("/ideas")
async def ideas(user_id: UserId) -> list[str]:
    profile = await run_sync(service.profile, user_id)
    usual = (await run_sync(service.order_history, user_id)).usual
    return moment.ideas(now(), await moment.weather(profile.deliver_to.city), usual and usual.name)


@router.post("/chat", status_code=201)
def new_chat(user_id: UserId) -> dict:
    with transaction() as db:
        return _history(user_id, store.new_chat(db, user_id), db)


@router.post("/chat/{chat_id}/hear")
async def hear(chat_id: str, user_id: UserId, request: Request) -> dict[str, str]:
    """Turn a short recording into text. Nothing is sent to Genie yet: the user sees the words first."""
    kind = request.headers.get("content-type", "").split(";")[0].strip()
    if not hearing.available():
        raise HTTPException(503, "No speech model is connected.")
    if kind not in hearing.ENDINGS:
        raise HTTPException(415, "This recording format is not supported.")
    audio = b""
    async for piece in request.stream():
        audio += piece
        if len(audio) > hearing.MAX_BYTES:
            raise HTTPException(413, "That recording is too long. Try a shorter one.")

    def allowed() -> None:
        with transaction() as db:
            if not store.own_chat(db, user_id, chat_id):
                raise HTTPException(404, "No such chat.")
            if store.limit_reached(db, user_id, "heard"):
                raise HTTPException(429, "Voice has reached today's limit. You can still type.")
            store.add_entry(db, chat_id, "heard", {})

    await run_sync(allowed)
    try:
        return {"text": await hearing.transcribe(audio, kind)}
    except Exception as error:
        log.exception("Could not transcribe a recording")
        raise HTTPException(502, "Voice did not work this time. You can type instead.") from error


@router.post("/chat/{chat_id}/messages")
def send_message(chat_id: str, body: MessageIn, user_id: UserId, request: Request):
    """Send a message. If Genie is already working, the message joins that work instead of starting new work."""
    llm = getattr(request.app.state, "llm", None) or default_llm()
    if not llm:
        raise HTTPException(503, "Genie is not connected to an AI model yet.")
    with transaction() as db:
        chat = store.own_chat(db, user_id, chat_id)
        if not chat:
            raise HTTPException(404, "No such chat.")
        if store.limit_reached(db, user_id):
            raise HTTPException(429, "Genie has reached today's message limit. Please come back tomorrow.")
        said = {"text": body.text.strip()} | ({"spoken": True, "maybe": body.maybe} if body.spoken else {})
        store.add_entry(db, chat_id, "user", said)
        started = store.start_work(chat)
    if not started:
        return JSONResponse({"joined": True}, 202)

    async def stream() -> AsyncIterator[str]:
        events: asyncio.Queue[dict | None] = asyncio.Queue()

        async def work() -> None:
            await run_turn(request.app, llm, user_id, chat_id, events.put)
            await events.put(None)

        # A separate task, so closing the browser does not stop an order halfway.
        task = asyncio.create_task(work())
        _running.add(task)
        task.add_done_callback(_running.discard)
        while (event := await events.get()) is not None:
            yield sse(event)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
