"""Genie's loop: one agent that decides its own next step until it has an answer.

It reaches Twiggy only through the MCP server, with the same tools and the same limits as any outside AI app.
"""

import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx2
from anyio.to_thread import run_sync
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from twiggy.commerce import users
from twiggy.commerce.models import User, now
from twiggy.db import transaction
from twiggy.genie import language, moment, store
from twiggy.genie.briefs import brief_result, label
from twiggy.genie.llm import LLM, Call, Step
from twiggy.genie.prompt import INSTRUCTIONS, SUMMARY_INSTRUCTIONS

log = logging.getLogger(__name__)
Emit = Callable[[dict], Awaitable[None]]

MAX_STEPS, MAX_SECONDS, MAX_DOLLARS = 12, 90, 0.10
SUMMARISE_ABOVE, KEEP_RECENT = 12, 4  # user messages
SHOWN_AS_CARD = {"preview_order", "place_order", "track_order", "cancel_order"}


@asynccontextmanager
async def twiggy_mcp(app, user_id: str) -> AsyncIterator[Client]:
    """A real MCP connection to our own server, using a short-lived token that belongs to this user."""

    def open_token() -> str:
        with transaction() as db:
            return users.create_token(db, db.get(User, user_id), kind="genie", name="Genie", lasts=timedelta(minutes=5))

    def close_token() -> None:
        with transaction() as db:
            db.delete(users.find_token(db, token, "genie"))

    token = await run_sync(open_token)
    try:
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), timeout=30,
                                      headers={"Authorization": f"Bearer {token}"}) as http:
            async with Client(streamable_http_client("http://twiggy/mcp", http_client=http)) as client:
                yield client
    finally:
        await run_sync(close_token)


class Turn:
    """Everything Genie does between one user message and its final answer."""

    def __init__(self, llm: LLM, mcp: Client, chat_id: str, emit: Emit):
        self.llm, self.mcp, self.chat_id, self.emit = llm, mcp, chat_id, emit
        self.items: list[dict] = []
        self.last_seen = 0
        self.spoken: dict | None = None  # the newest user message, if it was spoken
        self.tool_calls, self.cost, self.started = 0, 0.0, time.monotonic()

    async def run(self) -> None:
        self.items = await run_sync(self._load_history)
        tools = [{"type": "function", "name": t.name, "description": t.description, "parameters": t.input_schema,
                  "strict": False} for t in (await self.mcp.list_tools()).tools]
        finished, steps = False, 0
        while not finished:
            await run_sync(self._pick_up_new_messages)
            steps += 1
            over = (steps >= MAX_STEPS or time.monotonic() - self.started > MAX_SECONDS or self.cost > MAX_DOLLARS)
            step = await self._ask_model([] if over else tools)
            for call in step.calls:
                await self._use_tool(call)
            if not step.calls:
                finished = await run_sync(self._finish) or over
        await self._summarise_if_long()
        await self.emit({"type": "done", "tool_calls": self.tool_calls, "cost": round(self.cost, 5),
                         "seconds": round(time.monotonic() - self.started, 1)})

    async def _ask_model(self, tools: list[dict]) -> Step:
        # The changing facts go last, so the long unchanging start of the prompt can be reused from cache.
        facts = {"role": "developer", "content": await self._current_facts()}
        if not tools:
            facts["content"] += "\nYou are out of steps. Tell the user where things stand, without using tools."
        step = Step()
        async for piece in self.llm.stream(INSTRUCTIONS, [*self.items, facts], tools, cache_key=self.chat_id):
            if isinstance(piece, Step):
                step = piece
            else:
                await self.emit({"type": "text", "text": piece})
        if not step.calls and not step.text:
            step.text = "Sorry, I lost my train of thought. Could you say that again?"
            step.items = [{"role": "assistant", "content": step.text}]
            await self.emit({"type": "text", "text": step.text})
        self.cost += step.cost
        self.items += step.items
        if step.text:
            await run_sync(self._save, "genie", {"text": step.text})
            await self.emit({"type": "text_end"})
        return step

    async def _current_facts(self) -> str:
        """Read fresh from Twiggy before every step, so Genie never acts on an old cart or profile."""
        profile, cart, history = [(await self.mcp.call_tool(name, args)).structured_content for name, args in
                                  (("get_my_profile", {}), ("view_cart", {}), ("get_order_history", {"limit": 2}))]
        to = profile["deliver_to"]
        waiting = await run_sync(self._awaiting)
        outside = await moment.weather(to["city"])
        return "\n".join([
            "# Right now (live facts from Twiggy, not from the user)",
            f"Time: {now().astimezone(moment.INDIA):%A %d %B, %I:%M %p} in India, time for {moment.meal(now())}. "
            f"Weather in {to['city']}: {outside or 'unknown'}.",
            f"User: {profile['name']}. Diet: {profile['diet']}. Allergies: "
            f"{', '.join(profile['allergens'] + profile['unlabelled_allergies']) or 'none'}. "
            f"Usual budget: {'₹%s' % profile['budget'] if profile['budget'] else 'not set'}. "
            f"Address: {to['label']}, {to['line']}, {to['city']}.",
            brief_result("view_cart", cart),
            self._waiting_for(waiting),
            f"Recent orders:\n{brief_result('get_order_history', history)}",
            f"Write your reply in: {language.to_answer_in([i['content'] for i in self.items if i.get('role') == 'user'])}.",
        ] + ([self._misheard(self.spoken)] if self.spoken else []))

    @staticmethod
    def _misheard(said: dict) -> str:
        others = "; ".join(repr(m) for m in said["maybe"])
        return ("The newest message was spoken, and software turned it into text, so some words may be wrong. If a word "
                "makes no sense, think of what sounds alike and fits this chat or the menu ('order dishna' is probably "
                "'order status'). If one meaning is clearly likely, act on it and say in a few words what you understood. "
                "Otherwise say what you heard and ask. Only a clear yes may place an order."
                + (f" The software also considered: {others}." if others else ""))

    @staticmethod
    def _waiting_for(waiting: dict | None) -> str:
        if not waiting:
            return "Waiting for the user's yes: no preview is waiting."
        second = waiting.get("second_yes", False)
        return (f"Waiting for the user's {'second' if second else 'first'} yes to confirmation_id "
                f"{waiting['confirmation_id']}. If the newest message is a clear yes, call place_order now with "
                f"second_confirmation={'true' if second else 'false'}.")

    async def _use_tool(self, call: Call) -> None:
        try:
            arguments = json.loads(call.arguments or "{}")
        except json.JSONDecodeError:
            arguments = {}
        self.tool_calls += 1
        await run_sync(self._save, "call", {"id": call.id, "name": call.name, "arguments": arguments,
                                            "label": label(call.name, arguments)})
        await self.emit({"type": "tool_start", "id": call.id, "name": call.name, "arguments": arguments,
                         "label": label(call.name, arguments)})

        refusal = await run_sync(self._order_lock, arguments) if call.name == "place_order" else None
        view = None
        if refusal:
            ok, text = False, refusal
        else:
            result = await self.mcp.call_tool(call.name, arguments)
            ok = not result.is_error
            view = result.structured_content if ok else None
            # The SDK puts its own words in front of our error code; the code must come first.
            text = (brief_result(call.name, view) if ok
                    else result.content[0].text.removeprefix(f"Error executing tool {call.name}: "))
        card = view if call.name in SHOWN_AS_CARD else None
        self.items.append({"type": "function_call_output", "call_id": call.id, "output": text})
        entry = await run_sync(self._save, "result", {"id": call.id, "name": call.name, "ok": ok, "text": text,
                                                      "card": card})
        await run_sync(self._remember_preview, call.name, view, text, arguments, entry)
        await self.emit({"type": "tool_end", "id": call.id, "name": call.name, "ok": ok, "text": text, "card": card})

    # ---------- the order lock ----------

    def _order_lock(self, arguments: dict) -> str | None:
        """Genie may only order after the user has written something since the preview was shown.

        Commerce makes sure there is a valid preview. This makes sure a person had the chance to answer it.
        """
        with transaction() as db:
            chat = db.get(store.Chat, self.chat_id)
            if not chat.awaiting or chat.awaiting["confirmation_id"] != arguments.get("confirmation_id"):
                return "LOCKED: no preview with this confirmation_id is waiting. Call preview_order first."
            if not any(e.kind == "user" for e in store.entries(db, chat.id, chat.awaiting["shown_at_entry"])):
                return ("LOCKED: the user has not answered yet. Nothing was ordered. "
                        "Ask them to confirm and end your turn.")
        return None

    def _remember_preview(self, tool: str, view: dict | None, text: str, arguments: dict, entry: int) -> None:
        with transaction() as db:
            chat = db.get(store.Chat, self.chat_id, with_for_update=True)
            if tool == "preview_order" and view:
                chat.awaiting = {"confirmation_id": view["confirmation_id"], "shown_at_entry": entry}
            elif tool == "place_order" and view:
                chat.awaiting = None
            elif tool == "place_order" and text.startswith("SECOND_CONFIRMATION_REQUIRED"):
                chat.awaiting = {"confirmation_id": arguments["confirmation_id"], "shown_at_entry": entry,
                                 "second_yes": True}
            chat.working_until = now() + store.LEASE

    def _awaiting(self) -> dict | None:
        with transaction() as db:
            return db.get(store.Chat, self.chat_id).awaiting

    # ---------- memory ----------

    def _load_history(self) -> list[dict]:
        with transaction() as db:
            chat = db.get(store.Chat, self.chat_id)
            items = [{"role": "developer", "content": f"Earlier in this chat: {chat.summary}"}] if chat.summary else []
            rows = store.entries(db, chat.id, chat.summary_upto)
            answered = {e.data["id"] for e in rows if e.kind == "result"}
            for e in rows:
                self.last_seen = e.id
                if e.kind == "user":
                    self.spoken = e.data if e.data.get("spoken") else None
                if e.kind in ("user", "genie"):
                    items.append({"role": "user" if e.kind == "user" else "assistant", "content": e.data["text"]})
                elif e.kind == "call" and e.data["id"] in answered:  # a call without a result means a crash
                    items.append({"type": "function_call", "call_id": e.data["id"], "name": e.data["name"],
                                  "arguments": json.dumps(e.data["arguments"])})
                elif e.kind == "result":
                    items.append({"type": "function_call_output", "call_id": e.data["id"], "output": e.data["text"]})
            return items

    def _pick_up_new_messages(self) -> None:
        """Anything the user typed while Genie was working joins the conversation before the next step."""
        with transaction() as db:
            for e in store.entries(db, self.chat_id, self.last_seen):
                self.last_seen = e.id
                if e.kind == "user":
                    self.spoken = e.data if e.data.get("spoken") else None
                    self.items.append({"role": "user", "content": e.data["text"]})

    def _save(self, kind: str, data: dict) -> int:
        with transaction() as db:
            return store.add_entry(db, self.chat_id, kind, data)

    def _finish(self) -> bool:
        with transaction() as db:
            chat = db.get(store.Chat, self.chat_id, with_for_update=True)
            return store.finish_work(db, chat, self.last_seen)

    async def _summarise_if_long(self) -> None:
        def older() -> tuple[int, str] | None:
            with transaction() as db:
                chat = db.get(store.Chat, self.chat_id)
                rows = store.entries(db, chat.id, chat.summary_upto)
                asked = [e.id for e in rows if e.kind == "user"]
                if len(asked) <= SUMMARISE_ABOVE:
                    return None
                upto = asked[-KEEP_RECENT] - 1
                lines = [f"{e.kind}: {e.data['text'][:600]}" for e in rows if e.id <= upto and e.kind not in ("call", "heard")]
                return upto, "\n".join([f"Summary so far: {chat.summary}", *lines])

        def save(upto: int, summary: str) -> None:
            with transaction() as db:
                chat = db.get(store.Chat, self.chat_id, with_for_update=True)
                chat.summary, chat.summary_upto = summary, upto

        if found := await run_sync(older):
            upto, text = found
            try:
                async for piece in self.llm.stream(SUMMARY_INSTRUCTIONS, [{"role": "user", "content": text}], [],
                                                   cache_key="summary"):
                    if isinstance(piece, Step) and piece.text:
                        self.cost += piece.cost
                        await run_sync(save, upto, piece.text)
            except Exception:  # the chat works without a summary; try again next time
                log.exception("Could not summarise chat %s", self.chat_id)


async def run_turn(app, llm: LLM, user_id: str, chat_id: str, emit: Emit) -> None:
    """Answer the newest message. Problems are reported to the user, never hidden."""

    def release() -> None:
        with transaction() as db:
            db.get(store.Chat, chat_id, with_for_update=True).working_until = None

    try:
        async with twiggy_mcp(app, user_id) as mcp:
            await Turn(llm, mcp, chat_id, emit).run()
    except Exception:
        log.exception("Turn failed in chat %s", chat_id)
        await emit({"type": "error", "text": "Something went wrong on my side. Nothing was ordered in this step "
                                             "unless you see an order above. Please try again."})
    finally:
        await run_sync(release)
