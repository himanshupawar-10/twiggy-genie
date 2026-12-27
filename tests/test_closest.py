import pytest

from tests.helpers import make_user
from twiggy.commerce import service
from twiggy.commerce.catalog import Filters
from twiggy.db import transaction


def search(filters, city="Bengaluru", **profile):
    with transaction() as db:
        user = make_user(db, city, **profile)
    return service.search(user.id, filters)


def test_says_how_far_over_the_price_is():
    result = search(Filters(query="chicken biryani", max_price=100), "Chennai")
    assert not result.restaurants
    near = result.closest[0]
    assert "Chicken Biryani" in near.name and near.different == f"₹{near.price - 100} over the price limit"


@pytest.mark.parametrize("filters,city,profile,allergen", [
    (Filters(query="egg fried rice"), "Bengaluru", {"allergens": ["egg"]}, "egg"),
    (Filters(query="prawn curry"), "Chennai", {"allergens": ["shellfish"]}, "shellfish"),
    (Filters(cuisine="Desserts", max_price=50), "Bengaluru", {"allergens": ["tree_nut"], "diet": "veg"}, "tree_nut")])
def test_never_bends_an_allergy(filters, city, profile, allergen):
    result = search(filters, city, **profile)
    assert not result.restaurants and result.closest
    assert all(allergen not in d.allergens for d in result.closest)


def test_no_suggestions_when_something_fits():
    assert search(Filters(query="dosa")).closest == []


def test_always_offers_something_and_never_a_sweet_for_a_meal():
    assert search(Filters(query="biryani", max_price=50)).closest
    near = search(Filters(query="chinese"), "Pune", diet="veg", allergens=["soy"]).closest[0]
    assert "Desserts" not in near.different


@pytest.mark.parametrize("query", ["gulab jamun", "sweet", "something sweet", "dessert"])
def test_says_when_a_city_has_no_such_kitchen_instead_of_offering_a_biryani(query):
    result = search(Filters(query=query), "Mumbai")
    assert not result.restaurants and not result.closest
    assert any("No open restaurant in Mumbai serves Desserts" in n for n in result.notes)


def test_says_when_nobody_has_it_and_lists_what_there_is():
    result = search(Filters(query="coffee", max_price=300), "Mumbai", diet="veg")
    assert any("no dish and no restaurant called 'coffee'" in n for n in result.notes)
    assert not result.closest
    assert "Sprouts Chaat" in result.also_here and "Mutton Biryani" not in result.also_here


def test_a_restaurant_name_is_not_a_dish():
    """Biryani Express 31 in Bengaluru sells desserts."""
    assert not search(Filters(query="biryani")).restaurants
    named = search(Filters(query="Biryani Express")).restaurants
    assert [r.name for r in named] == ["Biryani Express 31"]


def test_a_closed_restaurant_is_called_closed_not_unknown():
    notes = search(Filters(query="Spice Junction 13")).notes
    assert any("Spice Junction 13 is closed" in n for n in notes) and not any("no restaurant called" in n for n in notes)
