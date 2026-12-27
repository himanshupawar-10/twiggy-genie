"""Accounts, food profiles, addresses and tokens."""

import hashlib
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from twiggy.commerce import safety
from twiggy.commerce.errors import CommerceError
from twiggy.commerce.geo import AREAS, CITY_CENTRES, city_name, distance_km
from twiggy.commerce.models import Address, Token, User, now

_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash("nobody has this password")

SESSION, APP_TOKEN, EVAL_TOKEN = timedelta(days=14), timedelta(days=90), timedelta(days=7)
MAX_WRONG_PASSWORDS, LOCK_MINUTES = 5, 5
EVAL_USERS_PER_HOUR = 1000


def set_profile(user: User, *, diet: str, allergens: list[str], budget: int | None) -> None:
    if budget is not None and not 1 <= budget <= 100_000:
        raise CommerceError("BAD_BUDGET", "Budget must be between ₹1 and ₹1,00,000.")
    user.diet = safety.parse_diet(diet)
    user.allergens, user.other_allergies = safety.parse_allergies(allergens)
    user.budget = budget


def set_address(db: Session, user: User, *, city: str, label: str = "Home", line: str = "",
                area: str | None = None, lat: float | None = None, lng: float | None = None) -> Address:
    """Each user has one delivery address. Only the signed-in website can change it."""
    name = city_name(city)
    if not name:
        raise CommerceError("UNKNOWN_CITY", f"Twiggy delivers in {', '.join(CITY_CENTRES)}.")
    if lat is not None and lng is not None:
        if distance_km(lat, lng, *CITY_CENTRES[name]) > 40:
            raise CommerceError("TOO_FAR", f"That location is not in {name}. Pick another city or an area.")
    else:
        lat, lng = AREAS[name].get(area or "", CITY_CENTRES[name])
    address = db.scalar(select(Address).where(Address.user_id == user.id)) or Address(user_id=user.id)
    address.label, address.line = label.strip()[:40] or "Home", (line.strip() or area or "City centre")[:200]
    address.city, address.lat, address.lng, address.is_default = name, lat, lng, True
    db.add(address)
    db.flush()
    return address


def sign_up(db: Session, *, name: str, email: str, password: str, diet: str, allergens: list[str],
            budget: int | None, address: dict) -> User:
    email = email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise CommerceError("EMAIL_TAKEN", "An account with this email already exists. Try logging in.")
    user = User(name=name.strip()[:60], email=email, password_hash=_hasher.hash(password))
    set_profile(user, diet=diet, allergens=allergens, budget=budget)
    db.add(user)
    db.flush()
    set_address(db, user, **address)
    return user


def log_in(db: Session, email: str, password: str) -> User | None:
    """The user, or None. Takes the same time for unknown emails, so it does not reveal who has an account.

    Returns None instead of raising, so the count of wrong passwords is still saved.
    """
    user = db.scalar(select(User).where(User.email == email.strip().lower()).with_for_update())
    locked = bool(user and user.locked_until and user.locked_until > now())
    try:
        _hasher.verify(user.password_hash if user and user.password_hash else _DUMMY_HASH, password)
    except VerifyMismatchError:
        if user and not locked:
            user.wrong_passwords += 1
            if user.wrong_passwords >= MAX_WRONG_PASSWORDS:
                user.wrong_passwords, user.locked_until = 0, now() + timedelta(minutes=LOCK_MINUTES)
        return None
    if not user or locked:
        return None
    user.wrong_passwords = 0
    return user


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_token(db: Session, user: User, *, kind: str, name: str, lasts: timedelta) -> str:
    """Returns the token once. Only its hash is kept, so a leaked database reveals nothing usable."""
    token = f"twg_{secrets.token_urlsafe(32)}"
    db.add(Token(user_id=user.id, token_hash=hash_token(token), kind=kind, name=name.strip()[:40] or "App",
                 expires_at=now() + lasts))
    db.flush()
    return token


def find_token(db: Session, token: str, *kinds: str) -> Token | None:
    return db.scalar(select(Token).where(Token.token_hash == hash_token(token), Token.kind.in_(kinds),
                                         Token.revoked_at.is_(None), Token.expires_at > now()))


def app_tokens(db: Session, user: User) -> list[Token]:
    return list(db.scalars(select(Token).where(Token.user_id == user.id, Token.kind == "app",
                                               Token.revoked_at.is_(None), Token.expires_at > now())
                           .order_by(Token.created_at.desc())))


def revoke_token(db: Session, user: User, token_id: str) -> None:
    token = db.get(Token, token_id)
    if not token or token.user_id != user.id:
        raise CommerceError("TOKEN_NOT_FOUND", "No such token.")
    token.revoked_at = now()


def create_eval_user(db: Session, *, diet: str, allergens: list[str], city: str, budget: int | None) -> str:
    """A fresh user for the automated tests. It has no password, so nobody can log in as it."""
    recent = db.scalar(select(func.count()).select_from(User).where(
        User.password_hash.is_(None), User.created_at > now() - timedelta(hours=1)))
    if recent >= EVAL_USERS_PER_HOUR:
        raise CommerceError("TOO_MANY_REQUESTS", "Too many test users this hour. Try again later.")
    user = User(name="Test user", email=f"{secrets.token_hex(12)}@eval.twiggy.invalid", password_hash=None)
    set_profile(user, diet=diet, allergens=allergens, budget=budget)
    db.add(user)
    db.flush()
    set_address(db, user, city=city)
    return create_token(db, user, kind="app", name="Test token", lasts=EVAL_TOKEN)
