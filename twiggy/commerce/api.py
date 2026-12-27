"""The Twiggy Commerce API used by the website, plus the test-token endpoint."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated
from urllib.parse import urlsplit

from anyio.to_thread import run_sync
from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, EmailStr, Field

from twiggy.commerce import cart as carts
from twiggy.commerce import apps, groups, safety, service, users
from twiggy.commerce.geo import AREAS
from twiggy.commerce.models import User
from twiggy.config import settings
from twiggy.db import transaction

router = APIRouter(prefix="/api")
COOKIE = "twiggy_session"
CHECK_EVERY = 1.5  # seconds between looks at the database for a live page
STREAM_SECONDS = 240  # hosts cut long requests, so we end first and the browser reconnects by itself


def signed_in(twiggy_session: Annotated[str | None, Cookie()] = None) -> str:
    """The signed-in user's id. App tokens are refused here, so an AI app can never change a profile."""
    with transaction() as db:
        token = users.find_token(db, twiggy_session or "", "session")
        if not token:
            raise HTTPException(401, "Please log in.")
        return token.user_id


UserId = Annotated[str, Depends(signed_in)]


class AddressIn(BaseModel):
    city: str
    label: str = "Home"
    line: str = Field(default="", max_length=200)
    area: str | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)


class ProfileIn(BaseModel):
    diet: str
    allergens: list[str] = Field(default=[], max_length=20)
    budget: int | None = None


class SignUpIn(ProfileIn):
    name: str = Field(min_length=1, max_length=60)
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    address: AddressIn


class LogInIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class EvalProfileIn(BaseModel):
    diet: str = "nonveg"
    allergens: list[str] = Field(default=[], max_length=20)
    city: str = "Bengaluru"
    budget: int | None = None


def _start_session(response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=int(users.SESSION.total_seconds()), httponly=True, samesite="lax",
                        secure=settings().public_url.startswith("https"))


@router.post("/eval/token")
def eval_token(profile: EvalProfileIn) -> dict[str, str]:
    """Create a fresh user with this profile and return a token for /mcp."""
    with transaction() as db:
        return {"token": users.create_eval_user(db, **profile.model_dump())}


@router.get("/options")
def options() -> dict:
    return {"cities": {city: list(areas) for city, areas in AREAS.items()},
            "diets": safety.DIETS, "allergens": safety.ALLERGENS}


@router.post("/signup", status_code=201)
def sign_up(body: SignUpIn, response: Response) -> dict[str, str]:
    with transaction() as db:
        user = users.sign_up(db, **body.model_dump())
        _start_session(response, users.create_token(db, user, kind="session", name="Website", lasts=users.SESSION))
        return {"name": user.name}


@router.post("/login")
def log_in(body: LogInIn, response: Response) -> dict[str, str]:
    with transaction() as db:
        user = users.log_in(db, body.email, body.password)
        if user:
            token = users.create_token(db, user, kind="session", name="Website", lasts=users.SESSION)
    if not user:
        raise HTTPException(401, "Wrong email or password. After 5 wrong tries, wait 5 minutes.")
    _start_session(response, token)
    return {"name": user.name}


@router.post("/logout", status_code=204)
def log_out(response: Response, twiggy_session: Annotated[str | None, Cookie()] = None) -> None:
    with transaction() as db:
        if token := users.find_token(db, twiggy_session or "", "session"):
            db.delete(token)
    response.delete_cookie(COOKIE)


@router.get("/me")
def me(user_id: UserId) -> dict:
    with transaction() as db:
        user = db.get(User, user_id)
        address = carts.default_address(db, user)
        return {"name": user.name, "email": user.email, "diet": user.diet, "budget": user.budget,
                "allergens": user.allergens + user.other_allergies,
                "address": {"label": address.label, "line": address.line, "city": address.city,
                            "lat": address.lat, "lng": address.lng}}


@router.put("/me/profile", status_code=204)
def update_profile(body: ProfileIn, user_id: UserId) -> None:
    with transaction() as db:
        users.set_profile(db.get(User, user_id), **body.model_dump())


@router.put("/me/address", status_code=204)
def update_address(body: AddressIn, user_id: UserId) -> None:
    with transaction() as db:
        users.set_address(db, db.get(User, user_id), **body.model_dump())


@router.get("/me/tokens")
def list_tokens(user_id: UserId) -> list[dict]:
    with transaction() as db:
        user = db.get(User, user_id)
        return ([{"id": g.id, "name": g.token.name, "signed_in": True, "expires_at": g.expires_at} for g in apps.grants(db, user)]
                + [{"id": t.id, "name": t.name, "signed_in": False, "expires_at": t.expires_at}
                   for t in users.app_tokens(db, user)])


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)


@router.post("/me/tokens", status_code=201)
def create_token(body: TokenIn, user_id: UserId) -> dict[str, str]:
    with transaction() as db:
        return {"token": users.create_token(db, db.get(User, user_id), kind="app", name=body.name,
                                            lasts=users.APP_TOKEN)}


@router.delete("/me/tokens/{token_id}", status_code=204)
def revoke_token(token_id: str, user_id: UserId) -> None:
    with transaction() as db:
        user = db.get(User, user_id)
        grant = next((g for g in apps.grants(db, user) if g.id == token_id), None)
        if grant:
            apps.disconnect(db, grant)
        else:
            users.revoke_token(db, user, token_id)


# ---------- the live page ----------

def sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


@router.get("/events")
def live_updates(user_id: UserId) -> StreamingResponse:
    """Pushes the cart and recent orders whenever they change, whoever changed them: this page or an AI app."""

    async def stream() -> AsyncIterator[str]:
        last_cart, last_status = None, {}
        for _ in range(int(STREAM_SECONDS / CHECK_EVERY)):
            cart = (await run_sync(service.view_cart, user_id)).model_dump(mode="json")
            if cart != last_cart:
                last_cart = cart
                yield sse({"type": "cart", "cart": cart})
            # Not only the newest: an earlier order can still be on its way when another one is placed.
            for order in reversed((await run_sync(service.order_history, user_id, 5)).orders):
                if last_status.get(order.order_id) != order.status:
                    last_status[order.order_id] = order.status
                    yield sse({"type": "order", "order": order.model_dump(mode="json")})
            yield ": still here\n\n"
            await asyncio.sleep(CHECK_EVERY)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class QuantityIn(BaseModel):
    quantity: int = Field(ge=0, le=carts.MAX_QUANTITY)
    for_person: str | None = Field(default=None, max_length=40)  # the friend whose dish it is, on the host's ticket


@router.put("/cart/items/{dish_id}")
def set_quantity(dish_id: str, body: QuantityIn, user_id: UserId) -> service.CartView:
    return service.update_cart_item(user_id, dish_id, quantity=body.quantity, for_person=body.for_person)


@router.delete("/cart")
def clear_cart(user_id: UserId) -> service.CartView:
    return service.clear_cart(user_id)


@router.get("/orders")
def order_history(user_id: UserId) -> service.HistoryResult:
    return service.order_history(user_id, 20)


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: str, user_id: UserId) -> service.OrderView:
    return service.cancel_order(user_id, order_id)


@router.post("/orders/{order_id}/again")
def order_again(order_id: str, user_id: UserId) -> service.CartView:
    return service.order_again(user_id, order_id)


# ---------- group orders ----------

class FriendIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    diet: str = "nonveg"
    allergens: list[str] = Field(default=[], max_length=20)


FriendKey = Annotated[str, Header(alias="X-Friend-Key")]


@router.post("/group", status_code=201)
def start_group(user_id: UserId) -> groups.GroupInfo:
    return groups.start(user_id)


@router.get("/group/{code}")
def look_at_group(code: str) -> groups.GroupInfo:
    return groups.look(code)


@router.post("/group/{code}/friends", status_code=201)
def join_group(code: str, body: FriendIn) -> dict[str, str]:
    return {"key": groups.join(code, **body.model_dump())}


@router.get("/group/{code}/menu")
def group_menu(code: str, key: FriendKey) -> groups.FriendView:
    return groups.friend_view(code, key)


@router.put("/group/{code}/items/{dish_id}")
def set_friend_quantity(code: str, dish_id: str, body: QuantityIn, key: FriendKey) -> groups.FriendView:
    return groups.set_quantity(code, key, dish_id, body.quantity)


# ---------- connecting an AI app ----------

@router.get("/connect/{request_id}")
def who_is_asking(request_id: str, _: UserId) -> dict[str, str]:
    with transaction() as db:
        asked = apps.question(db, request_id)
        address = urlsplit(asked.redirect_uri)
        return {"app": asked.app.name, "returns_to": address.hostname if address.scheme.startswith("http") else asked.app.name}


class AnswerIn(BaseModel):
    allow: bool


@router.post("/connect/{request_id}")
def answer_app(request_id: str, body: AnswerIn, user_id: UserId) -> dict[str, str]:
    """The person's own answer, given on our website with their own login. Returns the way back to the app."""
    with transaction() as db:
        if not body.allow:
            return {"link": apps.answer_link(apps.refuse(db, request_id), error="access_denied")}
        asked, code = apps.allow(db, db.get(User, user_id), request_id)
        return {"link": apps.answer_link(asked, code=code)}
