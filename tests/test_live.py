import json

import pytest

from tests.helpers import make_user, order_now
from twiggy.commerce import api, cart, service
from twiggy.commerce.models import User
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
