"""Everything a user can do, in one place. The website API and the MCP server both call these functions,
so the same rules apply whichever door someone comes through."""

from collections import Counter
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from twiggy.commerce import cart as carts
from twiggy.commerce import catalog, orders, safety
from twiggy.commerce.catalog import Filters, Match
from twiggy.commerce.errors import CommerceError
from twiggy.commerce.geo import distance_km, travel_minutes
from twiggy.commerce.models import Cart, Dish, Order, Restaurant, User
from twiggy.db import transaction

VegType = Literal["veg", "egg", "nonveg"]
Status = Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]


class DishView(BaseModel):
    dish_id: str = Field(description="Use this id in add_to_cart, for example D0001")
    name: str
    price: int = Field(description="Price of one, in rupees")
    veg_type: VegType
    jain_friendly: bool
    spice_level: int = Field(description="0 (none) to 5 (very hot)")
    allergens: list[str]
    rating: float
    eta_minutes: int = Field(description="Cooking plus travel time to the user's address")


class RestaurantView(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    description: str
    rating: float
    distance_km: float
    open_hours: str = Field(description="Usual hours, for information only")
    is_open: bool = Field(description="Whether it takes orders right now. This decides, even when the usual hours differ")


class RestaurantMatch(RestaurantView):
    matching_dishes: list[DishView] = Field(description="The best matching dishes here, all safe for this user")
    matching_dish_count: int


class ClosestDish(DishView):
    restaurant_id: str
    restaurant_name: str
    different: str = Field(description="How this differs from what was asked. Always tell the user")


class SearchResult(BaseModel):
    restaurants: list[RestaurantMatch]
    total_matching_dishes: int
    hidden_as_unsafe: int = Field(description="Dishes that matched but break the user's diet or allergies")
    closest: list[ClosestDish] = Field(
        description="Only when nothing matches: nearby options, safe for the user, that miss one condition")
    also_here: list[str] = Field(
        description="Only when nothing matches: names of safe dishes here that meet all the other conditions")
    notes: list[str] = Field(description="Things to tell the user or take into account")


class MenuDish(DishView):
    safe_for_user: bool
    blocked_because: list[str]


class MenuResult(BaseModel):
    restaurant: RestaurantView
    can_order: bool
    dishes: list[MenuDish]
    notes: list[str]


class CartLine(BaseModel):
    dish_id: str
    name: str
    veg_type: VegType | None = None
    quantity: int
    price: int
    line_total: int
    for_person: str | None = Field(default=None, description="The friend who added this in a group order")


class CartView(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[CartLine]
    total: int = Field(description="Full amount in rupees. There are no extra fees")
    eta_minutes: int | None
    diets_applied: list[str]
    allergens_avoided: list[str]
    price_limit: int | None
    safety_checks: list[str] = Field(description="Checks done in code on this exact cart, all passed")
    warnings: list[str]


class AddressView(BaseModel):
    label: str
    line: str
    city: str


class PreviewResult(BaseModel):
    confirmation_id: str = Field(description="Pass this to place_order, only after the user says yes")
    expires_at: datetime
    cart: CartView
    deliver_to: AddressView
    needs_second_confirmation: bool = Field(description="True above 2,000 rupees: the user must say yes twice")
    good_to_know: str = Field(description="How payment and cancelling work")
    next_step: str


class TimelineEntry(BaseModel):
    status: Status
    at: datetime


class OrderView(BaseModel):
    order_id: str
    status: Status
    restaurant_name: str
    items: list[CartLine]
    total: int
    deliver_to: AddressView
    placed_at: datetime
    eta_minutes: int = Field(description="Realistic delivery estimate given when the order was placed")
    timeline: list[TimelineEntry]
    can_cancel: bool
    cancel_seconds_left: int


class ProfileView(BaseModel):
    name: str
    diet: str
    allergens: list[str]
    unlabelled_allergies: list[str] = Field(description="Allergies our restaurants do not label, so we cannot check")
    budget: int | None = Field(description="Usual amount per order in rupees; going over it only needs a mention")
    deliver_to: AddressView


class UsualDish(BaseModel):
    dish_id: str
    name: str
    restaurant_name: str
    times_ordered: int


class HistoryResult(BaseModel):
    orders: list[OrderView]
    usual: UsualDish | None = Field(description="The dish ordered most often, if ordered at least twice")


# ---------- turning rows into views ----------

def _dish(dish: Dish, eta: int) -> dict:
    return {"dish_id": dish.id, "name": dish.name, "price": dish.price, "veg_type": dish.veg_type,
            "jain_friendly": dish.jain_friendly, "spice_level": dish.spice_level, "allergens": dish.allergens,
            "rating": dish.rating, "eta_minutes": eta}


def _restaurant(r: Restaurant, km: float) -> dict:
    return {"restaurant_id": r.id, "name": r.name, "cuisine": r.cuisine, "description": safety.describe(r),
            "rating": r.rating, "distance_km": km, "open_hours": r.open_hours, "is_open": r.is_open}


def _safety_checks(user: User, cart: Cart, rules: safety.Rules) -> list[str]:
    """The safety receipt. Each line is a check that ran on these dishes, worded no stronger than the data allows."""
    if not cart.items or any(
            safety.problems(i.dish, carts.rules_for_eater(user, cart, i.member)) for i in cart.items):
        return []
    diets = {"veg": "vegetarian", "jain": "Jain friendly", "eggetarian": "vegetarian or egg"}
    whose = "Every dish of yours" if any(i.member for i in cart.items) else "Every dish"
    checks = [f"{whose} is marked {diets[d]}" for d in sorted(rules.diets) if d in diets]
    checks += [f"No {a.replace('_', ' ')} listed in any dish" for a in sorted(rules.allergens)]
    friends = {i.member.id: i.member.name for i in cart.items if i.member}
    checks += [f"{name}'s dishes fit {name}'s own diet and allergies" for name in friends.values()]
    total = carts.cart_total(cart)
    if cart.max_total and total <= cart.max_total:
        checks.append(f"₹{total} is within your ₹{cart.max_total} limit")
    return checks


def _cart(db: Session, user: User, cart: Cart) -> CartView:
    rules = carts.rules_for(user, cart)
    r = cart.items[0].dish.restaurant if cart.items else None
    budget = orders.budget_warning(user, cart)
    return CartView(
        restaurant_id=r and r.id, restaurant_name=r and r.name,
        items=[CartLine(dish_id=i.dish_id, name=i.dish.name, veg_type=i.dish.veg_type, quantity=i.quantity, price=i.dish.price,
                        line_total=i.dish.price * i.quantity, for_person=i.member and i.member.name) for i in cart.items],
        total=carts.cart_total(cart), eta_minutes=carts.cart_eta(cart, carts.default_address(db, user)),
        diets_applied=sorted(rules.diets), allergens_avoided=sorted(rules.allergens | rules.other_allergies),
        price_limit=cart.max_total, safety_checks=_safety_checks(user, cart, rules), warnings=([budget] if budget else []) + safety.warnings(rules))


def _order(order: Order) -> OrderView:
    left = orders.cancel_seconds_left(order)
    return OrderView(
        order_id=order.id, status=orders.status(order), restaurant_name=order.restaurant.name,
        items=[CartLine(**i, line_total=i["price"] * i["quantity"]) for i in order.items],
        total=order.total, deliver_to=AddressView(**order.address), placed_at=order.placed_at,
        eta_minutes=order.eta_minutes, timeline=orders.timeline(order), can_cancel=left > 0, cancel_seconds_left=left)


def _user(db: Session, user_id: str) -> User:
    user = db.get(User, user_id)
    if not user:
        raise CommerceError("USER_NOT_FOUND", "This account no longer exists.")
    return user


# ---------- what a user can do ----------

def search(user_id: str, filters: Filters, *, avoid: list[str] = (), diet: str | None = None,
           limit: int = 5) -> SearchResult:
    with transaction() as db:
        user = _user(db, user_id)
        address = carts.default_address(db, user)
        filters = catalog.understand(filters)
        allergens, other = safety.parse_allergies([*avoid, *filters.avoid])
        rules = carts.rules_for(user, carts.get_cart(db, user)).plus(
            diets=[safety.parse_diet(d) for d in (diet, filters.diet) if d], allergens=allergens, other_allergies=other)
        found, hidden = catalog.search(db, address, filters, rules)

        by_restaurant: dict[str, list[Match]] = {}
        for m in found:
            by_restaurant.setdefault(m.restaurant.id, []).append(m)
        notes = safety.warnings(rules)
        named = [r for r in db.scalars(select(Restaurant)) if filters.query.lower() in r.name.lower()] if filters.query else []
        notes += [f"{r.name} is closed right now." for r in named if r.city == address.city and not r.is_open]
        others = [] if found else catalog.also_here(db, address, filters, rules)
        near = [] if found else catalog.closest(db, address, filters, rules)
        if not found:
            if hidden:
                notes.append(f"{hidden} dishes match, but none is safe for this user.")
            elif filters.query or filters.cuisine:
                notes.append(_why_nothing(db, address.city, filters, named))
            notes.append("Tell the user plainly, and offer something from closest or also_here. Do not order it without asking.")
        return SearchResult(
            restaurants=[RestaurantMatch(**_restaurant(ms[0].restaurant, ms[0].km), matching_dish_count=len(ms),
                                         matching_dishes=[DishView(**_dish(m.dish, m.eta_minutes)) for m in ms[:3]])
                         for ms in list(by_restaurant.values())[:max(1, min(limit, 10))]],
            total_matching_dishes=len(found), hidden_as_unsafe=hidden, notes=notes, also_here=others,
            closest=[ClosestDish(**_dish(m.dish, m.eta_minutes), restaurant_id=m.restaurant.id,
                                 restaurant_name=m.restaurant.name, different=different) for m, different in near])


def _why_nothing(db: Session, city: str, filters: Filters, named: list[Restaurant]) -> str:
    """Says whether trying other words or filters could help, so an AI does not search again and again."""
    wanted = filters.query or filters.cuisine
    kitchens = catalog.kitchens_for(db, filters)
    open_here = set(db.scalars(select(Restaurant.cuisine).where(Restaurant.city == city, Restaurant.is_open)))
    if kitchens and not kitchens & open_here:
        return (f"No open restaurant in {city} serves {' or '.join(sorted(kitchens))}, at any price or time. "
                "Searching for similar words will not help.")
    if not kitchens and not named:
        return f"Twiggy has no dish and no restaurant called {wanted!r} in any city."
    return f"Nothing in {city} matches {wanted!r} with these filters."


def menu(user_id: str, restaurant_id: str) -> MenuResult:
    with transaction() as db:
        user = _user(db, user_id)
        r = catalog.get_restaurant(db, restaurant_id)
        address = carts.default_address(db, user)
        rules = carts.rules_for(user, carts.get_cart(db, user))
        km = distance_km(address.lat, address.lng, r.lat, r.lng)
        can_order = r.is_open and r.city == address.city
        notes = safety.warnings(rules)
        if not r.is_open:
            notes.append(f"{r.name} is closed and cannot take orders.")
        elif not can_order:
            notes.append(f"{r.name} is in {r.city}, but the user is in {address.city}.")
        dishes = [MenuDish(**_dish(d, d.prep_minutes + travel_minutes(km)), safe_for_user=not why, blocked_because=why)
                  for d in r.dishes for why in [safety.problems(d, rules)]]
        return MenuResult(restaurant=RestaurantView(**_restaurant(r, round(km, 1))), can_order=can_order,
                          dishes=dishes, notes=notes)


def add_to_cart(user_id: str, dish_id: str, quantity: int = 1, *, start_new_cart: bool = False,
                avoid: list[str] = (), diet: str | None = None, max_total: int | None = None) -> CartView:
    with transaction() as db:
        user = _user(db, user_id)
        cart = carts.get_cart(db, user, lock=True)
        if start_new_cart:
            cart.max_total = None  # a price limit was for the old cart; allergies and diets stay
        carts.add_rules(db, user, cart, avoid=avoid, diet=diet, max_total=max_total)
        return _cart(db, user, carts.add(db, user, dish_id, quantity, start_new_cart=start_new_cart))


def update_cart_item(user_id: str, dish_id: str, *, quantity: int | None = None,
                     swap_to_dish_id: str | None = None, for_person: str | None = None) -> CartView:
    with transaction() as db:
        user = _user(db, user_id)
        return _cart(db, user, carts.update_item(db, user, dish_id, quantity=quantity, swap_to_dish_id=swap_to_dish_id,
                                                 for_person=for_person))


def view_cart(user_id: str) -> CartView:
    with transaction() as db:
        user = _user(db, user_id)
        return _cart(db, user, carts.get_cart(db, user))


def clear_cart(user_id: str) -> CartView:
    """Empties the cart and forgets rules said for that order. Only the website offers this, never an AI."""
    with transaction() as db:
        user = _user(db, user_id)
        cart = carts.get_cart(db, user, lock=True)
        carts.clear(db, cart)
        return _cart(db, user, cart)


def order_again(user_id: str, order_id: str) -> CartView:
    """Put an earlier order back in the cart, at today's prices. All of it, or an error saying which dish cannot come.

    Nothing is ordered: it needs a new preview and a new yes, like any cart. Friends' dishes are left out.
    """
    with transaction() as db:
        user = _user(db, user_id)
        cart = carts.get_cart(db, user, lock=True)
        mine = [i for i in orders.get_order(db, user, order_id).items if not i.get("for_person")]
        if not mine:
            raise CommerceError("NOTHING_TO_REPEAT", "Every dish in that order was chosen by a friend.")
        cart.items.clear()
        cart.max_total = None  # a price limit was for the old cart; allergies and diets stay
        carts.close_group(db, cart)
        db.flush()
        for item in mine:
            carts.add(db, user, item["dish_id"], item["quantity"])
        return _cart(db, user, cart)


def preview_order(user_id: str, *, max_total: int | None = None) -> PreviewResult:
    with transaction() as db:
        user = _user(db, user_id)
        cart = carts.get_cart(db, user, lock=True)
        carts.add_rules(db, user, cart, max_total=max_total)
        confirmation = orders.preview(db, user)
        address = carts.default_address(db, user)
        twice = confirmation.total > orders.SECOND_YES_ABOVE
        return PreviewResult(
            confirmation_id=confirmation.id, expires_at=confirmation.expires_at, cart=_cart(db, user, cart),
            deliver_to=AddressView(label=address.label, line=address.line, city=address.city),
            needs_second_confirmation=twice,
            good_to_know="Twiggy is a demo, so no payment is taken. The order can be cancelled for "
                         f"{orders.CANCEL_SECONDS} seconds after it is placed.",
            next_step="Nothing is ordered yet. Show the user the items, total, address and any warnings, and wait for "
                      "their yes. Then call place_order with this confirmation_id."
                      + (" This order is above ₹2,000, so it takes two yeses. Call place_order after the first one: it "
                         "orders nothing, records that yes, and tells you to ask again. Do not collect both before calling."
                         if twice else ""))


def place_order(user_id: str, confirmation_id: str, second_confirmation: bool = False) -> OrderView:
    with transaction() as db:
        order = orders.place(db, _user(db, user_id), confirmation_id, second_confirmation)
        view = order and _order(order)
    if not view:  # raised after saving, so the first yes is remembered
        raise CommerceError("SECOND_CONFIRMATION_REQUIRED",
                            "Nothing was ordered yet. This order is above ₹2,000, so ask the user once more if they are "
                            "sure. If they say yes again, call place_order with the same confirmation_id and "
                            "second_confirmation=true.")
    return view


def track_order(user_id: str, order_id: str | None = None) -> OrderView:
    with transaction() as db:
        return _order(orders.get_order(db, _user(db, user_id), order_id))


def orders_now(user_id: str, order_ids: set[str]) -> dict[str, OrderView]:
    """These orders as they stand now, for a page that saved how they looked earlier."""
    with transaction() as db:
        found = db.scalars(select(Order).where(Order.user_id == user_id, Order.id.in_(order_ids)))
        return {order.id: _order(order) for order in found}


def cancel_order(user_id: str, order_id: str) -> OrderView:
    with transaction() as db:
        return _order(orders.cancel(db, _user(db, user_id), order_id))


def profile(user_id: str) -> ProfileView:
    with transaction() as db:
        user = _user(db, user_id)
        address = carts.default_address(db, user)
        return ProfileView(name=user.name, diet=user.diet, allergens=user.allergens,
                           unlabelled_allergies=user.other_allergies, budget=user.budget,
                           deliver_to=AddressView(label=address.label, line=address.line, city=address.city))


def order_history(user_id: str, limit: int = 5) -> HistoryResult:
    with transaction() as db:
        past = orders.history(db, _user(db, user_id), 50)
        # Count orders, not portions: one big party order is not a habit.
        counts = Counter((i["dish_id"], i["name"], o.restaurant.name) for o in past if not o.cancelled_at
                         for i in o.items if not i.get("for_person"))
        top = counts.most_common(1)
        usual = None
        if top and top[0][1] >= 2:
            (dish_id, name, restaurant), times = top[0]
            usual = UsualDish(dish_id=dish_id, name=name, restaurant_name=restaurant, times_ordered=times)
        return HistoryResult(orders=[_order(o) for o in past[:max(1, min(limit, 20))]], usual=usual)
