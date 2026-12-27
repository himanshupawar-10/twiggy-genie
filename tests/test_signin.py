"""Sign in with Twiggy, used by the official MCP client exactly as an AI app would, and then attacked."""

import asyncio
import base64
import hashlib
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from mcp import Client
from mcp.client.auth import AuthorizationCodeResult, OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientMetadata

from main import app, lifespan

SITE = "http://127.0.0.1:8000"
BACK = "http://localhost:3118/callback"
VERIFIER = "v" * 50
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")


def web(**kwargs):
    return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url=SITE, **kwargs)


@asynccontextmanager
async def person(email):
    """Someone signed in on the website."""
    async with lifespan(app), web() as site:
        await site.post("/api/signup", json={"name": "Asha", "email": email, "password": "correct horse", "diet": "veg",
                                             "address": {"city": "Bengaluru"}})
        yield site


class Memory:
    tokens = client = None

    async def get_tokens(self): return self.tokens
    async def set_tokens(self, tokens): self.tokens = tokens
    async def get_client_info(self): return self.client
    async def set_client_info(self, client): self.client = client


async def register(site, back=BACK, name="Test AI"):
    return await site.post("/register", json={"client_name": name, "redirect_uris": [back],
                                              "grant_types": ["authorization_code", "refresh_token"]})


async def get_code(site, client_id):
    asked = await site.get("/authorize", params={
        "client_id": client_id, "redirect_uri": BACK, "response_type": "code", "code_challenge": CHALLENGE,
        "code_challenge_method": "S256", "state": "s1", "resource": f"{SITE}/mcp"})
    request_id = asked.headers["location"].rsplit("/", 1)[1]
    link = (await site.post(f"/api/connect/{request_id}", json={"allow": True})).json()["link"]
    return parse_qs(urlsplit(link).query)["code"][0], request_id


async def swap(site, client_id, **form):
    return await site.post("/token", data={"client_id": client_id, "redirect_uri": BACK, "code_verifier": VERIFIER,
                                           "grant_type": "authorization_code", **form})


async def mcp_status(token):
    async with web(headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}) as http:
        return (await http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})).status_code != 401


def test_an_ai_app_signs_in_and_uses_the_right_account():
    async def go():
        async with person("signin1@example.com") as site:
            shown = {}

            async def open_browser(url):
                address = urlsplit(url)
                assert f"{address.scheme}://{address.netloc}" == SITE
                request_id = (await site.get(url)).headers["location"].rsplit("/", 1)[1]
                shown.update((await site.get(f"/api/connect/{request_id}")).json())
                link = (await site.post(f"/api/connect/{request_id}", json={"allow": True})).json()["link"]
                shown["answer"] = {k: v[0] for k, v in parse_qs(urlsplit(link).query).items()}

            async def wait_for_answer():
                answer = shown["answer"]
                return AuthorizationCodeResult(code=answer["code"], state=answer["state"], iss=answer["iss"])

            memory = Memory()
            auth = OAuthClientProvider(f"{SITE}/mcp", OAuthClientMetadata(client_name="Test AI", redirect_uris=[BACK]),
                                       memory, open_browser, wait_for_answer)
            async with web(auth=auth) as http, Client(streamable_http_client(f"{SITE}/mcp", http_client=http)) as mcp:
                profile = (await mcp.call_tool("get_my_profile", {})).structured_content
            assert (profile["name"], profile["diet"]) == ("Asha", "veg")
            assert (shown["app"], shown["returns_to"]) == ("Test AI", "localhost")

            # The app's token cannot be used as a website login.
            async with web(cookies={"twiggy_session": memory.tokens.access_token}) as other:
                assert (await other.get("/api/me")).status_code == 401

            # Disconnecting from the profile page stops it at once, and it cannot refresh its way back.
            [connected] = (await site.get("/api/me/tokens")).json()
            assert connected["name"] == "Test AI" and connected["signed_in"]
            assert await mcp_status(memory.tokens.access_token)
            await site.delete(f"/api/me/tokens/{connected['id']}")
            assert not await mcp_status(memory.tokens.access_token)
            again = await swap(site, memory.client.client_id, grant_type="refresh_token",
                               refresh_token=memory.tokens.refresh_token)
            assert again.json()["error"] == "invalid_grant"
    asyncio.run(go())


def test_codes_and_refresh_tokens_work_once():
    async def go():
        async with person("signin2@example.com") as site:
            client_id = (await register(site)).json()["client_id"]
            code, request_id = await get_code(site, client_id)
            assert (await swap(site, client_id, code=code, code_verifier="x" * 50)).json()["error"] == "invalid_grant"
            thief = (await register(site)).json()["client_id"]
            assert (await swap(site, thief, code=code)).json()["error"] == "invalid_grant"

            answers = await asyncio.gather(*(swap(site, client_id, code=code) for _ in range(5)))
            good = [a.json() for a in answers if a.status_code == 200]
            assert len(good) == 1
            assert (await site.post(f"/api/connect/{request_id}", json={"allow": True})).status_code == 404

            def refresh(who=client_id, token=good[0]["refresh_token"]):
                return swap(site, who, grant_type="refresh_token", refresh_token=token)

            assert (await refresh(thief)).json()["error"] == "invalid_grant"
            fresh = (await refresh()).json()
            assert await mcp_status(fresh["access_token"]) and not await mcp_status(good[0]["access_token"])
            assert (await refresh()).json()["error"] == "invalid_grant"
            assert (await refresh(token=fresh["refresh_token"])).status_code == 200
    asyncio.run(go())


def test_nobody_can_answer_without_logging_in_and_no_is_no():
    async def go():
        async with person("signin3@example.com") as site:
            client_id = (await register(site)).json()["client_id"]
            asked = await site.get("/authorize", params={
                "client_id": client_id, "redirect_uri": BACK, "response_type": "code", "code_challenge": CHALLENGE,
                "code_challenge_method": "S256", "state": "s1"})
            url = "/api/connect/" + asked.headers["location"].rsplit("/", 1)[1]
            async with web() as stranger:
                assert (await stranger.get(url)).status_code == 401
                assert (await stranger.post(url, json={"allow": True})).status_code == 401
            link = (await site.post(url, json={"allow": False})).json()["link"]
            assert "error=access_denied" in link and "code=" not in link
            assert (await site.post(url, json={"allow": True})).status_code == 404
    asyncio.run(go())


@pytest.mark.parametrize("back", ["javascript:alert(1)", "http://evil.example/callback", "data:text/html,hi",
                                  "http://localhost.evil.example/x"])
def test_an_app_cannot_send_people_somewhere_unsafe(back):
    async def go():
        async with lifespan(app), web() as site:
            assert (await register(site, back)).status_code == 400
            client_id = (await register(site)).json()["client_id"]
            asked = await site.get("/authorize", params={
                "client_id": client_id, "redirect_uri": back, "response_type": "code", "code_challenge": CHALLENGE,
                "code_challenge_method": "S256"})
            assert asked.status_code == 400
    asyncio.run(go())


@pytest.mark.parametrize("back", ["https://claude.ai/api/mcp/auth_callback", "cursor://anysphere.cursor-mcp/oauth/callback",
                                  "http://127.0.0.1:51000/callback"])
def test_known_apps_can_register_without_a_secret(back):
    async def go():
        async with lifespan(app), web() as site:
            made = await register(site, back)
            assert made.status_code == 201 and "client_secret" not in made.json()
    asyncio.run(go())


def test_apps_can_find_out_how_to_sign_in():
    async def go():
        async with lifespan(app), web() as site:
            refused = await site.post("/mcp", json={})
            assert refused.status_code == 401
            assert f'resource_metadata="{SITE}/.well-known/oauth-protected-resource/mcp"' in refused.headers["www-authenticate"]
            resource = (await site.get("/.well-known/oauth-protected-resource/mcp")).json()
            assert resource["resource"] == f"{SITE}/mcp" and resource["authorization_servers"] == [SITE]
            server = (await site.get("/.well-known/oauth-authorization-server")).json()
            assert server["issuer"] == SITE and server["code_challenge_methods_supported"] == ["S256"]
            assert (await site.get("/.well-known/openid-configuration")).status_code == 404
    asyncio.run(go())
