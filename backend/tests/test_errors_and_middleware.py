import asyncio
import json
import re
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException

from shopping_list.config import Settings
from shopping_list.errors import (
    ApiError,
    ErrorCode,
    RouteMethodIndex,
    error_response,
    field_errors,
)
from shopping_list.main import create_app
from shopping_list.middleware import (
    BodySizeLimitMiddleware,
    ErrorGuardMiddleware,
    RequestContextMiddleware,
)
from shopping_list.rate_limit import STATE_KEY, RateLimitDecision
from shopping_list.request_context import current_request_id
from tests.conftest import logged
from tests.fakes import InMemoryItemRepository

ORIGIN = "http://localhost:5173"


def assert_error(response, status, code):
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/json")
    error = response.json()["error"]
    assert error["code"] == code
    assert error["message"]
    assert error["requestId"] == response.headers["X-Request-ID"]
    return error


START = {"type": "http.response.start", "status": 200, "headers": []}
BODY = {"type": "http.response.body", "body": b"ok"}


def http_scope(**extra: Any) -> dict[str, Any]:
    return {"type": "http", "method": "GET", "path": "/x", "headers": [], **extra}


async def no_receive():
    raise AssertionError("the body must not be read")


class SentMessages(list):
    """An ASGI ``send`` that remembers the messages."""

    async def __call__(self, message):
        self.append(message)


class TestApiError:
    def test_is_named_after_its_code(self):
        # That is what a traceback shows.
        assert str(ApiError(ErrorCode.ITEM_NOT_FOUND)) == "ITEM_NOT_FOUND"

    def test_headers_reach_the_response(self, client):
        def fail():
            raise ApiError(ErrorCode.ITEM_NOT_FOUND, headers={"X-Extra": "1"})

        client.app.add_api_route("/fail", fail)
        response = client.get("/fail")
        assert_error(response, 404, "ITEM_NOT_FOUND")
        assert response.headers["X-Extra"] == "1"

    @pytest.mark.parametrize(
        ("code", "seconds"), [(ErrorCode.AI_TIMEOUT, 5), (ErrorCode.RATE_LIMIT_EXCEEDED, None)]
    )
    def test_no_retry_after(self, code, seconds):
        response = error_response(code, retry_after_seconds=seconds)
        assert "Retry-After" not in response.headers
        assert "retryAfterSeconds" not in json.loads(response.body)["error"]


class TestFrameworkErrors:
    def test_unmapped_http_status_is_an_internal_error(self, client, app_logs):
        def teapot():
            raise HTTPException(418)

        client.app.add_api_route("/teapot", teapot)
        assert_error(client.get("/teapot"), 500, "INTERNAL_ERROR")
        # Handled on purpose, not by ErrorGuardMiddleware after a crash in the handler.
        assert [level for level, _ in logged(app_logs, "http")] == ["INFO"]

    def test_allowed_methods_ignore_websocket_routes(self):
        router = APIRouter()
        router.add_api_route("/x", lambda: None, methods=["GET"])
        router.add_api_websocket_route("/x", lambda: None)
        assert RouteMethodIndex("/api", [router]).allowed_methods("/api/x") == "GET"

    def test_unknown_route(self, client):
        assert_error(client.get("/nope"), 404, "NOT_FOUND")

    def test_unknown_route_under_prefix(self, client):
        assert_error(client.get("/api/v1/nope"), 404, "NOT_FOUND")

    def test_wrong_method(self, client):
        response = client.put("/api/v1/items")
        assert_error(response, 405, "METHOD_NOT_ALLOWED")
        assert "GET" in response.headers["Allow"]

    def test_allow_header_lists_all_methods(self, client):
        allowed = {m.strip() for m in client.put("/api/v1/items").headers["Allow"].split(",")}
        assert {"GET", "POST"} <= allowed

    def test_wrong_method_on_health(self, client):
        response = client.post("/api/v1/health")
        assert_error(response, 405, "METHOD_NOT_ALLOWED")
        assert "GET" in response.headers["Allow"]

    @pytest.mark.parametrize("path", ["/api/v1/items/", "/api/v1/health/", "/api/v1/items/batch/"])
    def test_trailing_slash_is_not_redirected(self, client, path):
        response = client.get(path, follow_redirects=False)
        assert_error(response, 404, "NOT_FOUND")

    def test_title_and_version_are_the_ones_of_the_contract(self, client):
        # ``info`` in api/openapi.yaml
        assert client.app.title == "AI Supported Shopping List API"
        assert client.app.version == "1.0.0"

    def test_no_openapi_or_docs_served(self, client):
        for path in ("/openapi.json", "/docs", "/redoc"):
            assert_error(client.get(path), 404, "NOT_FOUND")


class TestMediaType:
    URL = "/api/v1/items"

    def test_text_plain(self, client):
        response = client.post(
            self.URL, content=b'{"name":"x"}', headers={"Content-Type": "text/plain"}
        )
        assert_error(response, 415, "UNSUPPORTED_MEDIA_TYPE")

    def test_form_data(self, client):
        assert_error(client.post(self.URL, data={"name": "x"}), 415, "UNSUPPORTED_MEDIA_TYPE")

    def test_missing_content_type(self, client):
        response = client.post(self.URL, content=b'{"name":"x"}')
        assert_error(response, 415, "UNSUPPORTED_MEDIA_TYPE")

    def test_batch_and_recommendations(self, client):
        for url in ("/api/v1/items/batch", "/api/v1/recommendations"):
            response = client.post(url, content=b"{}", headers={"Content-Type": "text/plain"})
            assert_error(response, 415, "UNSUPPORTED_MEDIA_TYPE")


class TestBodySize:
    URL = "/api/v1/items"

    def test_content_length_too_large(self, make_client):
        client = make_client(max_body_bytes=100)
        response = client.post(self.URL, json={"name": "a" * 99, "source": "manual"})
        assert_error(response, 413, "PAYLOAD_TOO_LARGE")

    def test_content_length_is_checked_before_the_body_is_read(self):
        async def app(scope, receive, send):
            raise AssertionError("must not be called")

        sent = SentMessages()
        scope = http_scope(headers=[(b"content-length", b"11")])
        asyncio.run(BodySizeLimitMiddleware(app, max_bytes=10)(scope, no_receive, sent))
        assert sent[0]["status"] == 413

    def test_largest_allowed_body(self, make_client):
        client = make_client(max_body_bytes=100)
        headers = {"Content-Type": "application/json"}
        body = b'{"name":"a"}'.ljust(100)
        assert client.post(self.URL, content=body, headers=headers).status_code == 201
        streamed = client.post(self.URL, content=iter([body[:50], body[50:]]), headers=headers)
        assert streamed.status_code == 201

    def test_small_body_is_fine(self, make_client):
        client = make_client(max_body_bytes=100)
        assert client.post(self.URL, json={"name": "a"}).status_code == 201

    def test_default_limit_is_16_kib(self, client):
        assert_error(
            client.post(
                self.URL,
                content=b" " * (16 * 1024 + 1),
                headers={"Content-Type": "application/json"},
            ),
            413,
            "PAYLOAD_TOO_LARGE",
        )

    def test_streamed_body_without_content_length(self, make_client):
        client = make_client(max_body_bytes=100)

        def chunks():
            for _ in range(10):
                yield b" " * 50

        response = client.post(
            self.URL, content=chunks(), headers={"Content-Type": "application/json"}
        )
        assert_error(response, 413, "PAYLOAD_TOO_LARGE")

    def test_streamed_body_with_middleware_directly(self):
        sent: list[dict] = []
        read: list[bytes] = []

        async def app(scope, receive, send):
            try:
                while True:
                    message = await receive()
                    read.append(message.get("body", b""))
                    if not message.get("more_body"):
                        break
            except ApiError:
                await send({"type": "http.response.start", "status": 413, "headers": []})
                await send({"type": "http.response.body", "body": b""})
                return
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        middleware = BodySizeLimitMiddleware(app, max_bytes=10)
        messages = iter(
            [
                {"type": "http.request", "body": b"123456", "more_body": True},
                {"type": "http.request", "body": b"789012", "more_body": False},
            ]
        )

        async def receive():
            return next(messages)

        async def send(message):
            sent.append(message)

        scope = {"type": "http", "method": "POST", "path": "/", "headers": []}
        asyncio.run(middleware(scope, receive, send))
        assert sent[0]["status"] == 413

    def test_invalid_content_length_does_not_crash_middleware(self, make_client):
        client = make_client(max_body_bytes=100)
        response = client.post(self.URL, json={"name": "a"}, headers={"Content-Length": "abc"})
        assert response.status_code != 500


class TestInternalError:
    @pytest.fixture
    def boom_client(self):
        settings = Settings(auth_disabled=True)
        app = create_app(settings, repository=InMemoryItemRepository())

        @app.get("/boom")
        def boom():
            raise RuntimeError("secret internal detail /etc/passwd")

        return TestClient(app, raise_server_exceptions=False)

    def test_500_is_generic_json(self, boom_client):
        response = boom_client.get("/boom")
        error = assert_error(response, 500, "INTERNAL_ERROR")
        assert "secret" not in response.text
        assert "RuntimeError" not in response.text
        assert "Traceback" not in response.text
        assert error["message"] == "Something went wrong. Please try again later."

    def test_500_has_cors_headers(self, boom_client):
        response = boom_client.get("/boom", headers={"Origin": ORIGIN})
        assert response.headers["access-control-allow-origin"] == ORIGIN

    def test_repository_failure_is_500(self, make_client):
        client = make_client()

        def fail(uid):
            raise ConnectionError("firestore down: secret-host")

        client.app.state.repository.list_items = fail
        response = client.get("/api/v1/items")
        assert_error(response, 500, "INTERNAL_ERROR")
        assert "secret-host" not in response.text

    def test_500_is_logged(self, boom_client, app_logs):
        boom_client.get("/boom")
        assert ("ERROR", "Unhandled error while processing the request") in logged(app_logs, "http")

    def test_failure_after_the_response_started(self):
        async def app(scope, receive, send):
            await send(START)
            raise RuntimeError("boom")

        # A second response can't be sent any more; the server has to close the connection.
        sent = SentMessages()
        with pytest.raises(RuntimeError, match="boom"):
            asyncio.run(ErrorGuardMiddleware(app)(http_scope(), no_receive, sent))
        assert sent == [START]

    def test_app_keeps_working_after_a_500(self, boom_client):
        boom_client.get("/boom")
        assert boom_client.get("/api/v1/health").status_code == 200


class TestRequestId:
    def test_every_response_has_a_unique_id(self, client):
        ids = {client.get("/api/v1/health").headers["X-Request-ID"] for _ in range(3)}
        assert len(ids) == 3

    def test_client_supplied_id_is_ignored(self, client):
        response = client.get("/nope", headers={"X-Request-ID": "attacker-chosen"})
        assert response.headers["X-Request-ID"] != "attacker-chosen"
        assert "attacker-chosen" not in response.text

    @pytest.mark.parametrize(
        ("method", "path", "kwargs", "status"),
        [
            ("GET", "/api/v1/nope", {}, 404),
            ("PUT", "/api/v1/items", {}, 405),
            ("GET", "/api/v1/items", {"headers": {"Authorization": "Bearer x"}}, 401),
            ("POST", "/api/v1/items", {"json": {"name": ""}}, 400),
            ("DELETE", "/api/v1/items/missing", {}, 404),
            ("POST", "/api/v1/recommendations", {"json": {"prompt": "a"}}, 503),
        ],
    )
    def test_error_body_matches_header(self, client, method, path, kwargs, status):
        response = client.request(method, path, **kwargs)
        error = assert_error(response, status, response.json()["error"]["code"])
        assert set(error) <= {"code", "message", "requestId", "details", "retryAfterSeconds"}
        assert len(error["requestId"]) <= 64

    def test_id_is_only_set_during_the_request(self):
        seen = []

        async def app(scope, receive, send):
            seen.append(current_request_id())

        async def run():
            await RequestContextMiddleware(app)(http_scope(), no_receive, SentMessages())
            seen.append(current_request_id())

        asyncio.run(run())
        assert seen[0] != "-"
        assert seen[1] == "-"


class TestAccessLog:
    def test_request_is_logged(self, client, app_logs):
        client.get("/api/v1/nope?secret=1")
        [(level, message)] = logged(app_logs, "http")
        assert level == "INFO"
        assert re.fullmatch(r"GET /api/v1/nope -> 404 \(\d+\.\d ms\)", message)

    def test_path_cannot_break_the_log_format(self, client, app_logs):
        client.get("/a%0AINFO%1B[31m forged")
        [(_, message)] = logged(app_logs, "http")
        assert message.startswith("GET /a?INFO?[31m forged -> 404 ")

    def test_long_path_is_cut(self, client, app_logs):
        client.get("/" + "a" * 300)
        [(_, message)] = logged(app_logs, "http")
        assert message.startswith(f"GET /{'a' * 199} -> 404 ")

    def test_duration(self, app_logs, monkeypatch):
        clock = SimpleNamespace(perf_counter=iter([10.0, 12.0]).__next__)
        monkeypatch.setattr("shopping_list.middleware.time", clock)

        async def app(scope, receive, send):
            await send(START)
            await send(BODY)

        asyncio.run(RequestContextMiddleware(app)(http_scope(), no_receive, SentMessages()))
        assert logged(app_logs, "http") == [("INFO", "GET /x -> 200 (2000.0 ms)")]

    def test_failure_without_response_is_logged_as_500(self, app_logs):
        async def app(scope, receive, send):
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError, match="boom"):
            asyncio.run(RequestContextMiddleware(app)(http_scope(), no_receive, SentMessages()))
        [(_, message)] = logged(app_logs, "http")
        assert message.startswith("GET /x -> 500 ")

    def test_server_without_request_state(self):
        # "state" is optional in ASGI. The rate limiter stores its decision there.
        async def app(scope, receive, send):
            scope["state"][STATE_KEY] = RateLimitDecision(True, 5, 4, 60)
            await send(START)

        sent = SentMessages()
        asyncio.run(RequestContextMiddleware(app)(http_scope(), no_receive, sent))
        assert (b"ratelimit-remaining", b"4") in sent[0]["headers"]


class TestCors:
    URL = "/api/v1/items"

    def preflight(self, client, origin, method="POST"):
        return client.options(
            self.URL,
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )

    def test_allowed_origin(self, client):
        response = self.preflight(client, ORIGIN)
        assert response.status_code == 204
        assert response.content == b""
        assert response.headers["access-control-allow-origin"] == ORIGIN
        assert "POST" in response.headers["access-control-allow-methods"]
        allow_headers = response.headers["access-control-allow-headers"].lower().split(", ")
        # Besides ours only the ones that every browser may send without asking.
        safelisted = {"accept", "accept-language", "content-language"}
        assert set(allow_headers) == {"authorization", "content-type"} | safelisted
        assert response.headers["access-control-max-age"] == "600"

    @pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
    def test_allowed_methods(self, client, method):
        assert self.preflight(client, ORIGIN, method).status_code == 204

    def test_disallowed_method(self, client):
        response = self.preflight(client, ORIGIN, "PUT")
        assert_error(response, 400, "VALIDATION_ERROR")

    def test_disallowed_origin(self, client):
        response = self.preflight(client, "https://evil.example")
        error = assert_error(response, 400, "VALIDATION_ERROR")
        assert error["message"] == "This cross-origin request is not allowed."
        assert "access-control-allow-origin" not in response.headers

    def test_configured_origins(self, make_client):
        client = make_client(cors_allowed_origins=("https://app.example",))
        assert self.preflight(client, "https://app.example").status_code == 204
        assert self.preflight(client, ORIGIN).status_code == 400

    def test_simple_request_exposes_headers(self, client):
        response = client.get(self.URL, headers={"Origin": ORIGIN})
        assert response.headers["access-control-allow-origin"] == ORIGIN
        exposed = {
            h.strip().lower() for h in response.headers["access-control-expose-headers"].split(",")
        }
        assert {
            "x-request-id",
            "ratelimit-limit",
            "ratelimit-remaining",
            "ratelimit-reset",
            "retry-after",
            "location",
        } <= exposed

    def test_error_responses_have_cors_headers(self, client):
        response = client.get("/nope", headers={"Origin": ORIGIN})
        assert response.status_code == 404
        assert response.headers["access-control-allow-origin"] == ORIGIN

    def test_disallowed_origin_gets_no_cors_headers(self, client):
        response = client.get(self.URL, headers={"Origin": "https://evil.example"})
        assert "access-control-allow-origin" not in response.headers

    def test_preflight_has_request_id(self, client):
        assert self.preflight(client, ORIGIN).headers["X-Request-ID"]


class TestFieldErrors:
    def test_location_formatting(self):
        errors = [{"loc": ("items", 2, "name"), "msg": "bad"}]
        assert field_errors(errors) == [{"field": "items[2].name", "issue": "bad"}]

    @pytest.mark.parametrize("prefix", ["body", "path", "query", "header", "cookie"])
    def test_prefix_stripping(self, prefix):
        assert field_errors([{"loc": (prefix, "name"), "msg": "m"}])[0]["field"] == "name"

    def test_prefix_only_stripped_at_start(self):
        assert field_errors([{"loc": ("items", "body"), "msg": "m"}])[0]["field"] == "items.body"

    def test_nested_lists(self):
        assert field_errors([{"loc": ("a", 0, 1, "b"), "msg": "m"}])[0]["field"] == "a[0][1].b"

    @pytest.mark.parametrize("loc", [(), ("body",)])
    def test_empty_location_is_body(self, loc):
        assert field_errors([{"loc": loc, "msg": "m"}])[0]["field"] == "body"

    def test_missing_location_and_message(self):
        assert field_errors([{}]) == [{"field": "body", "issue": "is invalid"}]

    def test_value_error_prefix_removed(self):
        errors = [{"loc": ("name",), "msg": "Value error, must not be empty"}]
        assert field_errors(errors)[0]["issue"] == "must not be empty"

    def test_input_value_is_not_echoed(self):
        errors = [{"loc": ("name",), "msg": "bad", "input": "secret", "ctx": {"error": "secret"}}]
        assert "secret" not in str(field_errors(errors))

    def test_limits(self):
        errors = [{"loc": ("f" * 300,), "msg": "m" * 500} for _ in range(80)]
        result = field_errors(errors)
        assert len(result) == 50
        assert len(result[0]["field"]) == 100
        assert len(result[0]["issue"]) == 200

    def test_details_in_response_are_capped(self, client):
        items = [{"name": ""}] * 20
        response = client.post("/api/v1/items/batch", json={"items": items})
        assert len(response.json()["error"]["details"]) == 20
