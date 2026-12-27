import pytest
from fastapi.testclient import TestClient

from main import app
from twiggy.commerce import users
from twiggy.commerce.models import Token, User
from twiggy.commerce.safety import parse_allergies
from twiggy.db import transaction


def person(email):
    return {"name": "Asha", "email": email, "password": "correct horse", "diet": "veg", "allergens": ["peanuts"],
            "budget": 400, "address": {"city": "Bengaluru", "area": "Koramangala"}}


@pytest.fixture
def web():
    return TestClient(app)


def test_sign_up_log_out_log_in(web):
    assert web.post("/api/signup", json=person("asha@example.com")).status_code == 201
    me = web.get("/api/me").json()
    assert (me["diet"], me["allergens"], me["budget"]) == ("veg", ["peanut"], 400)
    assert me["address"]["line"] == "Koramangala"
    assert web.post("/api/logout").status_code == 204
    assert web.get("/api/me").status_code == 401
    assert web.post("/api/login", json={"email": "ASHA@example.com", "password": "correct horse"}).status_code == 200
    assert web.get("/api/me").status_code == 200
    assert web.post("/api/signup", json=person("asha@example.com")).json()["code"] == "EMAIL_TAKEN"


def test_passwords_and_tokens_are_never_stored_readable(web):
    web.post("/api/signup", json=person("hash@example.com"))
    token = web.post("/api/me/tokens", json={"name": "My Claude"}).json()["token"]
    with transaction() as db:
        user = db.query(User).filter_by(email="hash@example.com").one()
        assert user.password_hash.startswith("$argon2id$")
        assert all(token not in t.token_hash for t in db.query(Token).filter_by(user_id=user.id))


def test_five_wrong_passwords_lock_the_account(web):
    web.post("/api/signup", json=person("lock@example.com"))
    for _ in range(5):
        assert web.post("/api/login", json={"email": "lock@example.com", "password": "nope"}).status_code == 401
    assert web.post("/api/login", json={"email": "lock@example.com", "password": "correct horse"}).status_code == 401


def test_app_token_cannot_touch_the_account(web):
    web.post("/api/signup", json=person("app@example.com"))
    token = web.post("/api/me/tokens", json={"name": "My Claude"}).json()["token"]
    stranger = TestClient(app, cookies={"twiggy_session": token})
    assert stranger.put("/api/me/profile", json={"diet": "nonveg", "allergens": []}).status_code == 401


def test_revoked_token_stops_working(web):
    web.post("/api/signup", json=person("revoke@example.com"))
    token = web.post("/api/me/tokens", json={"name": "Old phone"}).json()["token"]
    token_id = web.get("/api/me/tokens").json()[0]["id"]
    assert web.delete(f"/api/me/tokens/{token_id}").status_code == 204
    with transaction() as db:
        assert users.find_token(db, token, "app") is None


def test_eval_token_from_the_brief(web):
    body = {"diet": "jain", "allergens": ["gluten", "sesame"], "city": "bangalore", "budget": 500}
    first, second = (web.post("/api/eval/token", json=body).json()["token"] for _ in range(2))
    assert first != second
    with transaction() as db:
        user = db.get(User, users.find_token(db, first, "app").user_id)
        assert (user.diet, user.allergens, user.other_allergies, user.budget) == ("jain", ["gluten"], ["sesame"], 500)
    assert web.post("/api/eval/token", json=body | {"city": "Paris"}).json()["code"] == "UNKNOWN_CITY"


@pytest.mark.parametrize("typed,expected", [
    (["nuts"], (["peanut", "tree_nut"], [])), (["Milk", "tree nuts"], (["dairy", "tree_nut"], [])),
    (["seafood"], (["shellfish"], ["fish"])), (["sesame", ""], ([], ["sesame"]))])
def test_allergy_words(typed, expected):
    assert parse_allergies(typed) == expected
