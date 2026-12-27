"""Finding restaurants and dishes."""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from twiggy.commerce import safety
from twiggy.commerce.errors import CommerceError
from twiggy.commerce.geo import distance_km, travel_minutes
from twiggy.commerce.models import Address, Dish, Restaurant

SPICY = 3  # "spicy" means level 3 or more out of 5

# Words people use for a cuisine in the dataset.
CUISINE_WORDS = {"dessert": "Desserts", "sweet": "Desserts", "mithai": "Desserts", "snack": "Street Food",
                 "chaat": "Street Food", "chinese": "Chinese", "salad": "Healthy", "light": "Healthy"}
# Restaurants are called "Biryani Express" or "Sweet Point" whatever they cook, so these words alone always mean the food.
FOOD_NOT_NAME = {"biryani", "chaat", "dosa", "sweet"}
FILLER = {"a", "an", "the", "some", "food", "dish", "dishes", "meal", "for", "me", "with", "and", "of", "please", "something",
          "anything", "breakfast", "lunch", "dinner", "supper", "brunch", "option", "options", "best", "good", "nice", "tasty",
          "quick", "fast", "cheap", "safe", "friendly", "only", "in", "to", "or", "eat"}


@dataclass
class Filters:
    query: str | None = None
    cuisine: str | None = None
    veg_only: bool = False
    max_price: int | None = None
    min_rating: float | None = None
    max_eta_minutes: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    diet: str | None = None
    avoid: tuple[str, ...] = ()


@dataclass
class Match:
    dish: Dish
    restaurant: Restaurant
    km: float
    eta_minutes: int


def _words(text: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z]+", text.lower()) if w not in FILLER]
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words]


def _matches_query(dish: Dish, restaurant: Restaurant, query: str) -> bool:
    """All words must describe the dish (its name or cuisine), or all must be the restaurant's name.

    The two are never mixed: "chicken biryani" must not find Butter Chicken at "Biryani Hub".
    """
    words = _words(query)
    return (_describes(words, dish.name, restaurant.cuisine)
            or (not FOOD_NOT_NAME.issuperset(words) and all(w in restaurant.name.lower() for w in words)))


def _describes(words: list[str], dish_name: str, cuisine: str) -> bool:
    return all(w in f"{dish_name} {cuisine}".lower() or CUISINE_WORDS.get(w) == cuisine for w in words)


def matches(m: Match, f: Filters) -> bool:
    return (
        (not f.query or _matches_query(m.dish, m.restaurant, f.query))
        and (not f.cuisine or f.cuisine.strip().lower() == m.restaurant.cuisine.lower())
        and (not f.veg_only or m.dish.veg_type == "veg")
        and (f.max_price is None or m.dish.price <= f.max_price)
        and (f.min_rating is None or m.restaurant.rating >= f.min_rating)
        and (f.max_eta_minutes is None or m.eta_minutes <= f.max_eta_minutes)
        and (f.min_spice is None or m.dish.spice_level >= f.min_spice)
        and (f.max_spice is None or m.dish.spice_level <= f.max_spice)
    )


def city_dishes(db: Session, address: Address) -> list[Match]:
    """Every dish that can be ordered right now in the address's city, with its delivery time."""
    dishes = db.scalars(select(Dish).join(Restaurant).options(joinedload(Dish.restaurant))
                        .where(Restaurant.city == address.city, Restaurant.is_open))
    found = []
    for dish in dishes:
        r = dish.restaurant
        km = distance_km(address.lat, address.lng, r.lat, r.lng)
        found.append(Match(dish, r, round(km, 1), dish.prep_minutes + travel_minutes(km)))
    return found


def rank(found: list[Match], f: Filters) -> list[Match]:
    """Best first: hottest when spice was asked for, then best rated, then quickest."""
    spice_first = f.min_spice is not None
    return sorted(found, key=lambda m: (-m.dish.spice_level if spice_first else 0,
                                        -m.dish.rating, m.eta_minutes, m.dish.price, m.dish.id))


# Words that describe a dish rather than name it. An AI often puts these in the query as well as in the filters,
# and no dish is called "Light Jain Gluten Free Lunch".
_DESCRIBES: list[tuple[str, Callable[[re.Match], dict]]] = [
    (r"\b(?:not|non|less|kam)[ -](?:spicy|teekha)\b|\bmild\b", lambda m: {"max_spice": 1}),
    (r"\b(?:spicy|hot|teekha)\b", lambda m: {"min_spice": SPICY}),
    (r"\b(\w+(?:[ -]nut)?)[ -]free\b", lambda m: {"avoid": (m[1],)}),
    (r"\b(?:no|without)[ -](tree[ -]nuts?|\w+)\b", lambda m: {"avoid": (m[1],)}),
    (r"\bjain\b", lambda m: {"diet": "jain"}),
    (r"\bnon[ -]?veg(?:etarian)?\b", lambda m: {}),
    (r"\b(?:pure[ -])?(?:veg|vegetarian)\b(?! \w)", lambda m: {"veg_only": True}),
    (r"\bvegetarian\b", lambda m: {"veg_only": True}),
]


def understand(f: Filters) -> Filters:
    """Move describing words out of the query and into real filters. Filters that were given always win."""
    query = f.query or ""
    for pattern, meaning in _DESCRIBES:
        if found := re.search(pattern, query, re.I):
            change = meaning(found)
            if "avoid" in change and not safety.parse_allergies(change["avoid"])[0]:
                continue  # "without onion" is not about an allergen we know
            query = re.sub(pattern, " ", query, flags=re.I)
            if (f.min_spice, f.max_spice) != (None, None):
                change = {k: v for k, v in change.items() if k not in ("min_spice", "max_spice")}
            f = replace(f, **change)
    return replace(f, query=" ".join(query.split()) if _words(query) else None)


def search(db: Session, address: Address, f: Filters, rules: safety.Rules) -> tuple[list[Match], int]:
    """Safe matches, best first, and how many matches were left out because they are not safe."""
    found = [m for m in city_dishes(db, address) if matches(m, f)]
    safe = [m for m in found if not safety.problems(m.dish, rules)]
    return rank(safe, f), len(found) - len(safe)


def kitchens_for(db: Session, f: Filters) -> set[str]:
    """The cuisines that make what was asked for, in any city. Empty when nobody on Twiggy makes it, such as coffee."""
    if f.cuisine:
        return set(db.scalars(select(Restaurant.cuisine).distinct().where(Restaurant.cuisine.ilike(f.cuisine.strip()))))
    known = db.execute(select(Dish.name, Restaurant.cuisine).join(Restaurant).distinct())
    return {cuisine for name, cuisine in known if _describes(_words(f.query or ""), name, cuisine)}


def also_here(db: Session, address: Address, f: Filters, rules: safety.Rules) -> list[str]:
    """Names of safe dishes that meet every other condition, for a request that names no dish we have ("protein")."""
    others = replace(f, query=None, cuisine=None)
    found = [m for m in city_dishes(db, address) if matches(m, others) and not safety.problems(m.dish, rules)]
    return sorted({m.dish.name.split(" (")[0] for m in found})


def closest(db: Session, address: Address, f: Filters, rules: safety.Rules) -> list[tuple[Match, str]]:
    """When nothing fits, the nearest real dishes, each with what is different about it.

    Bends one condition at a time, and never diet or allergies: those are not preferences.
    """
    safe = [m for m in city_dishes(db, address) if not safety.problems(m.dish, rules)]
    options: list[tuple[Match, str]] = []

    def bend(change: dict, nearest: Callable[[Match], Any], different: Callable[[Match], str]) -> None:
        found = [m for m in safe if matches(m, replace(f, **change))]
        if found:
            best = min(found, key=lambda m: (nearest(m), -m.dish.rating, m.dish.id))
            options.append((best, different(best)))

    if f.max_price is not None:
        bend({"max_price": None}, lambda m: m.dish.price, lambda m: f"₹{m.dish.price - f.max_price} over the price limit")
    if f.max_eta_minutes is not None:
        bend({"max_eta_minutes": None}, lambda m: m.eta_minutes,
             lambda m: f"{m.eta_minutes - f.max_eta_minutes} minutes later than asked")
    if f.min_spice is not None or f.max_spice is not None:
        wanted = f.min_spice if f.min_spice is not None else f.max_spice
        bend({"min_spice": None, "max_spice": None}, lambda m: abs(m.dish.spice_level - wanted),
             lambda m: f"spice level {m.dish.spice_level} instead of {wanted}")
    if f.min_rating is not None:
        bend({"min_rating": None}, lambda m: -m.restaurant.rating, lambda m: f"restaurant rated {m.restaurant.rating}")
    if f.query:
        words = _words(f.query)

        def likeness(m: Match) -> int:
            # The last word names the dish, so for "chicken biryani" a Veg Biryani is closer than Kung Pao Chicken.
            return sum(place for place, w in enumerate(words, 1) if w in m.dish.name.lower())

        before = len(options)
        bend({"query": None, "cuisine": None}, lambda m: -likeness(m), lambda m: f"it is {m.dish.name}, not {f.query}")
        if len(options) > before and not likeness(options[-1][0]):
            options.pop()  # nothing alike: fall through to the same kind of kitchen
    kitchens = kitchens_for(db, f) if f.query or f.cuisine else set()
    if kitchens == {"Desserts"}:
        safe = [m for m in safe if m.restaurant.cuisine == "Desserts"]  # a biryani is no stand-in for a sweet
    if not options and kitchens:
        # Same kind of kitchen first, and a sweet is never a stand-in for a meal.
        other_food = {"query": None, "cuisine": None}
        nearest = lambda m: (m.restaurant.cuisine not in kitchens, m.restaurant.cuisine == "Desserts")  # noqa: E731
        what = lambda m: f"it is {m.dish.name} from a {m.restaurant.cuisine} restaurant"  # noqa: E731
        bend(other_food, nearest, what)
        if not options:
            bend(other_food | {"max_price": None, "max_eta_minutes": None}, lambda m: (nearest(m), m.dish.price),
                 lambda m: f"{what(m)}, ₹{m.dish.price}, in {m.eta_minutes} minutes")
    return options[:3]


def get_restaurant(db: Session, restaurant_id: str) -> Restaurant:
    restaurant = db.get(Restaurant, restaurant_id.strip().upper())
    if not restaurant:
        raise CommerceError("RESTAURANT_NOT_FOUND",
                            f"No restaurant has the id {restaurant_id!r}. Use search_restaurants to find one.")
    return restaurant


def get_dish(db: Session, dish_id: str) -> Dish:
    dish = db.get(Dish, dish_id.strip().upper())
    if not dish:
        raise CommerceError("DISH_NOT_FOUND",
                            f"No dish has the id {dish_id!r}. Use search_restaurants or get_menu to find one.")
    return dish
