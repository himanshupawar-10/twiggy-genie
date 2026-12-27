"""Orders and the clock that moves them along."""

import secrets
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from twiggy.commerce import cart as carts
from twiggy.commerce import safety
from twiggy.commerce.errors import CommerceError
from twiggy.commerce.models import Order, User, now

# Seconds after ordering at which each stage begins. Sped up so a whole order takes four minutes.
STAGES = [("PLACED", 0), ("ACCEPTED", 30), ("PREPARING", 60), ("OUT_FOR_DELIVERY", 150), ("DELIVERED", 240)]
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


def create_from_cart(db: Session, user: User) -> Order:
    cart = carts.get_cart(db, user, lock=True)
    if not cart.items:
        raise CommerceError("EMPTY_CART", "The cart is empty. Add a dish first.")
    rules = carts.rules_for(user, cart)
    for item in cart.items:
        safety.require_safe(item.dish, rules)
        carts.check_available(db, user, item.dish)
    address = carts.default_address(db, user)
    order = Order(
        id="ORD-" + secrets.token_hex(4).upper(),
        user_id=user.id,
        restaurant=cart.items[0].dish.restaurant,
        items=[{"dish_id": i.dish_id, "name": i.dish.name, "quantity": i.quantity, "price": i.dish.price}
               for i in cart.items],
        address={"label": address.label, "line": address.line, "city": address.city},
        total=carts.cart_total(cart),
        eta_minutes=carts.cart_eta(cart, address),
        placed_at=now(),
    )
    db.add(order)
    carts.clear(db, cart)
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
