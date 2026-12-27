"""Things that only go wrong under pressure, or after a while."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from tests.helpers import make_user
from tests.test_mcp import connect
from twiggy.commerce import service
from twiggy.commerce.catalog import Filters
from twiggy.commerce.errors import CommerceError
from twiggy.commerce.models import Cart, Order, now
from twiggy.db import transaction


def new_user(**profile):
    with transaction() as db:
        return make_user(db, **profile).id


def test_many_first_calls_at_once():
    """An AI app may call several tools in parallel for a user who has no cart yet."""
    for _ in range(5):
        user = new_user()
        jobs = [lambda: service.view_cart(user), lambda: service.search(user, Filters()),
                lambda: service.add_to_cart(user, "D0001")] * 3
        with ThreadPoolExecutor(9) as pool:
            list(pool.map(lambda job: job(), jobs))
        assert service.view_cart(user).items[0].quantity == 3


def test_previewing_and_ordering_at_once_never_jams():
    for _ in range(8):
        user = new_user()
        service.add_to_cart(user, "D0001")
        first = service.preview_order(user).confirmation_id

        def attempt(job):
            try:
                job()
            except CommerceError:
                pass  # a clear refusal is fine; a database deadlock is not

        with ThreadPoolExecutor(6) as pool:
            list(pool.map(attempt, [lambda: service.preview_order(user), lambda: service.place_order(user, first)] * 3))
        with transaction() as db:
            assert db.query(Order).filter_by(user_id=user).count() <= 1


def test_rules_said_for_one_order_do_not_last_forever():
    user = new_user()
    service.add_to_cart(user, "D0001", avoid=["tree nuts"], max_total=400)
    with pytest.raises(CommerceError):
        service.add_to_cart(user, "D0003")
    service.update_cart_item(user, "D0001", quantity=0)
    with pytest.raises(CommerceError):  # emptying the cart is not a way around the allergy
        service.add_to_cart(user, "D0003")
    with transaction() as db:
        db.query(Cart).filter_by(user_id=user).one().rules_at = now() - timedelta(hours=7)
    assert service.add_to_cart(user, "D0003").price_limit is None


def test_a_new_cart_does_not_keep_the_old_price_limit():
    user = new_user()
    service.add_to_cart(user, "D0001", max_total=400)
    assert service.add_to_cart(user, "D0618", start_new_cart=True).price_limit is None


async def test_an_unexpected_error_reveals_nothing(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("secret database text")

    async with connect() as call:
        monkeypatch.setattr(service, "view_cart", broken)
        text = await call("view_cart")
        assert "secret" not in text and "INTERNAL_ERROR" in text
