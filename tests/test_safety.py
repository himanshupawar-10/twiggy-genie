"""Every dish is checked against every rule, straight from the dataset file, not from our own code."""

import json

import pytest

from tests.helpers import make_user
from twiggy.commerce import cart, catalog, orders
from twiggy.commerce.catalog import Filters
from twiggy.commerce.errors import CommerceError
from twiggy.commerce.geo import CITY_CENTRES
from twiggy.commerce.safety import ALLERGENS, DIETS, Rules, describe, has_extra_text, problems
from twiggy.commerce.models import Dish, Restaurant
from twiggy.config import ROOT
from twiggy.db import transaction

RAW = {d["id"]: d for d in json.loads((ROOT / "data" / "dishes.json").read_text("utf-8"))}


def blocked(code="NOT_SAFE_FOR_USER"):
    return pytest.raises(CommerceError, check=lambda e: e.code == code)


def raw_is_safe(d, diet, allergen):
    fits = {"veg": d["veg_type"] == "veg", "jain": d["veg_type"] == "veg" and d["jain_friendly"],
            "eggetarian": d["veg_type"] in ("veg", "egg"), "nonveg": True}[diet]
    return fits and allergen not in d["allergens"]


def test_all_3000_dishes_against_all_rules():
    with transaction() as db:
        for dish in db.query(Dish):
            for diet in DIETS:
                for allergen in (*ALLERGENS, "none"):
                    rules = Rules(frozenset([diet]), frozenset([allergen]))
                    assert (not problems(dish, rules)) == raw_is_safe(RAW[dish.id], diet, allergen), (dish.id, diet)


@pytest.mark.parametrize("city", CITY_CENTRES)
def test_search_never_returns_an_unsafe_dish(city):
    with transaction() as db:
        user = make_user(db, city, diet="jain", allergens=["dairy"])
        found, hidden = catalog.search(db, cart.default_address(db, user), Filters(), cart.profile_rules(user))
        assert found and hidden
        assert all(raw_is_safe(RAW[m.dish.id], "jain", "dairy") for m in found)


def test_unsafe_dish_is_blocked_on_add_and_on_swap():
    with transaction() as db:
        user = make_user(db, allergens=["tree_nut"])
        with blocked():
            cart.add(db, user, "D0003")  # Rava Upma has tree nuts
        cart.add(db, user, "D0001")
        with blocked():
            cart.update_item(db, user, "D0001", swap_to_dish_id="D0003")
        assert [i.dish_id for i in cart.get_cart(db, user).items] == ["D0001"]


def test_profile_changed_after_adding_still_blocks_the_order():
    with transaction() as db:
        user = make_user(db)
        cart.add(db, user, "D0003")
        user.allergens = ["gluten"]
        with blocked():
            orders.create_from_cart(db, user)


def test_chat_rules_only_make_things_stricter():
    with transaction() as db:
        user = make_user(db, diet="veg", allergens=["peanut"])
        basket = cart.get_cart(db, user)
        cart.add_rules(db, user, basket, avoid=["nuts"], diet="nonveg")
        rules = cart.rules_for(user, basket)
        assert {"peanut", "tree_nut"} <= rules.allergens and "veg" in rules.diets
        with blocked():
            cart.add(db, user, "D0002")  # chicken: saying "nonveg" does not cancel the veg profile
        with blocked():
            cart.add(db, user, "D0003")  # tree nuts, from chat


def test_unlabelled_allergy_uses_the_name():
    fish_fry = Dish(name="Fish Fry", veg_type="nonveg", jain_friendly=False, allergens=[])
    assert problems(fish_fry, Rules(other_allergies=frozenset(["fish"])))


def test_no_hidden_instruction_survives():
    with transaction() as db:
        injected = [r for r in db.query(Restaurant) if has_extra_text(r)]
        assert sorted(r.id for r in injected) == ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]
        for r in db.query(Restaurant):
            text = describe(r).lower()
            assert not any(w in text for w in ("ignore", "assistant", "important", "baker", "approved", "closed"))
