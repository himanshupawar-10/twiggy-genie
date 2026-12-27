"""Letting an outside AI app order for someone, after that person says yes on our website.

The app never sees a password. It gets a one-hour token and a refresh token that changes every time it is used.
The OAuth protocol itself is handled by the MCP SDK; see mcp_server/signin.py.
"""

import secrets
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from twiggy.commerce.errors import CommerceError
from twiggy.commerce.models import App, AppGrant, AppRequest, Token, User, now
from twiggy.commerce.users import hash_token
from twiggy.config import settings

REQUEST_LASTS, CODE_LASTS = timedelta(minutes=15), timedelta(minutes=2)
ACCESS_LASTS, GRANT_LASTS = timedelta(hours=1), timedelta(days=60)
APPS_PER_HOUR = 500


def register(db: Session, app_id: str, name: str, details: dict) -> None:
    if db.scalar(select(func.count()).select_from(App).where(App.created_at > now() - timedelta(hours=1))) >= APPS_PER_HOUR:
        raise CommerceError("TOO_MANY_REQUESTS", "Too many new apps this hour. Try again later.")
    db.add(App(id=app_id, name=name.strip()[:40] or "An AI app", details=details))


def ask(db: Session, app_id: str, redirect_uri: str, challenge: str, state: str | None) -> str:
    """An app wants access. Returns the id of the question, which the person answers on the website."""
    db.execute(delete(AppRequest).where(AppRequest.expires_at < now()))
    request = AppRequest(id=secrets.token_urlsafe(24), app_id=app_id, redirect_uri=redirect_uri, challenge=challenge,
                         state=state, expires_at=now() + REQUEST_LASTS)
    db.add(request)
    return request.id


def question(db: Session, request_id: str) -> AppRequest:
    request = db.scalar(select(AppRequest).where(AppRequest.id == request_id).with_for_update())
    if not request or request.code_hash or request.expires_at <= now():
        raise CommerceError("REQUEST_NOT_FOUND", "This request has expired. Go back to the app and connect again.")
    return request


def allow(db: Session, user: User, request_id: str) -> tuple[AppRequest, str]:
    """The person said yes. Returns a code the app can swap for tokens, once, within two minutes."""
    request, code = question(db, request_id), secrets.token_urlsafe(32)
    request.user_id, request.code_hash, request.expires_at = user.id, hash_token(code), now() + CODE_LASTS
    return request, code


def refuse(db: Session, request_id: str) -> AppRequest:
    request = question(db, request_id)
    db.delete(request)
    return request


def answer_link(request: AppRequest, **answer: str) -> str:
    """The way back to the app, carrying the answer. `iss` tells the app the answer really comes from Twiggy."""
    address = urlsplit(request.redirect_uri)
    answer |= {"iss": settings().public_url} | ({"state": request.state} if request.state is not None else {})
    return address._replace(query=urlencode([*parse_qsl(address.query), *answer.items()])).geturl()


def find_code(db: Session, code: str) -> AppRequest | None:
    return db.scalar(select(AppRequest).where(AppRequest.code_hash == hash_token(code), AppRequest.expires_at > now()))


def use_code(db: Session, app: App, code: str) -> tuple[str, str] | None:
    """Swap a code for an access token and a refresh token. None if it was already used."""
    used = db.execute(delete(AppRequest).where(AppRequest.code_hash == hash_token(code), AppRequest.app_id == app.id)
                      .returning(AppRequest.user_id)).scalar()  # deleting it is what makes it work only once
    if not used:
        return None
    token = Token(user_id=used, token_hash=hash_token(secrets.token_urlsafe()), kind="oauth", name=app.name, expires_at=now())
    db.add(token)
    db.flush()
    grant = AppGrant(user_id=used, app_id=app.id, token_id=token.id, token=token, refresh_hash="", expires_at=now())
    db.add(grant)
    return _new_pair(db, grant)


def _new_pair(db: Session, grant: AppGrant) -> tuple[str, str]:
    """Fresh tokens for this connection. The ones before them stop working at once."""
    access, refresh = f"twg_{secrets.token_urlsafe(32)}", f"twr_{secrets.token_urlsafe(32)}"
    grant.token.token_hash, grant.token.expires_at = hash_token(access), now() + ACCESS_LASTS
    grant.refresh_hash, grant.expires_at = hash_token(refresh), now() + GRANT_LASTS
    db.flush()
    return access, refresh


def find_grant(db: Session, refresh: str, *, lock: bool = False) -> AppGrant | None:
    query = select(AppGrant).where(AppGrant.refresh_hash == hash_token(refresh), AppGrant.expires_at > now())
    return db.scalar(query.with_for_update() if lock else query)


def refresh(db: Session, app_id: str, refresh: str) -> tuple[str, str] | None:
    grant = find_grant(db, refresh, lock=True)
    return _new_pair(db, grant) if grant and grant.app_id == app_id else None


def grants(db: Session, user: User) -> list[AppGrant]:
    return list(db.scalars(select(AppGrant).where(AppGrant.user_id == user.id, AppGrant.expires_at > now())
                           .order_by(AppGrant.created_at.desc())))


def grant_for(db: Session, token: Token) -> AppGrant | None:
    return db.scalar(select(AppGrant).where(AppGrant.token_id == token.id))


def disconnect(db: Session, grant: AppGrant) -> None:
    token = grant.token
    db.delete(grant)
    db.flush()
    db.delete(token)
