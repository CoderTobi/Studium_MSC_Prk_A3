import asyncio
import json

import pytest
from fakes import ALICE, HEALTH, ITEMS, assert_error

from shopping_list.errors import ErrorCode

ORIGIN = "https://shop.example"


# --- Request ID ---


def test_every_response_has_its_own_request_id(client):
    ids = {client.get(HEALTH).headers["X-Request-ID"] for _ in range(5)}

    assert len(ids) == 5
    assert all(ids)


def test_request_id_of_the_client_is_ignored(client):
    response = client.get(HEALTH, headers={"X-Request-ID": "injected"})

    assert response.headers["X-Request-ID"] != "injected"


# --- CORS ---


@pytest.fixture
def cors_client(make_client):
    return make_client(cors_allowed_origins=(ORIGIN,))


def preflight(client, origin, method="POST"):
    headers = {
        "Origin": origin,
        "Access-Control-Request-Method": method,
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    return client.options(ITEMS, headers=headers)


def test_configured_origin_may_read_responses(cors_client):
    response = cors_client.get(HEALTH, headers={"Origin": ORIGIN})

    assert response.headers["Access-Control-Allow-Origin"] == ORIGIN


def test_other_origin_may_not_read_responses(cors_client):
    response = cors_client.get(HEALTH, headers={"Origin": "https://evil.example"})

    assert "Access-Control-Allow-Origin" not in response.headers


def test_configured_origin_may_read_errors(cors_client):
    response = cors_client.get(ITEMS, headers={"Origin": ORIGIN})

    assert_error(response, ErrorCode.UNAUTHENTICATED, 401)
    assert response.headers["Access-Control-Allow-Origin"] == ORIGIN


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
def test_accepted_preflight(cors_client, method):
    response = preflight(cors_client, ORIGIN, method)

    assert response.status_code == 204
    assert response.content == b""
    assert response.headers["Access-Control-Allow-Origin"] == ORIGIN
    assert method in response.headers["Access-Control-Allow-Methods"]
    allowed_headers = response.headers["Access-Control-Allow-Headers"].lower()
    assert "authorization" in allowed_headers
    assert "content-type" in allowed_headers
    assert response.headers["X-Request-ID"]


def test_rejected_preflight_is_json(cors_client):
    response = preflight(cors_client, "https://evil.example")

    assert 400 <= response.status_code < 500
    assert response.json()["error"]["requestId"] == response.headers["X-Request-ID"]
    assert "Access-Control-Allow-Origin" not in response.headers


# --- Unexpected exceptions ---


@pytest.fixture
def broken_repository(repository, monkeypatch):
    def crash(uid):
        raise RuntimeError("secret-detail")

    monkeypatch.setattr(repository, "list_items", crash)


def test_unexpected_exception_becomes_a_defined_error(broken_repository, cors_client):
    response = cors_client.get(ITEMS, headers=ALICE | {"Origin": ORIGIN})

    assert_error(response, ErrorCode.INTERNAL_ERROR, 500)
    assert "secret-detail" not in response.text
    assert "Traceback" not in response.text
    assert response.headers["Access-Control-Allow-Origin"] == ORIGIN


def test_unexpected_exception_is_logged(broken_repository, client, log_recorder):
    logs = log_recorder()

    client.get(ITEMS, headers=ALICE)

    assert "secret-detail" in logs.text


# --- Body size ---

LIMIT = 200
BODY = json.dumps({"name": "Milk"}).encode()
JSON_HEADERS = ALICE | {"Content-Type": "application/json"}


@pytest.fixture
def limited_client(make_client):
    return make_client(max_body_bytes=LIMIT)


def test_body_with_the_maximum_size(limited_client):
    response = limited_client.post(ITEMS, content=BODY.ljust(LIMIT), headers=JSON_HEADERS)

    assert response.is_success


def test_too_large_body(limited_client, repository):
    response = limited_client.post(ITEMS, content=BODY.ljust(LIMIT + 1), headers=JSON_HEADERS)

    assert_error(response, ErrorCode.PAYLOAD_TOO_LARGE, 413)
    assert not repository.items


def test_streamed_body_without_content_length(limited_client, repository):
    def chunks(size):
        body = BODY.ljust(size)
        yield from (body[i : i + 50] for i in range(0, size, 50))

    accepted = limited_client.post(ITEMS, content=chunks(LIMIT), headers=JSON_HEADERS)
    assert accepted.is_success

    rejected = limited_client.post(ITEMS, content=chunks(LIMIT + 1), headers=JSON_HEADERS)
    assert_error(rejected, ErrorCode.PAYLOAD_TOO_LARGE, 413)
    assert len(repository.items["alice"]) == 1


@pytest.mark.parametrize("content_length", [b"5", b"abc", b"-1"])
def test_wrong_content_length_does_not_bypass_the_limit(limited_client, repository, content_length):
    sent = []
    chunks = [BODY.ljust(150), b" " * 150]

    async def receive():
        if chunks:
            body = chunks.pop(0)
            return {"type": "http.request", "body": body, "more_body": bool(chunks)}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": ITEMS,
        "raw_path": ITEMS.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [
            (b"host", b"testserver"),
            (b"authorization", b"Bearer alice"),
            (b"content-type", b"application/json"),
            (b"content-length", content_length),
        ],
        "client": ("127.0.0.1", 1234),
        "server": ("testserver", 80),
    }
    asyncio.run(limited_client.app(scope, receive, send))

    assert 400 <= sent[0]["status"] < 500
    assert not repository.items


def test_lifespan_is_supported(client):
    with client:
        assert client.get(HEALTH).status_code == 200
