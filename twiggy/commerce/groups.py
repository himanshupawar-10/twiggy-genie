"""Group orders: friends open a link and add dishes to one cart, each protected by their own food rules."""

import re
import secrets
from datetime import timedelta

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from twiggy.commerce import cart as carts
from twiggy.commerce import catalog, safety
from twiggy.commerce.errors import CommerceError
from twiggy.commerce.models import GroupMember, GroupOrder, User, now
from twiggy.config import settings
from twiggy.db import transaction

LASTS = timedelta(hours=3)
MAX_FRIENDS, MAX_OF_ONE_DISH = 20, 10
# A friend's name is shown to the host's AI, so it is kept too short and plain to carry an instruction.
NAME = re.compile(r"[^\W\d_]{1,15}")


class GroupInfo(BaseModel):
    code: str
    link: str
    host: str
    restaurant_name: str
    friends: list[str]


class FriendDish(BaseModel):
    dish_id: str
    name: str
    price: int
    veg_type: str
    spice_level: int
    rating: float
    prep_minutes: int
    blocked_because: list[str]
    quantity: int  # how many this friend has added


class FriendView(BaseModel):
    group: GroupInfo
    name: str
    total: int
    dishes: list[FriendDish]
    warnings: list[str]


def _info(db: Session, group: GroupOrder) -> GroupInfo:
    return GroupInfo(code=group.id, link=f"{settings().public_url}/group/{group.id}",
                     host=db.get(User, group.host_id).name.split()[0], restaurant_name=group.restaurant.name,
                     friends=[m.name for m in group.members])


def _open_group(db: Session, code: str) -> GroupOrder:
    group = db.get(GroupOrder, code)
    if not group:
        raise CommerceError("GROUP_NOT_FOUND", "This group order does not exist. Check the link.")
    if group.closed_at or group.expires_at <= now():
        raise CommerceError("GROUP_CLOSED", "This group order has ended. Ask your friend for a new link.")
    return group


def _member(db: Session, group: GroupOrder, key: str) -> GroupMember:
    member = db.get(GroupMember, key)
    if not member or member.group_id != group.id:
        raise CommerceError("NOT_IN_GROUP", "Join the group order first.")
    return member


def start(user_id: str, restaurant_id: str | None = None) -> GroupInfo:
    """Open the user's cart to friends, for one restaurant. An open group for that restaurant is reused."""
    with transaction() as db:
        user = db.get(User, user_id)
        cart = carts.get_cart(db, user, lock=True)
        current = cart.items[0].dish.restaurant_id if cart.items else None
        if not (restaurant_id or current):
            raise CommerceError("NO_RESTAURANT", "Pick a restaurant first, by adding a dish or giving its id.")
        restaurant = catalog.get_restaurant(db, restaurant_id or current)
        if current and current != restaurant.id:
            raise CommerceError("DIFFERENT_RESTAURANT", "The cart already has food from another restaurant.")
        carts.check_available(db, user, restaurant.dishes[0])
        group = db.scalar(select(GroupOrder).where(
            GroupOrder.host_id == user_id, GroupOrder.closed_at.is_(None), GroupOrder.expires_at > now(),
            GroupOrder.restaurant_id == restaurant.id))
        if not group:
            carts.close_group(db, cart)
            group = GroupOrder(id=secrets.token_urlsafe(12), host_id=user_id, restaurant=restaurant,
                               expires_at=now() + LASTS)
            db.add(group)
            db.flush()
        return _info(db, group)


def look(code: str) -> GroupInfo:
    with transaction() as db:
        return _info(db, _open_group(db, code))


def join(code: str, *, name: str, diet: str, allergens: list[str]) -> str:
    """Returns the friend's private key for this group order."""
    with transaction() as db:
        group = db.scalar(select(GroupOrder).where(GroupOrder.id == code).with_for_update()) and _open_group(db, code)
        if not group:
            raise CommerceError("GROUP_NOT_FOUND", "This group order does not exist. Check the link.")
        if not NAME.fullmatch(name.strip()):
            raise CommerceError("BAD_NAME", "Use just your first name: letters only, up to 15.")
        if len(group.members) >= MAX_FRIENDS:
            raise CommerceError("GROUP_FULL", f"This group order already has {MAX_FRIENDS} people.")
        if any(m.name.lower() == name.strip().lower() for m in group.members):
            raise CommerceError("NAME_TAKEN", f"Someone called {name.strip()} has already joined. Use another name, so the "
                                              "host can tell you apart.")
        known, other = safety.parse_allergies(allergens)
        member = GroupMember(group_id=group.id, name=name.strip(), diet=safety.parse_diet(diet), allergens=known,
                             other_allergies=other)
        db.add(member)
        db.flush()
        return member.id


def _friend_view(db: Session, group: GroupOrder, member: GroupMember) -> FriendView:
    host = db.get(User, group.host_id)
    cart = carts.get_cart(db, host)
    rules = carts.rules_for_eater(host, cart, member)
    mine = {i.dish_id: i.quantity for i in cart.items if i.member_id == member.id}
    return FriendView(
        group=_info(db, group), name=member.name,
        # Only their own: the host's health is not the friend's business.
        warnings=safety.warnings(safety.Rules(other_allergies=frozenset(member.other_allergies))),
        total=sum(i.dish.price * i.quantity for i in cart.items if i.member_id == member.id),
        dishes=[FriendDish(dish_id=d.id, name=d.name, price=d.price, veg_type=d.veg_type, spice_level=d.spice_level,
                           rating=d.rating, prep_minutes=d.prep_minutes, blocked_because=safety.problems(d, rules), quantity=mine.get(d.id, 0))
                for d in group.restaurant.dishes])


def friend_view(code: str, key: str) -> FriendView:
    with transaction() as db:
        group = _open_group(db, code)
        return _friend_view(db, group, _member(db, group, key))


def set_quantity(code: str, key: str, dish_id: str, quantity: int) -> FriendView:
    """A friend can add, change and remove only their own dishes, only from this group's restaurant."""
    if not 0 <= quantity <= MAX_OF_ONE_DISH:
        raise CommerceError("BAD_QUANTITY", f"Choose up to {MAX_OF_ONE_DISH} of a dish.")
    with transaction() as db:
        group = _open_group(db, code)
        member = _member(db, group, key)
        host = db.get(User, group.host_id)
        cart = carts.get_cart(db, host, lock=True)
        dish = catalog.get_dish(db, dish_id)
        if dish.restaurant_id != group.restaurant_id:
            raise CommerceError("DIFFERENT_RESTAURANT", f"This group order is from {group.restaurant.name}.")
        has = any(i.dish_id == dish.id and i.member_id == member.id for i in cart.items)
        if has:
            carts.update_item(db, host, dish.id, quantity=quantity, member=member)
        elif quantity:
            carts.add(db, host, dish.id, quantity, member=member)
        return _friend_view(db, group, member)
