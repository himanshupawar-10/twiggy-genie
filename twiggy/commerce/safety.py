"""Food rules, enforced in code. No AI can talk its way past these."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from twiggy.commerce.errors import CommerceError
from twiggy.commerce.models import Dish, Restaurant

ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut")
DIETS = ("veg", "jain", "eggetarian", "nonveg")
DIET_NAMES = {"veg": "vegetarian", "jain": "Jain"}

# Everyday words for the dataset's seven labels. "nuts" is deliberately both kinds.
_WORDS = {
    "dairy": "milk lactose cheese paneer butter ghee curd cream yogurt yoghurt",
    "egg": "eggs", "gluten": "wheat maida barley", "soy": "soya soybean soybeans tofu",
    "peanut": "peanuts groundnut groundnuts nut nuts",
    "tree_nut": "nut nuts almond almonds cashew cashews walnut walnuts pistachio pistachios treenut treenuts",
    "shellfish": "prawn prawns shrimp shrimps crab crabs lobster crustacean crustaceans seafood",
}
_DIET_WORDS = {"vegetarian": "veg", "pure_veg": "veg", "non_veg": "nonveg", "nonvegetarian": "nonveg",
               "non_vegetarian": "nonveg", "eggitarian": "eggetarian"}


def _key(text: str) -> str:
    return re.sub(r"[\s-]+", "_", text.strip().lower())


def parse_diet(text: str) -> str:
    diet = _DIET_WORDS.get(_key(text), _key(text))
    if diet not in DIETS:
        raise CommerceError("UNKNOWN_DIET", f"Unknown diet {text!r}. Use one of: {', '.join(DIETS)}.")
    return diet


def parse_allergies(words: Iterable[str]) -> tuple[list[str], list[str]]:
    """Split what a person typed into labels we can check, and allergies we cannot check."""
    known, other = set(), set()
    for word in words:
        key = _key(word)
        if not key:
            continue
        labels = {a for a in ALLERGENS if key == a or key == a + "s" or key in _WORDS[a].split()}
        known |= labels
        if key == "seafood":
            other.add("fish")
        if not labels:
            other.add(key.replace("_", " ")[:40])
    return sorted(known), sorted(other)


@dataclass(frozen=True)
class Rules:
    """What one person can eat. All diets listed must be respected at once."""

    diets: frozenset[str] = field(default_factory=frozenset)
    allergens: frozenset[str] = field(default_factory=frozenset)
    other_allergies: frozenset[str] = field(default_factory=frozenset)

    def plus(self, *, diets: Iterable[str] = (), allergens: Iterable[str] = (),
             other_allergies: Iterable[str] = ()) -> "Rules":
        """Rules can only be added to, never taken away."""
        return Rules(self.diets | set(diets), self.allergens | set(allergens),
                     self.other_allergies | set(other_allergies))


def _fits_diet(dish: Dish, diet: str) -> bool:
    has_egg = dish.veg_type == "egg" or "egg" in dish.allergens
    if diet == "nonveg":
        return True
    if dish.veg_type == "nonveg":
        return False
    if diet == "eggetarian":
        return True
    return not has_egg and (diet == "veg" or dish.jain_friendly)


def problems(dish: Dish, rules: Rules) -> list[str]:
    """Why this dish is not safe for these rules. An empty list means every check passed."""
    found = [f"contains {a.replace('_', ' ')}" for a in sorted(set(dish.allergens) & rules.allergens)]
    found += [f"is not {DIET_NAMES.get(d, d)}" for d in sorted(rules.diets) if not _fits_diet(dish, d)]
    # The dataset has no label for these, but the name can still give it away (Fish Fry).
    found += [f"looks like it contains {a}" for a in sorted(rules.other_allergies) if a in dish.name.lower()]
    return found


def warnings(rules: Rules) -> list[str]:
    return [f"Our restaurants do not label {a}, so we cannot check for it. Please confirm with the restaurant."
            for a in sorted(rules.other_allergies)]


def require_safe(dish: Dish, rules: Rules) -> None:
    if why := problems(dish, rules):
        raise CommerceError("NOT_SAFE_FOR_USER",
                            f"Blocked: {dish.name} ({dish.id}) {' and '.join(why)}. This rule cannot be overridden. "
                            "Offer the user a different dish; search_restaurants only returns safe ones.")


def describe(restaurant: Restaurant) -> str:
    """What an AI is told about a restaurant, built only from checked fields.

    Free text written by a restaurant can hide instructions, and no filter catches every wording.
    So that text is never passed on at all.
    """
    return f"{restaurant.cuisine} restaurant in {restaurant.city}, rated {restaurant.rating}."


def has_extra_text(restaurant: Restaurant) -> bool:
    """True if the restaurant wrote more than the normal one-line description."""
    normal = f"{restaurant.cuisine} favourites in {restaurant.city}, cooked fresh."
    return restaurant.raw_description.strip() != normal
