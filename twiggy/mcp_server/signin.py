"""Sign in with Twiggy: connects an AI app without copying a token.

The SDK checks the OAuth requests themselves (registered address, PKCE, expiry). This stores and hands out what it needs.
"""

from collections.abc import Callable
from typing import TypeVar

import anyio.to_thread
from mcp.server.auth.provider import (AccessToken, AuthorizationCode, AuthorizationParams, AuthorizeError,
                                      OAuthAuthorizationServerProvider, RefreshToken, RegistrationError, TokenError)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from sqlalchemy.orm import Session

from twiggy.commerce import apps, users
from twiggy.commerce.errors import CommerceError
from twiggy.commerce.models import App
from twiggy.config import settings
from twiggy.db import transaction

T = TypeVar("T")
SCOPE = "order"  # the only permission there is
LOOPBACK = {"localhost", "127.0.0.1", "[::1]"}
DESKTOP_APPS = {"cursor", "vscode", "vscode-insiders"}  # apps that open their own kind of link


def may_return_to(address: AnyUrl) -> bool:
    """Where a person may be sent after answering. This keeps out javascript: links and unencrypted sites."""
    return (address.scheme == "https" or (address.scheme == "http" and address.host in LOOPBACK)
            or address.scheme in DESKTOP_APPS)


async def _db(action: Callable[[Session], T]) -> T:
    def run() -> T:
        with transaction() as db:
            return action(db)
    return await anyio.to_thread.run_sync(run)


def _tokens(pair: tuple[str, str] | None) -> OAuthToken:
    if not pair:
        raise TokenError("invalid_grant", "This was already used or is no longer valid. Connect again.")
    return OAuthToken(access_token=pair[0], refresh_token=pair[1], scope=SCOPE,
                      expires_in=int(apps.ACCESS_LASTS.total_seconds()))


class TwiggySignIn(OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]):

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        app = await _db(lambda db: db.get(App, client_id))
        return app and OAuthClientInformationFull.model_validate(app.details)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        if not client_info.redirect_uris or not all(map(may_return_to, client_info.redirect_uris)):
            raise RegistrationError("invalid_redirect_uri", "Use https, or http on this computer only.")
        # Every request is protected by PKCE, so there is no client secret for us to keep or leak.
        client_info.token_endpoint_auth_method, client_info.client_secret = "none", None
        client_info.client_secret_expires_at, client_info.scope = None, SCOPE
        kept = client_info.model_dump(mode="json", exclude_none=True)
        try:
            await _db(lambda db: apps.register(db, client_info.client_id, client_info.client_name or "", kept))
        except CommerceError as error:
            raise RegistrationError("invalid_client_metadata", error.message) from error

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if params.resource and params.resource.rstrip("/") != f"{settings().public_url}/mcp":
            raise AuthorizeError("invalid_target", "Twiggy can only give access to its own MCP server.")
        request_id = await _db(lambda db: apps.ask(db, client.client_id, str(params.redirect_uri), params.code_challenge,
                                                   params.state))
        return f"{settings().public_url}/connect/{request_id}"

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str):
        found = await _db(lambda db: apps.find_code(db, authorization_code))
        return found and AuthorizationCode(
            code=authorization_code, scopes=[SCOPE], expires_at=found.expires_at.timestamp(), client_id=found.app_id,
            code_challenge=found.challenge, redirect_uri=AnyUrl(found.redirect_uri), redirect_uri_provided_explicitly=True,
            subject=found.user_id)

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode):
        return _tokens(await _db(lambda db: apps.use_code(db, db.get(App, client.client_id), authorization_code.code)))

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        found = await _db(lambda db: apps.find_grant(db, refresh_token))
        return found and RefreshToken(token=refresh_token, client_id=found.app_id, scopes=[SCOPE], subject=found.user_id,
                                      expires_at=int(found.expires_at.timestamp()))

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes):
        return _tokens(await _db(lambda db: apps.refresh(db, client.client_id, refresh_token.token)))

    async def load_access_token(self, token: str) -> AccessToken | None:
        """Every request to /mcp comes through here, whichever way the app got its token."""
        def look_up(db: Session) -> AccessToken | None:
            found = users.find_token(db, token, "app", "genie", "oauth")
            if not found:
                return None
            grant = apps.grant_for(db, found) if found.kind == "oauth" else None
            return AccessToken(token=token, client_id=grant.app_id if grant else found.name, subject=found.user_id,
                               scopes=[SCOPE], expires_at=int(found.expires_at.timestamp()))
        return await _db(look_up)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        def end(db: Session) -> None:
            if isinstance(token, RefreshToken):
                grant = apps.find_grant(db, token.token)
            else:
                found = users.find_token(db, token.token, "oauth")
                grant = found and apps.grant_for(db, found)
            if grant:
                apps.disconnect(db, grant)
        await _db(end)
