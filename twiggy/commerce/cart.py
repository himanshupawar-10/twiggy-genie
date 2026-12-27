"""The cart: one per user, one restaurant at a time, and never an unsafe dish."""

from collections.abc import Iterable

from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from twiggy.commerce import safety
from twiggy.commerce.catalog import get_dish
from twiggy.commerce.errors import CommerceError
from twiggy.commerce.geo import distance_km, travel_minutes
from twiggy.commerce.models import Address, Cart, CartItem, Dish, GroupMember, GroupOrder, User, now

MAX_QUANTITY = 50
ORDER_RULES_LAST = timedelta(hours=6)  # rules said for one order, if that order is never placed


def profile_rules(user: User) -> safety.Rules:
    return safety.Rules(frozenset([user.diet]), frozenset(user.allergens), frozenset(user.other_allergies))


def rules_for(user: User, cart: Cart) -> safety.Rules:
    """The profile, plus anything stricter the user said for this order."""
    return profile_rules(user).plus(diets=cart.extra_diets, allergens=cart.extra_allergens,
                                    other_allergies=cart.extra_other_allergies)


def rules_for_eater(user: User, cart: Cart, member: GroupMember | None) -> safety.Rules:
    """The rules for one dish, which depend on who will eat it.

    A friend's dish must suit the friend, and must also avoid the host's allergies, because group food gets shared.
    """
    host = rules_for(user, cart)
    if not member:
        return host
    return safety.Rules(frozenset([member.diet]), host.allergens | set(member.allergens),
                        host.other_allergies | set(member.other_allergies))


def add_rules(db: Session, user: User, cart: Cart, *, avoid: Iterable[str] = (), diet: str | None = None,
              max_total: int | None = None) -> None:
    """Remember rules said in chat for this order. They can tighten the profile, never loosen it."""
    allergens, other = safety.parse_allergies(avoid)
    cart.extra_allergens = sorted(set(cart.extra_allergens) | set(allergens))
    cart.extra_other_allergies = sorted(set(cart.extra_other_allergies) | set(other))
    if diet:
        cart.extra_diets = sorted(set(cart.extra_diets) | {safety.parse_diet(diet)})
    if max_total is not None:
        if max_total < 1:
            raise CommerceError("BAD_LIMIT", "The price limit must be at least ₹1.")
        cart.max_total = max_total
    if avoid or diet or max_total is not None:
        cart.rules_at = now()
    db.flush()


def get_cart(db: Session, user: User, *, lock: bool = False) -> Cart:
    query = select(Cart).where(Cart.user_id == user.id)
    cart = db.scalar(query.with_for_update() if lock else query)
    if not cart:
        # Several first calls can arrive together, so let the database settle who creates it.
        db.execute(insert(Cart).values(user_id=user.id).on_conflict_do_nothing(index_elements=["user_id"]))
        cart = db.scalar(query.with_for_update() if lock else query)
    if cart.rules_at and cart.rules_at < now() - ORDER_RULES_LAST:
        forget_order_rules(cart)
    return cart


def forget_order_rules(cart: Cart) -> None:
    cart.extra_allergens, cart.extra_other_allergies, cart.extra_diets = [], [], []
    cart.max_total = cart.rules_at = None


def close_group(db: Session, cart: Cart, *, unless_from: str | None = None) -> None:
    """End the link friends use. Called whenever the ticket they were adding to is gone, not when a dish is removed."""
    query = update(GroupOrder).where(GroupOrder.host_id == cart.user_id, GroupOrder.closed_at.is_(None))
    if unless_from:
        query = query.where(GroupOrder.restaurant_id != unless_from)
    db.execute(query.values(closed_at=now()))


def default_address(db: Session, user: User) -> Address:
    address = db.scalar(select(Address).where(Address.user_id == user.id).order_by(Address.is_default.desc()))
    if not address:
        raise CommerceError("NO_ADDRESS", "Add a delivery address to your Twiggy profile first.")
    return address


def cart_total(cart: Cart) -> int:
    return sum(i.dish.price * i.quantity for i in cart.items)


def cart_eta(cart: Cart, address: Address) -> int | None:
    """Dishes cook side by side, so the slowest one decides, plus the ride."""
    if not cart.items:
        return None
    r = cart.items[0].dish.restaurant
    return (max(i.dish.prep_minutes for i in cart.items)
            + travel_minutes(distance_km(address.lat, address.lng, r.lat, r.lng)))


def check_quantity(quantity: int, *, lowest: int = 1) -> None:
    if not lowest <= quantity <= MAX_QUANTITY:
        raise CommerceError("BAD_QUANTITY", f"Quantity must be between {lowest} and {MAX_QUANTITY}.")


def check_available(db: Session, user: User, dish: Dish) -> None:
    r = dish.restaurant
    if not r.is_open:
        raise CommerceError("RESTAURANT_CLOSED", f"{r.name} is closed and cannot take orders. Pick another restaurant.")
    city = default_address(db, user).city
    if r.city != city:
        raise CommerceError("OUT_OF_AREA", f"{r.name} is in {r.city}, but you are in {city}. Pick a restaurant in {city}.")


def add(db: Session, user: User, dish_id: str, quantity: int = 1, *, start_new_cart: bool = False,
        member: GroupMember | None = None) -> Cart:
    check_quantity(quantity)
    cart = get_cart(db, user, lock=True)
    dish = get_dish(db, dish_id)
    safety.require_safe(dish, rules_for_eater(user, cart, member))
    check_available(db, user, dish)

    if cart.items and cart.items[0].dish.restaurant_id != dish.restaurant_id:
        if not start_new_cart:
            raise CommerceError(
                "DIFFERENT_RESTAURANT",
                f"Your cart has food from {cart.items[0].dish.restaurant.name}. One order can only come from one "
                f"restaurant. Ask the user: keep this cart, or start a new one with {dish.restaurant.name}? "
                "To start a new one, call again with start_new_cart=true.")
        cart.items.clear()
        db.flush()
    if not member:
        close_group(db, cart, unless_from=dish.restaurant_id)  # the host has moved to another restaurant

    same = next((i for i in cart.items if i.dish_id == dish.id and i.member is member), None)
    if same:
        check_quantity(same.quantity + quantity)
        same.quantity += quantity
    else:
        cart.items.append(CartItem(dish=dish, dish_id=dish.id, quantity=quantity, member=member,
                                   member_id=member and member.id))
    db.flush()
    return cart


def update_item(db: Session, user: User, dish_id: str, *, quantity: int | None = None,
                swap_to_dish_id: str | None = None, member: GroupMember | None = None,
                for_person: str | None = None) -> Cart:
    """Change how many, remove (quantity 0), or swap one dish for another.

    A friend can change only their own dishes. The host can change anyone's: the friend named in for_person, or else
    their own first.
    """
    cart = get_cart(db, user, lock=True)
    same_dish = [i for i in cart.items if i.dish_id == dish_id.strip().upper()]
    own = [i for i in same_dish if i.member is member]
    if for_person and not member:
        own = same_dish = [i for i in same_dish if i.member and i.member.name.lower() == for_person.strip().lower()]
    item = next(iter(own or (same_dish if not member else [])), None)
    if not item:
        whose = f" for {for_person}" if for_person else ""
        raise CommerceError("NOT_IN_CART", f"{dish_id} is not in the cart{whose}. Use view_cart to see what is.")
    if quantity is None and swap_to_dish_id is None:
        raise CommerceError("NOTHING_TO_CHANGE", "Give a new quantity, a dish to swap to, or both.")
    if quantity is not None:
        check_quantity(quantity, lowest=0)

    if quantity == 0:
        cart.items.remove(item)
    elif swap_to_dish_id:
        new = get_dish(db, swap_to_dish_id)
        if new.restaurant_id != item.dish.restaurant_id:
            raise CommerceError("DIFFERENT_RESTAURANT", "A swap must be a dish from the same restaurant.")
        # Check the new dish before removing the old one, so a refused swap changes nothing.
        safety.require_safe(new, rules_for_eater(user, cart, item.member))
        check_available(db, user, new)
        wanted = quantity or item.quantity
        eater = item.member
        cart.items.remove(item)
        db.flush()
        return add(db, user, new.id, wanted, member=eater)
    else:
        item.quantity = quantity
    db.flush()
    return cart


def clear(db: Session, cart: Cart) -> None:
    """Start over: the ticket was ordered, or the user threw it away."""
    cart.items.clear()
    forget_order_rules(cart)
    close_group(db, cart)
    db.flush()
