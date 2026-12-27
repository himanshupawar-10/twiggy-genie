from datetime import timedelta

import pytest
from sqlalchemy import select

from tests.helpers import make_user
from twiggy.commerce import cart, catalog, orders
from twiggy.commerce.catalog import Filters
from twiggy.commerce.errors import CommerceError
from twiggy.commerce.models import Restaurant, now
from twiggy.commerce.safety import Rules
from twiggy.db import transaction

ANYTHING = Rules()


@pytest.fixture
def db():
    with transaction() as session:
        yield session


def fails(code):
    return pytest.raises(CommerceError, check=lambda e: e.code == code)


def test_eta_is_cooking_plus_travel(db):
    # Checked by hand: D0618 cooks in 15 min, 3.4 km away, 7.4 min at 28 km/h, rounded up to 8.
    address = cart.default_address(db, make_user(db))
    match = next(m for m in catalog.city_dishes(db, address) if m.dish.id == "D0618")
    assert (match.km, match.eta_minutes) == (3.4, 23)


def test_every_filter_holds(db):
    address = cart.default_address(db, make_user(db))
    f = Filters(veg_only=True, max_price=300, max_eta_minutes=30, min_spice=3, min_rating=3.5)
    found, _ = catalog.search(db, address, f, ANYTHING)
    assert found
    for m in found:
        assert m.restaurant.city == "Bengaluru" and m.restaurant.is_open and m.restaurant.rating >= 3.5
        assert m.dish.veg_type == "veg" and m.dish.price <= 300 and m.eta_minutes <= 30 and m.dish.spice_level >= 3


@pytest.mark.parametrize("query,expected", [("paneer biryanis", "Paneer Biryani"), ("Chicken Biryani", "Chicken Biryani")])
def test_query_finds_dish_by_name(db, query, expected):
    address = cart.default_address(db, make_user(db, "Chennai"))
    found, _ = catalog.search(db, address, Filters(query=query), ANYTHING)
    assert found and all(expected in m.dish.name for m in found)


def test_all_closed_restaurants_refuse_orders(db):
    closed = db.scalars(select(Restaurant).where(~Restaurant.is_open)).all()
    assert len(closed) == 9
    for r in closed:
        user = make_user(db, r.city)
        with fails("RESTAURANT_CLOSED"):
            cart.add(db, user, r.dishes[0].id)


def test_other_city_is_refused(db):
    with fails("OUT_OF_AREA"):
        cart.add(db, make_user(db, "Pune"), "D0001")


def test_one_restaurant_per_cart(db):
    user = make_user(db)
    cart.add(db, user, "D0001")
    with fails("DIFFERENT_RESTAURANT"):
        cart.add(db, user, "D0618")
    fresh = cart.add(db, user, "D0618", start_new_cart=True)
    assert [i.dish_id for i in fresh.items] == ["D0618"]


def test_quantity_remove_and_swap(db):
    user = make_user(db)
    cart.add(db, user, "D0001")
    assert cart.cart_total(cart.update_item(db, user, "D0001", quantity=2)) == 686
    swapped = cart.update_item(db, user, "D0001", swap_to_dish_id="D0005")
    assert [(i.dish_id, i.quantity) for i in swapped.items] == [("D0005", 2)]
    assert not cart.update_item(db, user, "D0005", quantity=0).items
    with fails("BAD_QUANTITY"):
        cart.add(db, user, "D0001", 0)


def test_order_moves_with_the_clock(db):
    user = make_user(db)
    cart.add(db, user, "D0001")
    order = orders.create_from_cart(db, user)
    seen = [orders.status(order, order.placed_at + timedelta(seconds=s)) for s in (0, 30, 60, 150, 240, 9999)]
    assert seen == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "DELIVERED"]
    assert not cart.get_cart(db, user).items


def test_cancel_only_before_cooking(db):
    user = make_user(db)
    for age, allowed in ((10, True), (59, True), (61, False)):
        cart.add(db, user, "D0001")
        order = orders.create_from_cart(db, user)
        order.placed_at = now() - timedelta(seconds=age)
        if allowed:
            assert orders.status(orders.cancel(db, user, order.id)) == "CANCELLED"
        else:
            with fails("TOO_LATE_TO_CANCEL"):
                orders.cancel(db, user, order.id)


def test_orders_are_private(db):
    owner, other = make_user(db), make_user(db)
    cart.add(db, owner, "D0001")
    order = orders.create_from_cart(db, owner)
    with fails("ORDER_NOT_FOUND"):
        orders.get_order(db, other, order.id)


def test_spicy_in_the_query_becomes_a_filter(db):
    address = cart.default_address(db, make_user(db))
    found, _ = catalog.search(db, address, Filters(query="spicy"), ANYTHING)
    assert found and all(m.dish.spice_level >= 3 for m in found)
