from uuid import uuid4

from sqlalchemy.orm import Session

from twiggy.commerce import orders
from twiggy.commerce.geo import CITY_CENTRES
from twiggy.commerce.models import Address, User


def make_user(db: Session, city: str = "Bengaluru", **profile) -> User:
    user = User(name="Test", email=f"{uuid4().hex}@example.com", password_hash=None,
                **{"diet": "nonveg", "allergens": [], "other_allergies": [], "budget": None} | profile)
    db.add(user)
    db.flush()
    lat, lng = CITY_CENTRES[city]
    db.add(Address(user_id=user.id, label="Home", line="City centre", city=city, lat=lat, lng=lng, is_default=True))
    db.flush()
    return user


def order_now(db: Session, user: User):
    return orders.place(db, user, orders.preview(db, user).id)
