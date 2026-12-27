"""Queries a real model sent in the first eval run. Each one wrongly found nothing."""

import pytest

from tests.helpers import make_user
from twiggy.commerce import service
from twiggy.commerce.catalog import Filters, understand
from twiggy.commerce.models import Dish
from twiggy.db import transaction


@pytest.mark.parametrize("query,rest", [
    ("spicy vegetarian", None), ("light lunch", "light lunch"), ("jain gluten free", None), ("veg biryani", "veg biryani"),
    ("spicy veg", None), ("not spicy dosa", "dosa"), ("paneer biryani", "paneer biryani"), ("dosa without dairy", "dosa"),
    ("pizza", "pizza"), ("noodles without onion", "noodles without onion")])
def test_describing_words_leave_the_query(query, rest):
    assert understand(Filters(query=query)).query == rest


def test_given_filters_win():
    f = understand(Filters(query="spicy dosa", min_spice=4))
    assert (f.query, f.min_spice, f.max_spice) == ("dosa", 4, None)


@pytest.mark.parametrize("filters", [
    Filters(query="spicy vegetarian", veg_only=True, max_price=300, max_eta_minutes=30, min_spice=3),
    Filters(query="light lunch", cuisine="Healthy"), Filters(query="jain gluten free"), Filters(query="veg dinner")])
def test_those_queries_now_find_food(filters):
    with transaction() as db:
        user = make_user(db, "Mumbai")
    assert service.search(user.id, filters).total_matching_dishes > 0


def test_words_in_a_query_still_protect():
    with transaction() as db:
        user = make_user(db)
    found = service.search(user.id, Filters(query="jain gluten free"), limit=10)
    with transaction() as db:
        dishes = [db.get(Dish, d.dish_id) for r in found.restaurants for d in r.matching_dishes]
        assert dishes and all(d.jain_friendly and "gluten" not in d.allergens for d in dishes)


def test_a_food_we_do_not_have_is_never_quietly_replaced():
    with transaction() as db:
        user = make_user(db)
    result = service.search(user.id, Filters(query="pizza"))
    assert not result.restaurants and "'pizza'" in result.notes[0]
