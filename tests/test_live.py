import json
import os
from datetime import timedelta

import httpx2
import pytest

import main

from tests.helpers import make_user, order_now
from twiggy.commerce import api, cart, service
from twiggy.commerce.models import Order, User
from twiggy.db import transaction


@pytest.mark.parametrize("profile,expected", [
    ({"diet": "veg", "allergens": ["peanut"]}, ["Every dish is marked vegetarian", "No peanut listed in any dish"]),
    ({"diet": "nonveg"}, [])])
def test_safety_receipt_lists_only_checks_that_ran(profile, expected):
    with transaction() as db:
        user = make_user(db, **profile)
    view = service.add_to_cart(user.id, "D0001", max_total=400)
    assert view.safety_checks == expected + ["₹343 is within your ₹400 limit"]


async def test_changes_from_anywhere_are_pushed(monkeypatch):
    monkeypatch.setattr(api, "CHECK_EVERY", 0.01)
    with transaction() as db:
        user_id = make_user(db).id
    stream = api.live_updates(user_id).body_iterator

    async def next_event():
        async for chunk in stream:
            if chunk.startswith("data: "):
                return json.loads(chunk[6:])

    assert (await next_event())["cart"]["items"] == []
    service.add_to_cart(user_id, "D0001")  # as an outside AI app would
    assert (await next_event())["cart"]["total"] == 343
    with transaction() as db:
        order = order_now(db, db.get(User, user_id))
    seen = [await next_event(), await next_event()]
    assert {e["type"] for e in seen} == {"cart", "order"}
    service.cancel_order(user_id, order.id)
    assert (await next_event())["order"]["status"] == "CANCELLED"
    await stream.aclose()


async def test_an_earlier_order_keeps_moving_after_a_new_one(monkeypatch):
    monkeypatch.setattr(api, "CHECK_EVERY", 0.01)
    with transaction() as db:
        user = make_user(db)
        cart.add(db, user, "D0001", 1)
        first = order_now(db, user).id
        cart.add(db, user, "D0001", 1)
        second = order_now(db, user).id
        user_id = user.id
    stream = api.live_updates(user_id).body_iterator

    async def next_order():
        async for chunk in stream:
            if '"type": "order"' in chunk:
                order = json.loads(chunk[6:])["order"]
                return order["order_id"], order["status"]

    assert {await next_order(), await next_order()} == {(first, "PLACED"), (second, "PLACED")}
    with transaction() as db:
        db.get(Order, first).placed_at -= timedelta(minutes=10)
    assert await next_order() == (first, "DELIVERED")
    await stream.aclose()


async def test_browsers_notice_a_new_page_of_the_same_size(monkeypatch, tmp_path):
    if not main.DIST.exists():
        pytest.skip("the website is not built")
    monkeypatch.setattr(main, "DIST", tmp_path)
    tags = []
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=main.app), base_url="http://test") as web:
        for script in ("index-AAAA.js", "index-BBBB.js"):
            page = tmp_path / "index.html"
            page.write_text(script)
            os.utime(page, (0, 0))  # our host gives every file the same date
            tags.append((await web.get("/")).headers["etag"])
    assert tags[0] != tags[1]
