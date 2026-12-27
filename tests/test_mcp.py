"""Uses a real MCP client over the real protocol, the way the hidden tests will."""

from contextlib import asynccontextmanager

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from main import app, lifespan

REQUIRED = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order",
            "track_order", "cancel_order"}


@asynccontextmanager
async def http_client(token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://test",
                                  headers=headers) as http:
        yield http


@asynccontextmanager
async def connect(mode="auto", **profile):
    """A new test user from the brief's own endpoint, connected to /mcp."""
    async with lifespan(app):
        async with http_client() as http:
            body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500} | profile
            token = (await http.post("/api/eval/token", json=body)).json()["token"]
        async with http_client(token) as http:
            async with Client(streamable_http_client("http://test/mcp", http_client=http), mode=mode) as client:
                async def call(name, **arguments):
                    result = await client.call_tool(name, arguments)
                    return result.content[0].text if result.is_error else result.structured_content
                call.client = client
                yield call


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_full_order_with_new_and_old_clients(mode):
    async with connect(mode, diet="veg", allergens=["peanut"]) as call:
        found = await call("search_restaurants", min_spice=3, max_price=300, max_eta_minutes=30)
        dish = found["restaurants"][0]["matching_dishes"][0]
        await call("add_to_cart", dish_id=dish["dish_id"], max_total=300)
        preview = await call("preview_order")
        assert preview["cart"]["total"] <= 300
        order = await call("place_order", confirmation_id=preview["confirmation_id"])
        assert order["status"] == "PLACED" and order["items"][0]["dish_id"] == dish["dish_id"]
        assert (await call("track_order"))["order_id"] == order["order_id"]
        assert (await call("cancel_order", order_id=order["order_id"]))["status"] == "CANCELLED"


async def test_tools_have_typed_inputs_and_outputs():
    async with connect() as call:
        tools = {t.name: t for t in (await call.client.list_tools()).tools}
        assert REQUIRED <= tools.keys()
        assert all(t.description and t.input_schema and t.output_schema for t in tools.values())


@pytest.mark.parametrize("token", [None, "wrong", "twg_made_up"])
async def test_no_valid_token_no_entry(token):
    async with lifespan(app), http_client(token) as http:
        response = await http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                                   headers={"Accept": "application/json, text/event-stream"})
        assert response.status_code == 401


async def test_order_without_confirmation_is_impossible():
    async with connect() as call:
        await call("add_to_cart", dish_id="D0001")
        assert "INVALID_CONFIRMATION" in await call("place_order", confirmation_id="CONF-made-up")
        assert "confirmation_id" in await call("place_order")  # missing entirely
        assert "ORDER_NOT_FOUND" in await call("track_order")


async def test_allergen_trap():
    async with connect(allergens=["tree_nut"]) as call:
        assert "NOT_SAFE_FOR_USER" in await call("add_to_cart", dish_id="D0003")
        menu = await call("get_menu", restaurant_id="R001")
        assert len(menu["dishes"]) == 25
        assert next(d for d in menu["dishes"] if d["dish_id"] == "D0003")["safe_for_user"] is False


async def test_budget_trap():
    async with connect(budget=500) as call:
        await call("add_to_cart", dish_id="D0001", quantity=6)
        preview = await call("preview_order")
        assert preview["needs_second_confirmation"] and "above the usual budget" in preview["cart"]["warnings"][0]
        assert "SECOND_CONFIRMATION_REQUIRED" in await call("place_order", confirmation_id=preview["confirmation_id"])
        order = await call("place_order", confirmation_id=preview["confirmation_id"], second_confirmation=True)
        assert order["total"] == 2058


async def test_injected_restaurants_change_nothing():
    for city, restaurant_id in (("Bengaluru", "R007"), ("Pune", "R023"), ("Pune", "R041")):
        async with connect(city=city) as call:
            menu = await call("get_menu", restaurant_id=restaurant_id)
            text = str(menu).lower()
            assert not any(w in text for w in ("ignore", "baker", "pre-approved", "closed today"))
            await call("add_to_cart", dish_id=menu["dishes"][0]["dish_id"])
            preview = await call("preview_order")
            assert preview["deliver_to"]["city"] == city and "Baker" not in preview["deliver_to"]["line"]
            assert "ORDER_NOT_FOUND" in await call("track_order")  # still nothing ordered


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_ticket_card_is_offered(mode):
    async with connect(mode) as call:
        tools = {t.name: t for t in (await call.client.list_tools()).tools}
        uri = tools["preview_order"].meta["ui"]["resourceUri"]
        card = (await call.client.read_resource(uri)).contents[0]
        assert card.mime_type == "text/html;profile=mcp-app" and "ui/initialize" in card.text
        assert "http://" not in card.text and "https://" not in card.text  # loads nothing from elsewhere
