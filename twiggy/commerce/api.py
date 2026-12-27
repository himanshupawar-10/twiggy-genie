"""The Twiggy Commerce API used by the website, plus the test-token endpoint."""

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel, EmailStr, Field

from twiggy.commerce import cart as carts
from twiggy.commerce import safety, users
from twiggy.commerce.geo import AREAS
from twiggy.commerce.models import User
from twiggy.config import settings
from twiggy.db import transaction

router = APIRouter(prefix="/api")
COOKIE = "twiggy_session"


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
    response.set_cookie(COOKIE, token, max_age=users.SESSION_DAYS * 86400, httponly=True, samesite="lax",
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
        _start_session(response, users.create_token(db, user, kind="session", name="Website", days=users.SESSION_DAYS))
        return {"name": user.name}


@router.post("/login")
def log_in(body: LogInIn, response: Response) -> dict[str, str]:
    with transaction() as db:
        user = users.log_in(db, body.email, body.password)
        if user:
            token = users.create_token(db, user, kind="session", name="Website", days=users.SESSION_DAYS)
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
                "address": {"label": address.label, "line": address.line, "city": address.city}}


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
        return [{"id": t.id, "name": t.name, "created_at": t.created_at, "expires_at": t.expires_at}
                for t in users.app_tokens(db, db.get(User, user_id))]


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)


@router.post("/me/tokens", status_code=201)
def create_token(body: TokenIn, user_id: UserId) -> dict[str, str]:
    with transaction() as db:
        return {"token": users.create_token(db, db.get(User, user_id), kind="app", name=body.name,
                                            days=users.APP_TOKEN_DAYS)}


@router.delete("/me/tokens/{token_id}", status_code=204)
def revoke_token(token_id: str, user_id: UserId) -> None:
    with transaction() as db:
        users.revoke_token(db, db.get(User, user_id), token_id)
