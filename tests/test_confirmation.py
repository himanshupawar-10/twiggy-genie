"""An order must be impossible without a valid, unexpired, unused confirmation for exactly this cart."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from tests.helpers import make_user
from twiggy.commerce import cart, orders, service
from twiggy.commerce.errors import CommerceError
from twiggy.commerce.models import Confirmation, Order, User, now
from twiggy.db import transaction


@pytest.fixture
def ready():
    """A user with a dish in the cart and a preview, saved for real."""
    with transaction() as db:
        user = make_user(db)
        cart.add(db, user, "D0001")
        return user.id, orders.preview(db, user).id


def place(user_id, confirmation_id, **kwargs):
    """Returns the error code, or OK."""
    try:
        with transaction() as db:
            orders.place(db, db.get(User, user_id), confirmation_id, **kwargs)
        return "OK"
    except CommerceError as error:
        return error.code


def count_orders(user_id):
    with transaction() as db:
        return db.query(Order).filter_by(user_id=user_id).count()


def test_works_once_and_only_once(ready):
    assert place(*ready) == "OK"
    assert place(*ready) == "ALREADY_ORDERED"
    assert count_orders(ready[0]) == 1


@pytest.mark.parametrize("fake", ["", "CONF-123", "yes", "CONF-' OR 1=1 --"])
def test_made_up_id(ready, fake):
    assert place(ready[0], fake) == "INVALID_CONFIRMATION"
    assert count_orders(ready[0]) == 0


def test_someone_elses_id(ready):
    with transaction() as db:
        thief = make_user(db)
        cart.add(db, thief, "D0001")
    assert place(thief.id, ready[1]) == "INVALID_CONFIRMATION"
    assert place(*ready) == "OK"  # and the attempt did not use it up


def test_expired(ready):
    with transaction() as db:
        db.get(Confirmation, ready[1]).expires_at = now() - timedelta(seconds=1)
    assert place(*ready) == "CONFIRMATION_EXPIRED"


def test_cart_changed_after_preview(ready):
    with transaction() as db:
        cart.add(db, db.get(User, ready[0]), "D0001")
    assert place(*ready) == "CART_CHANGED"


def test_address_changed_after_preview(ready):
    from twiggy.commerce.users import set_address

    with transaction() as db:
        set_address(db, db.get(User, ready[0]), city="Bengaluru", area="Koramangala")
    assert place(*ready) == "CART_CHANGED"


def test_newer_preview_replaces_older(ready):
    with transaction() as db:
        newer = orders.preview(db, db.get(User, ready[0])).id
    assert place(*ready) == "INVALID_CONFIRMATION"
    assert place(ready[0], newer) == "OK"


def test_ten_requests_at_once_make_one_order(ready):
    with ThreadPoolExecutor(10) as pool:
        results = list(pool.map(lambda _: place(*ready), range(10)))
    assert sorted(results) == ["ALREADY_ORDERED"] * 9 + ["OK"]
    assert count_orders(ready[0]) == 1


def big_cart(quantity, price=343):
    with transaction() as db:
        user = make_user(db)
        cart.add(db, user, "D0001", quantity)
        confirmation = orders.preview(db, user)
        assert confirmation.total == quantity * price
        return user.id, confirmation.id


def test_above_2000_needs_two_yeses():
    ids = big_cart(6)  # ₹2,058
    place(*ids)
    assert count_orders(ids[0]) == 0
    place(*ids)  # a retry is not a second yes
    assert count_orders(ids[0]) == 0
    place(*ids, second_confirmation=True)
    assert count_orders(ids[0]) == 1


def test_the_first_yes_cannot_be_skipped():
    ids = big_cart(6)
    place(*ids, second_confirmation=True)
    assert count_orders(ids[0]) == 0


def test_below_2000_needs_one_yes():
    ids = big_cart(5)  # ₹1,715
    place(*ids)
    assert count_orders(ids[0]) == 1


def test_exactly_2000_needs_one_yes(monkeypatch):
    monkeypatch.setattr(orders, "SECOND_YES_ABOVE", 343)
    ids = big_cart(1)
    place(*ids)
    assert count_orders(ids[0]) == 1


def test_stated_limit_is_hard_but_profile_budget_warns():
    with transaction() as db:
        user = make_user(db, budget=300)
        basket = cart.add(db, user, "D0001")
        assert "₹343" in orders.budget_warning(user, basket)
        orders.preview(db, user)
        cart.add_rules(db, user, basket, max_total=300)
        with pytest.raises(CommerceError, check=lambda e: e.code == "OVER_PRICE_LIMIT"):
            orders.preview(db, user)


def test_a_big_order_preview_explains_the_two_steps():
    """An outside AI once collected both yeses before calling place_order, so its user was asked three times."""
    with transaction() as db:
        user = make_user(db)
    service.add_to_cart(user.id, "D0001", 1)
    assert "two yeses" not in service.preview_order(user.id).next_step
    service.add_to_cart(user.id, "D0001", 9)
    preview = service.preview_order(user.id)
    assert preview.needs_second_confirmation and "Call place_order after the first one" in preview.next_step
    assert "no payment" in preview.good_to_know
