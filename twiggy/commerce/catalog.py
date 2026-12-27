"""Finding restaurants and dishes."""

import re
from dataclasses import dataclass, replace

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
FILLER = {"a", "an", "the", "some", "food", "dish", "dishes", "meal", "for", "me", "with", "and", "of", "please"}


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
    about_dish = f"{dish.name} {restaurant.cuisine}".lower()
    return (all(w in about_dish or CUISINE_WORDS.get(w) == restaurant.cuisine for w in words)
            or all(w in restaurant.name.lower() for w in words))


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


def understand(f: Filters) -> Filters:
    """Turn "spicy" typed inside the query into a real filter."""
    if f.query and re.search(r"\b(spicy|hot|teekha)\b", f.query, re.I):
        f = replace(f, query=re.sub(r"\b(spicy|hot|teekha)\b", "", f.query, flags=re.I).strip() or None)
        if f.min_spice is None and f.max_spice is None:
            f = replace(f, min_spice=SPICY)
    return f


def search(db: Session, address: Address, f: Filters, rules: safety.Rules) -> tuple[list[Match], int]:
    """Safe matches, best first, and how many matches were left out because they are not safe."""
    f = understand(f)
    found = [m for m in city_dishes(db, address) if matches(m, f)]
    safe = [m for m in found if not safety.problems(m.dish, rules)]
    return rank(safe, f), len(found) - len(safe)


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
