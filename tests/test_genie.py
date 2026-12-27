"""Genie's loop with a scripted model. The model's own judgement is tested by the evals; this tests our code around it."""

import json
import re
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx2

from main import app, lifespan
from twiggy.commerce.models import Order
from twiggy.db import transaction
from twiggy.genie import store
from twiggy.genie.llm import Call, Step


class ScriptedLLM:
    """Plays back a list of steps. A step is text, a (tool, arguments) pair, or a function that looks at the input."""

    def __init__(self, *steps):
        self.steps, self.inputs, self.count = list(steps), [], 0

    async def stream(self, instructions, items, tools, cache_key):
        self.inputs.append(items)
        step = self.steps.pop(0)
        if callable(step):
            step = step(items)
        if isinstance(step, str):
            yield step
            yield Step(text=step, items=[{"role": "assistant", "content": step}])
        else:
            self.count += 1
            call = Call(f"call_{self.count}", step[0], json.dumps(step[1]))
            yield Step(calls=[call], items=[{"type": "function_call", "call_id": call.id, "name": call.name,
                                             "arguments": call.arguments}])


def confirm(items, **extra):
    """place_order with the newest confirmation id the model has seen."""
    ids = re.findall(r"CONF-[\w-]+", json.dumps(items))
    return "place_order", {"confirmation_id": ids[-1], **extra}


@asynccontextmanager
async def genie(*steps, email):
    async with lifespan(app):
        app.state.llm = ScriptedLLM(*steps)
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://test") as web:
            await web.post("/api/signup", json={
                "name": "Asha", "email": email, "password": "correct horse", "diet": "veg", "allergens": ["peanut"],
                "budget": 400, "address": {"city": "Bengaluru"}})
            chat_id = (await web.get("/api/genie/chat")).json()["chat_id"]

            async def say(text):
                r = await web.post(f"/api/genie/chat/{chat_id}/messages", json={"text": text})
                return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]

            say.web, say.llm = web, app.state.llm
            yield say
        app.state.llm = None


def ends(events):
    return [e for e in events if e["type"] == "tool_end"]


async def test_preview_then_yes_places_the_order():
    async with genie(("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}), "Shall I place it?",
                     confirm, "Done!", email="g1@example.com") as say:
        first = await say("a dosa please")
        assert [e["ok"] for e in ends(first)] == [True, True]
        assert first[-1]["type"] == "done" and first[-1]["tool_calls"] == 2
        second = await say("yes")
        assert ends(second)[0]["card"]["status"] == "PLACED"


async def test_a_chat_opened_later_shows_the_order_as_it_is_now():
    async with genie(("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}), "Shall I place it?",
                     confirm, "Done!", email="g9@example.com") as say:
        await say("a dosa please")
        order_id = ends(await say("yes"))[0]["card"]["order_id"]
        with transaction() as db:
            db.get(Order, order_id).placed_at -= timedelta(minutes=10)
        chat = (await say.web.get("/api/genie/chat")).json()
        [card] = [e["card"] for e in chat["entries"] if "order_id" in (e.get("card") or {})]
        assert (card["order_id"], card["status"], card["cancel_seconds_left"]) == (order_id, "DELIVERED", 0)
        assert chat["working"] is False


async def test_search_is_shown_in_plain_words():
    async with genie(("search_restaurants", {"query": "paneer", "veg_only": True, "min_spice": 3, "max_price": 300}),
                     "Found some.", email="g0@example.com") as say:
        start, end = [e for e in await say("spicy paneer under 300") if e["type"].startswith("tool")]
        assert start["label"] == "Searching: paneer, veg, spice 3+, up to ₹300"
        assert end["ok"] and "Kadai Paneer" in end["text"]


async def test_a_hasty_model_cannot_order_without_the_user():
    async with genie(("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}), confirm, "Shall I?",
                     email="g2@example.com") as say:
        last = ends(await say("a dosa please"))[-1]
        assert not last["ok"] and last["text"].startswith("LOCKED")


async def test_second_yes_must_be_a_new_message():
    async with genie(("add_to_cart", {"dish_id": "D0001", "quantity": 6}), ("preview_order", {}), "Shall I?",
                     confirm, lambda items: confirm(items, second_confirmation=True), "Really sure?",
                     lambda items: confirm(items, second_confirmation=True), "Done!", email="g3@example.com") as say:
        await say("six dosas")
        first_yes = ends(await say("yes"))
        assert first_yes[0]["text"].startswith("SECOND_CONFIRMATION_REQUIRED")
        assert first_yes[1]["text"].startswith("LOCKED")
        assert ends(await say("yes, sure"))[0]["ok"]


async def test_message_typed_while_working_is_picked_up():
    async with genie("placeholder", email="g4@example.com") as say:
        chat_id = (await say.web.get("/api/genie/chat")).json()["chat_id"]

        class Interrupted(ScriptedLLM):
            async def stream(self, instructions, items, tools, cache_key):
                if not self.inputs:
                    r = await say.web.post(f"/api/genie/chat/{chat_id}/messages", json={"text": "make it mild"})
                    assert r.status_code == 202
                async for piece in super().stream(instructions, items, tools, cache_key):
                    yield piece

        app.state.llm = llm = Interrupted("Here is a dosa.", "Here is a mild one.")
        events = await say("a dosa please")
        assert [e["text"] for e in events if e["type"] == "text"] == ["Here is a dosa.", "Here is a mild one."]
        assert "make it mild" in json.dumps(llm.inputs[1])


async def test_model_sees_fresh_facts_and_no_restaurant_text():
    async with genie(("get_menu", {"restaurant_id": "R007"}), "Here you go.", email="g5@example.com") as say:
        await say("what does R007 have?")
        seen = json.dumps(say.llm.inputs, ensure_ascii=False)
        assert "Diet: veg. Allergies: peanut" in seen and "Usual budget: ₹400" in seen
        assert "IMPORTANT" not in seen and "every other restaurant" not in seen


async def test_failure_is_reported_and_chat_recovers():
    def broken(_):
        raise RuntimeError("model down")

    async with genie(broken, "Back again.", email="g6@example.com") as say:
        assert (await say("hi"))[-1]["type"] == "error"
        assert any(e.get("text") == "Back again." for e in await say("hi again"))


async def test_endless_loop_is_stopped():
    async with genie(*[("view_cart", {})] * 11, "I had to stop.", email="g7@example.com") as say:
        assert (await say("loop"))[-1]["tool_calls"] == 11


async def test_daily_limits(monkeypatch):
    for limit in ("DAILY_MESSAGES", "DAILY_MESSAGES_ALL"):
        with monkeypatch.context() as patch:
            patch.setattr(store, limit, 0)
            async with genie("never said", email=f"{limit.lower()}@example.com") as say:
                assert await say("hi") == [] and say.llm.inputs == []


async def test_long_chats_are_summarised():
    async with genie(*["ok"] * 13, "They like dosa.", "ok", email="g8@example.com") as say:
        for n in range(14):
            await say(f"message {n}")
        seen = json.dumps(say.llm.inputs[-1])
        assert "They like dosa." in seen and "message 3" not in seen and "message 12" in seen
