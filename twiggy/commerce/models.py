"""Database tables. Only the commerce module reads or writes these."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from twiggy.db import Base


def now() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return uuid4().hex


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str]
    city: Mapped[str] = mapped_column(index=True)
    cuisine: Mapped[str]
    # Written by the restaurant, so never trusted and never sent to an AI. See safety.py.
    raw_description: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str]
    is_open: Mapped[bool]
    price_band: Mapped[int]
    dishes: Mapped[list["Dish"]] = relationship(back_populates="restaurant", order_by="Dish.id")


class Dish(Base):
    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(String(10), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list[str]] = mapped_column(JSON)
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]
    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    name: Mapped[str]
    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    diet: Mapped[str] = mapped_column(default="nonveg")
    allergens: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Allergies the dataset has no label for (fish, sesame...). We warn about these.
    other_allergies: Mapped[list[str]] = mapped_column(JSON, default=list)
    budget: Mapped[int | None]
    wrong_passwords: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Address(Base):
    __tablename__ = "addresses"

    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    label: Mapped[str]
    line: Mapped[str]
    city: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    is_default: Mapped[bool] = mapped_column(default=False)


class Token(Base):
    """A login session or an app token. Only a SHA-256 of the token is stored."""

    __tablename__ = "tokens"

    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(unique=True)
    kind: Mapped[str]  # "session" website, "app" pasted into an AI app or a test, "oauth" signed in, "genie" our own
    name: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class App(Base):
    """An AI app that knows how to ask for access. Knowing us gives it nothing until a person says yes."""

    __tablename__ = "apps"

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    details: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class AppRequest(Base):
    """An app asking one person for access. After a yes it holds the code the app swaps for tokens."""

    __tablename__ = "app_requests"

    id: Mapped[str] = mapped_column(primary_key=True)
    app_id: Mapped[str] = mapped_column(ForeignKey("apps.id"))
    redirect_uri: Mapped[str]
    challenge: Mapped[str]
    state: Mapped[str | None]
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    code_hash: Mapped[str | None] = mapped_column(unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    app: Mapped[App] = relationship()


class AppGrant(Base):
    """One app connected to one person. Its access token is a normal row in tokens."""

    __tablename__ = "app_grants"

    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    app_id: Mapped[str] = mapped_column(ForeignKey("apps.id"))
    token_id: Mapped[str] = mapped_column(ForeignKey("tokens.id"), unique=True)
    refresh_hash: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    token: Mapped[Token] = relationship()


class Cart(Base):
    """Each user has exactly one cart. It holds dishes from one restaurant at a time."""

    __tablename__ = "carts"

    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), unique=True)
    # Extra rules said in chat for this order only. They can only make things stricter.
    extra_allergens: Mapped[list[str]] = mapped_column(JSON, default=list)
    extra_other_allergies: Mapped[list[str]] = mapped_column(JSON, default=list)
    extra_diets: Mapped[list[str]] = mapped_column(JSON, default=list)
    max_total: Mapped[int | None]
    rules_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    items: Mapped[list["CartItem"]] = relationship(
        back_populates="cart", cascade="all, delete-orphan", order_by="CartItem.created_at")


class GroupOrder(Base):
    """A shared link that lets friends add dishes to one person's cart. The id is the secret in the link."""

    __tablename__ = "group_orders"

    id: Mapped[str] = mapped_column(primary_key=True)
    host_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    restaurant: Mapped[Restaurant] = relationship()
    members: Mapped[list["GroupMember"]] = relationship(order_by="GroupMember.created_at")


class GroupMember(Base):
    """A friend in a group order. They have no account; their id is known only to their own browser."""

    __tablename__ = "group_members"

    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    group_id: Mapped[str] = mapped_column(ForeignKey("group_orders.id"), index=True)
    name: Mapped[str]
    diet: Mapped[str]
    allergens: Mapped[list[str]] = mapped_column(JSON)
    other_allergies: Mapped[list[str]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (UniqueConstraint("cart_id", "dish_id", "member_id",
                                       postgresql_nulls_not_distinct=True),)

    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    cart_id: Mapped[str] = mapped_column(ForeignKey("carts.id"), index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int]
    # Set when a friend added it in a group order.
    member_id: Mapped[str | None] = mapped_column(ForeignKey("group_members.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    cart: Mapped[Cart] = relationship(back_populates="items")
    dish: Mapped[Dish] = relationship()
    member: Mapped[GroupMember | None] = relationship()


class Confirmation(Base):
    """One preview of one exact order. The id is random; everything that matters is kept here."""

    __tablename__ = "confirmations"

    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    fingerprint: Mapped[str]
    total: Mapped[int]
    state: Mapped[str] = mapped_column(default="WAITING")  # WAITING, USED or REPLACED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    first_yes_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.id"), unique=True)


class Order(Base):
    """Items, prices and address are copied in, so later menu changes never rewrite history."""

    __tablename__ = "orders"
    __table_args__ = (Index("ix_orders_user_placed", "user_id", "placed_at"),)

    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    items: Mapped[list[dict]] = mapped_column(JSON)
    address: Mapped[dict] = mapped_column(JSON)
    total: Mapped[int]
    eta_minutes: Mapped[int]
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    restaurant: Mapped[Restaurant] = relationship()
