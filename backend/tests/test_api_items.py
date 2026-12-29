import json

import pytest
from fakes import ALICE, BATCH, BOB, ITEMS, assert_error, make_jwt

from shopping_list.errors import ErrorCode
from shopping_list.models import BATCH_MAX_ITEMS


def names(client, headers=ALICE) -> list[str]:
    return [item["name"] for item in client.get(ITEMS, headers=headers).json()["items"]]


def add(client, name, headers=ALICE, **fields) -> dict:
    response = client.post(ITEMS, json={"name": name, **fields}, headers=headers)
    assert response.is_success
    return response.json()


# --- Manage items ---


def test_new_list_is_empty(client):
    response = client.get(ITEMS, headers=ALICE)

    assert response.status_code == 200
    assert response.json() == {"items": []}


def test_add_item(client):
    response = client.post(ITEMS, json={"name": "Milk"}, headers=ALICE)

    assert response.status_code == 201
    item = response.json()
    assert set(item) == {"id", "name", "source"}
    assert (item["name"], item["source"]) == ("Milk", "manual")
    assert client.get(ITEMS, headers=ALICE).json() == {"items": [item]}


def test_location_of_a_new_item(client):
    response = client.post(ITEMS, json={"name": "Milk"}, headers=ALICE)

    assert response.headers["Location"].endswith(f"{ITEMS}/{response.json()['id']}")


def test_items_keep_their_order(client):
    for name in ("Milk", "Bread", "Apples"):
        add(client, name)

    assert names(client) == ["Milk", "Bread", "Apples"]


def test_remove_item(client):
    milk, bread = add(client, "Milk"), add(client, "Bread")

    response = client.delete(f"{ITEMS}/{milk['id']}", headers=ALICE)

    assert response.status_code == 204
    assert response.content == b""
    assert client.get(ITEMS, headers=ALICE).json() == {"items": [bread]}


def test_remove_item_twice(client):
    item = add(client, "Milk")
    client.delete(f"{ITEMS}/{item['id']}", headers=ALICE)

    response = client.delete(f"{ITEMS}/{item['id']}", headers=ALICE)

    assert_error(response, ErrorCode.ITEM_NOT_FOUND, 404)


@pytest.mark.parametrize("item_id", ["..%2Fx", "a" * 5000, "__x__", "%20", "a%00b"])
def test_remove_item_with_malformed_id(client, item_id):
    response = client.delete(f"{ITEMS}/{item_id}", headers=ALICE)

    assert 400 <= response.status_code < 500
    assert response.json()["error"]["code"] in set(ErrorCode)


def test_accept_recommendations(client):
    add(client, "Milk")
    batch = [
        {"name": "Spaghetti", "source": "ai_recommendation"},
        {"name": "Tomatoes", "source": "ai_recommendation"},
    ]

    response = client.post(BATCH, json={"items": batch}, headers=ALICE)

    assert response.status_code == 201
    created = response.json()["items"]
    assert [{"name": i["name"], "source": i["source"]} for i in created] == batch
    items = client.get(ITEMS, headers=ALICE).json()["items"]
    assert [i["source"] for i in items] == ["manual", "ai_recommendation", "ai_recommendation"]
    assert items[1:] == created


def test_item_limit(client, repository):
    repository.item_limit = 2
    add(client, "Milk")

    batch = {"items": [{"name": "Bread"}, {"name": "Apples"}]}
    assert_error(client.post(BATCH, json=batch, headers=ALICE), ErrorCode.ITEM_LIMIT_REACHED)
    assert names(client) == ["Milk"]

    add(client, "Bread")
    response = client.post(ITEMS, json={"name": "Apples"}, headers=ALICE)
    assert_error(response, ErrorCode.ITEM_LIMIT_REACHED)


# --- Authentication and isolation ---

ENDPOINTS = [
    ("GET", ITEMS, None),
    ("POST", ITEMS, {"name": "Milk"}),
    ("POST", BATCH, {"items": [{"name": "Milk"}]}),
    ("DELETE", f"{ITEMS}/item0000000000000001", None),
]


@pytest.mark.parametrize(("method", "path", "body"), ENDPOINTS)
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Basic alice"}])
def test_authentication_is_required(client, repository, method, path, body, headers):
    response = client.request(method, path, json=body, headers=headers)

    assert_error(response, ErrorCode.UNAUTHENTICATED, 401)
    assert repository.calls == 0


def test_authentication_is_checked_before_the_body(client):
    response = client.post(ITEMS, content=b"not json")

    assert_error(response, ErrorCode.UNAUTHENTICATED, 401)


@pytest.mark.parametrize(("method", "path", "body"), ENDPOINTS)
def test_real_authentication_is_active_by_default(make_client, repository, method, path, body):
    client = make_client(authenticator=None)
    unsigned = {"Authorization": f"Bearer {make_jwt({'sub': 'alice'})}"}

    for headers in ({}, unsigned):
        response = client.request(method, path, json=body, headers=headers)
        assert_error(response, ErrorCode.UNAUTHENTICATED, 401)
    assert repository.calls == 0


def test_authentication_can_be_disabled_for_debugging(make_client):
    client = make_client(authenticator=None, auth_disabled=True)
    bob = {"Authorization": f"Bearer {make_jwt({'sub': 'bob'})}"}

    add(client, "Milk", headers={})

    assert names(client, headers={}) == ["Milk"]
    assert names(client, headers=bob) == []


def test_users_only_see_their_own_items(client):
    add(client, "Milk", ALICE)
    add(client, "Bread", BOB)

    assert names(client, ALICE) == ["Milk"]
    assert names(client, BOB) == ["Bread"]


def test_items_of_others_cannot_be_removed(client):
    item = add(client, "Milk", ALICE)

    response = client.delete(f"{ITEMS}/{item['id']}", headers=BOB)

    assert_error(response, ErrorCode.ITEM_NOT_FOUND, 404)
    assert names(client, ALICE) == ["Milk"]


def test_user_cannot_be_chosen_by_a_parameter(client):
    add(client, "Milk", ALICE)

    response = client.get(ITEMS, params={"uid": "alice"}, headers=BOB | {"uid": "alice"})

    assert response.json() == {"items": []}


# --- Invalid requests ---


@pytest.mark.parametrize(
    "body",
    [
        {},
        [],
        None,
        "Milk",
        {"name": ""},
        {"name": "   "},
        {"name": None},
        {"name": 5},
        {"name": "a" * 5000},
        {"name": "Milk", "source": "hacker"},
        {"name": "Milk", "id": "chosen"},
    ],
    ids=lambda body: str(body)[:40],
)
def test_invalid_item(client, repository, body):
    # Not json=body, because the client sends no body at all for None.
    headers = ALICE | {"Content-Type": "application/json"}
    response = client.post(ITEMS, content=json.dumps(body), headers=headers)

    error = assert_error(response, ErrorCode.VALIDATION_ERROR)
    assert response.status_code < 500
    assert error["details"]
    assert not repository.items


@pytest.mark.parametrize("content", [b"", b"{", b"\xff\xfe", b"name=Milk", b"[" * 5000])
def test_malformed_json(client, content):
    headers = ALICE | {"Content-Type": "application/json"}

    response = client.post(ITEMS, content=content, headers=headers)

    assert_error(response, ErrorCode.VALIDATION_ERROR)
    assert response.status_code < 500


def test_invalid_input_is_not_echoed(client):
    response = client.post(ITEMS, json={"name": {"x": "secret-input"}}, headers=ALICE)

    assert_error(response, ErrorCode.VALIDATION_ERROR)
    assert "secret-input" not in response.text


@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"name": "Milk"}, {"name": ""}],
        [{"name": "Milk"}] * (BATCH_MAX_ITEMS + 1),
    ],
    ids=["empty", "one invalid item", "too many items"],
)
def test_invalid_batch_creates_nothing(client, repository, items):
    response = client.post(BATCH, json={"items": items}, headers=ALICE)

    assert_error(response, ErrorCode.VALIDATION_ERROR)
    assert not repository.items


@pytest.mark.parametrize("content_type", [None, "text/plain", "application/x-www-form-urlencoded"])
def test_wrong_content_type(client, repository, content_type):
    headers = ALICE | ({"Content-Type": content_type} if content_type else {})

    response = client.post(ITEMS, content=b'{"name": "Milk"}', headers=headers)

    assert_error(response, ErrorCode.UNSUPPORTED_MEDIA_TYPE, 415)
    assert not repository.items


@pytest.mark.parametrize(
    "content_type", ["application/json; charset=utf-8", "APPLICATION/JSON", "application/json"]
)
def test_accepted_content_types(client, content_type):
    headers = ALICE | {"Content-Type": content_type}

    assert client.post(ITEMS, content=b'{"name": "Milk"}', headers=headers).is_success


# --- Rate limit ---


def test_rate_limit(make_client, repository):
    client = make_client(rate_limit_general_per_minute=2)
    first, second, third = (client.get(ITEMS, headers=ALICE) for _ in range(3))

    assert (first.status_code, second.status_code) == (200, 200)
    assert_error(third, ErrorCode.RATE_LIMIT_EXCEEDED, 429)
    assert 1 <= int(third.headers["Retry-After"]) <= 60
    assert repository.calls == 2


def test_rate_limit_is_per_user(make_client):
    client = make_client(rate_limit_general_per_minute=1)
    client.get(ITEMS, headers=ALICE)

    assert client.get(ITEMS, headers=ALICE).status_code == 429
    assert client.get(ITEMS, headers=BOB).status_code == 200


def test_rate_limit_is_shared_by_all_item_endpoints(make_client):
    client = make_client(rate_limit_general_per_minute=1)
    client.get(ITEMS, headers=ALICE)

    for method, path, body in ENDPOINTS:
        response = client.request(method, path, json=body, headers=ALICE)
        assert_error(response, ErrorCode.RATE_LIMIT_EXCEEDED, 429)


def test_rate_limit_headers(make_client):
    client = make_client(rate_limit_general_per_minute=5)

    response = client.get(ITEMS, headers=ALICE)

    assert response.headers["RateLimit-Limit"] == "5"
    assert response.headers["RateLimit-Remaining"] == "4"
    assert 1 <= int(response.headers["RateLimit-Reset"]) <= 60
