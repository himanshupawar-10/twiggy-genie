"""Genie's web API. Answers are streamed as server-sent events."""

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from twiggy.commerce.api import UserId
from twiggy.db import transaction
from twiggy.genie import store
from twiggy.genie.agent import run_turn
from twiggy.genie.llm import default_llm

router = APIRouter(prefix="/api/genie")
_running: set[asyncio.Task] = set()  # keeps background tasks from being garbage collected


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


def _history(user_id: str, chat: store.Chat, db) -> dict:
    return {"chat_id": chat.id, "ready": default_llm() is not None,
            "entries": [{"id": e.id, "kind": e.kind, **e.data} for e in store.entries(db, chat.id)]}


@router.get("/chat")
def current_chat(user_id: UserId) -> dict:
    with transaction() as db:
        return _history(user_id, store.latest_chat(db, user_id), db)


@router.post("/chat", status_code=201)
def new_chat(user_id: UserId) -> dict:
    with transaction() as db:
        return _history(user_id, store.new_chat(db, user_id), db)


def sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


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
        if store.messages_today(db, user_id) >= store.DAILY_MESSAGES:
            raise HTTPException(429, "You have reached today's message limit. Please come back tomorrow.")
        store.add_entry(db, chat_id, "user", {"text": body.text.strip()})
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
