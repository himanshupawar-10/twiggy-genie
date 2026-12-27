"""Orders and the clock that moves them along."""

import hashlib
import json
import secrets
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from twiggy.commerce import cart as carts
from twiggy.commerce import safety
from twiggy.commerce.errors import CommerceError
from twiggy.commerce.models import Address, Cart, Confirmation, GroupOrder, Order, User, now

# Seconds after ordering at which each stage begins. Sped up so a whole order takes four minutes.
STAGES = [("PLACED", 0), ("ACCEPTED", 30), ("PREPARING", 60), ("OUT_FOR_DELIVERY", 150), ("DELIVERED", 240)]
CONFIRMATION_MINUTES = 10
SECOND_YES_ABOVE = 2000  # rupees
CANCEL_SECONDS = dict(STAGES)["PREPARING"]


def status(order: Order, at: datetime | None = None) -> str:
    """The stage is worked out from the time, so nothing can get stuck if a server restarts."""
    if order.cancelled_at:
        return "CANCELLED"
    age = ((at or now()) - order.placed_at).total_seconds()
    return next((name for name, start in reversed(STAGES) if age >= start), "PLACED")


def timeline(order: Order) -> list[dict]:
    """When each stage happened. A cancelled order stops where it was."""
    end = order.cancelled_at or now()
    done = [{"status": name, "at": order.placed_at + timedelta(seconds=start)} for name, start in STAGES
            if order.placed_at + timedelta(seconds=start) <= end]
    return done + ([{"status": "CANCELLED", "at": order.cancelled_at}] if order.cancelled_at else [])


def cancel_seconds_left(order: Order) -> int:
    if order.cancelled_at:
        return 0
    return max(0, int(CANCEL_SECONDS - (now() - order.placed_at).total_seconds()))


def check_cart(db: Session, user: User, cart: Cart) -> None:
    """Everything that must be true to order this cart. Run at preview and again when ordering."""
    if not cart.items:
        raise CommerceError("EMPTY_CART", "The cart is empty. Add a dish first.")
    for item in cart.items:
        safety.require_safe(item.dish, carts.rules_for_eater(user, cart, item.member))
        carts.check_available(db, user, item.dish)
    total = carts.cart_total(cart)
    if cart.max_total is not None and total > cart.max_total:
        raise CommerceError("OVER_PRICE_LIMIT", f"The cart is ₹{total}, over the ₹{cart.max_total} limit the user gave "
                                                "for this order. Change the cart, or ask the user for a new limit.")


def budget_warning(user: User, cart: Cart) -> str | None:
    """The profile budget is a usual amount, not a hard limit, so going over it is pointed out."""
    total = carts.cart_total(cart)
    if user.budget and total > user.budget:
        return f"₹{total} is above the usual budget of ₹{user.budget}. Tell the user before they confirm."
    return None


def fingerprint(cart: Cart, address: Address) -> str:
    """Changes if anything the user approved changes: dishes, quantities, prices or address."""
    approved = {"items": sorted([i.dish_id, i.quantity, i.dish.price, i.member_id or ""] for i in cart.items),
                "address": [address.line, address.city, address.lat, address.lng]}
    return hashlib.sha256(json.dumps(approved).encode()).hexdigest()


def preview(db: Session, user: User) -> Confirmation:
    """Check the cart and issue the one id that can order exactly this cart."""
    cart = carts.get_cart(db, user, lock=True)
    check_cart(db, user, cart)
    # Only the newest preview counts.
    db.execute(update(Confirmation).where(Confirmation.user_id == user.id, Confirmation.state == "WAITING")
               .values(state="REPLACED"))
    confirmation = Confirmation(
        id="CONF-" + secrets.token_urlsafe(18), user_id=user.id, total=carts.cart_total(cart), state="WAITING",
        fingerprint=fingerprint(cart, carts.default_address(db, user)),
        created_at=now(), expires_at=now() + timedelta(minutes=CONFIRMATION_MINUTES))
    db.add(confirmation)
    db.flush()
    return confirmation


def place(db: Session, user: User, confirmation_id: str, second_confirmation: bool = False) -> Order | None:
    """The only way an order can be created.

    Above ₹2,000 the first call orders nothing: it records the first yes and returns None. Only a later call
    with second_confirmation=True orders. A plain retry of the first call never counts as the second yes.
    """
    # The cart is always locked first, here and in preview, so the two can never wait for each other.
    # The lock also means two requests with the same id are handled one after the other.
    cart = carts.get_cart(db, user, lock=True)
    confirmation = db.scalar(select(Confirmation).where(
        Confirmation.id == confirmation_id.strip(), Confirmation.user_id == user.id).with_for_update())
    again = "Call preview_order, show the user the new preview, and wait for their yes."
    if not confirmation:
        raise CommerceError("INVALID_CONFIRMATION", f"Nothing was ordered: this confirmation id is not valid. {again}")
    if confirmation.state == "USED":
        raise CommerceError("ALREADY_ORDERED", f"This confirmation was already used for order {confirmation.order_id}. "
                                               "Nothing new was ordered. Use track_order to follow it.")
    if confirmation.state == "REPLACED":
        raise CommerceError("INVALID_CONFIRMATION", f"Nothing was ordered: a newer preview replaced this one. {again}")
    if confirmation.expires_at <= now():
        raise CommerceError("CONFIRMATION_EXPIRED", f"Nothing was ordered: this confirmation has expired. {again}")

    address = carts.default_address(db, user)
    if fingerprint(cart, address) != confirmation.fingerprint:
        raise CommerceError("CART_CHANGED", f"Nothing was ordered: the cart or address changed after the preview. {again}")
    check_cart(db, user, cart)

    if confirmation.total > SECOND_YES_ABOVE and not (second_confirmation and confirmation.first_yes_at):
        confirmation.first_yes_at = confirmation.first_yes_at or now()
        return None

    order = Order(
        id="ORD-" + secrets.token_hex(4).upper(),
        user_id=user.id,
        restaurant=cart.items[0].dish.restaurant,
        items=[{"dish_id": i.dish_id, "name": i.dish.name, "veg_type": i.dish.veg_type, "quantity": i.quantity,
                "price": i.dish.price, "for_person": i.member and i.member.name} for i in cart.items],
        address={"label": address.label, "line": address.line, "city": address.city},
        total=confirmation.total,
        eta_minutes=carts.cart_eta(cart, address),
        placed_at=now(),
    )
    db.add(order)
    db.flush()
    confirmation.state, confirmation.order_id = "USED", order.id
    carts.clear(db, cart)
    db.execute(update(GroupOrder).where(GroupOrder.host_id == user.id, GroupOrder.closed_at.is_(None))
               .values(closed_at=now()))
    return order


def get_order(db: Session, user: User, order_id: str | None = None, *, lock: bool = False) -> Order:
    """The user's own order, or their latest one. Other people's orders look like they do not exist."""
    query = select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(1)
    if order_id:
        query = query.where(Order.id == order_id.strip().upper())
    order = db.scalar(query.with_for_update() if lock else query)
    if not order:
        raise CommerceError("ORDER_NOT_FOUND", f"No order {order_id} found." if order_id else "No orders yet.")
    return order


def history(db: Session, user: User, limit: int = 10) -> list[Order]:
    return list(db.scalars(select(Order).where(Order.user_id == user.id)
                           .order_by(Order.placed_at.desc()).limit(limit)))


def cancel(db: Session, user: User, order_id: str) -> Order:
    order = get_order(db, user, order_id, lock=True)
    current = status(order)
    if current == "CANCELLED":
        raise CommerceError("ALREADY_CANCELLED", f"Order {order.id} is already cancelled.")
    if current not in ("PLACED", "ACCEPTED"):
        raise CommerceError("TOO_LATE_TO_CANCEL",
                            f"Order {order.id} is {current.replace('_', ' ').lower()}, so it can no longer be cancelled.")
    order.cancelled_at = now()
    db.flush()
    return order
