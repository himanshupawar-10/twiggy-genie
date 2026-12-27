import pytest

from tests.helpers import make_user, order_now
from twiggy.commerce import cart, groups, service
from twiggy.commerce.errors import CommerceError
from twiggy.commerce.models import User
from twiggy.db import transaction


@pytest.fixture
def past():
    """A user who ordered two of one dish, and now has something else in the cart."""
    with transaction() as db:
        user = make_user(db)
        cart.add(db, user, "D0001", 2)
        order = order_now(db, user)
    other = next(d for r in service.search(user.id, service.Filters(cuisine="Chinese")).restaurants for d in r.matching_dishes)
    service.add_to_cart(user.id, other.dish_id, max_total=5000)
    return user.id, order.id


def test_fills_the_cart_but_orders_nothing(past):
    user_id, order_id = past
    view = service.order_again(user_id, order_id)
    assert [(i.dish_id, i.quantity, i.veg_type) for i in view.items] == [("D0001", 2, "veg")] and view.price_limit is None
    assert len(service.order_history(user_id).orders) == 1


def test_past_orders_keep_the_veg_mark(past):
    assert service.track_order(past[0]).items[0].veg_type == "veg"


def test_a_dish_that_became_unsafe_is_refused_and_the_cart_is_left_alone(past):
    user_id, order_id = past
    before = service.view_cart(user_id).items
    with transaction() as db:
        db.get(User, user_id).other_allergies = ["dosa"]
    with pytest.raises(CommerceError, match="Mysore Masala Dosa"):
        service.order_again(user_id, order_id)
    assert service.view_cart(user_id).items == before


def test_other_peoples_orders_do_not_exist(past):
    with transaction() as db:
        stranger = make_user(db)
    with pytest.raises(CommerceError) as error:
        service.order_again(stranger.id, past[1])
    assert error.value.code == "ORDER_NOT_FOUND"


def test_friends_dishes_are_left_out():
    with transaction() as db:
        host = make_user(db)
    service.add_to_cart(host.id, "D0001")
    code = groups.start(host.id).code
    groups.set_quantity(code, groups.join(code, name="Ravi", diet="nonveg", allergens=[]), "D0001", 3)
    order = service.place_order(host.id, service.preview_order(host.id).confirmation_id)
    assert [i.quantity for i in service.order_again(host.id, order.order_id).items] == [1]
