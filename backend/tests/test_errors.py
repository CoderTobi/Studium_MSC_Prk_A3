import json

import pytest
from fakes import ALICE, API, BATCH, HEALTH, ITEMS, RECOMMENDATIONS, assert_error
from fastapi import APIRouter

from shopping_list.errors import ApiError, ErrorCode, RouteMethodIndex, error_response, field_errors

CLIENT_ERRORS = [
    ErrorCode.VALIDATION_ERROR,
    ErrorCode.PROMPT_EMPTY,
    ErrorCode.PROMPT_TOO_LONG,
    ErrorCode.UNAUTHENTICATED,
    ErrorCode.ITEM_NOT_FOUND,
    ErrorCode.NOT_FOUND,
    ErrorCode.METHOD_NOT_ALLOWED,
    ErrorCode.ITEM_LIMIT_REACHED,
    ErrorCode.PAYLOAD_TOO_LARGE,
    ErrorCode.UNSUPPORTED_MEDIA_TYPE,
    ErrorCode.PROMPT_REJECTED,
    ErrorCode.RATE_LIMIT_EXCEEDED,
]
SERVER_ERRORS = [
    ErrorCode.INTERNAL_ERROR,
    ErrorCode.AI_INVALID_RESPONSE,
    ErrorCode.AI_UNAVAILABLE,
    ErrorCode.AI_TIMEOUT,
]


def body_of(response) -> dict:
    return json.loads(response.body)["error"]


@pytest.mark.parametrize("code", ErrorCode)
def test_every_code_has_a_defined_response(code):
    response = error_response(code)

    assert response.status_code >= 400
    assert response.headers["content-type"].startswith("application/json")
    error = body_of(response)
    assert error["code"] == code.value
    assert error["message"]
    assert "requestId" in error


@pytest.mark.parametrize("code", CLIENT_ERRORS)
def test_client_errors(code):
    assert 400 <= error_response(code).status_code < 500


@pytest.mark.parametrize("code", SERVER_ERRORS)
def test_server_errors(code):
    assert 500 <= error_response(code).status_code < 600


@pytest.mark.parametrize(
    ("code", "status"),
    [
        (ErrorCode.UNAUTHENTICATED, 401),
        (ErrorCode.ITEM_NOT_FOUND, 404),
        (ErrorCode.NOT_FOUND, 404),
        (ErrorCode.METHOD_NOT_ALLOWED, 405),
        (ErrorCode.PAYLOAD_TOO_LARGE, 413),
        (ErrorCode.UNSUPPORTED_MEDIA_TYPE, 415),
        (ErrorCode.RATE_LIMIT_EXCEEDED, 429),
        (ErrorCode.INTERNAL_ERROR, 500),
        (ErrorCode.AI_TIMEOUT, 504),
    ],
)
def test_standard_status_codes(code, status):
    assert error_response(code).status_code == status


def test_message_details_and_headers():
    details = [{"field": "name", "issue": "too long"}]

    response = error_response(
        ErrorCode.VALIDATION_ERROR, "Custom message", details=details, headers={"X-Test": "1"}
    )

    assert body_of(response)["message"] == "Custom message"
    assert body_of(response)["details"] == details
    assert response.headers["X-Test"] == "1"


def test_optional_fields_are_left_out():
    assert set(body_of(error_response(ErrorCode.NOT_FOUND))) == {"code", "message", "requestId"}


def test_retry_after():
    response = error_response(ErrorCode.RATE_LIMIT_EXCEEDED, retry_after_seconds=7)

    assert response.headers["Retry-After"] == "7"
    assert body_of(response)["retryAfterSeconds"] == 7


def test_api_error_has_a_default_message():
    assert ApiError(ErrorCode.NOT_FOUND).code == ErrorCode.NOT_FOUND
    assert str(ApiError(ErrorCode.NOT_FOUND))


def test_field_errors_name_the_field_but_not_the_input():
    errors = [
        {
            "type": "string_too_long",
            "loc": ("body", "items", 0, "name"),
            "msg": "String is too long",
            "input": "rejected-input",
            "ctx": {"max_length": 5},
        }
    ]

    [entry] = field_errors(errors)

    assert "rejected-input" not in str(entry)
    assert any("name" in value for value in entry.values())
    assert "String is too long" in entry.values()


def test_number_of_field_errors_is_limited():
    error = {"type": "missing", "loc": ("name",), "msg": "Field required", "input": {}}

    assert 1 <= len(field_errors([error] * 10_000)) < 10_000


def test_allowed_methods_of_all_matching_routes():
    router = APIRouter(prefix="/things")
    router.add_api_route("", lambda: None, methods=["GET"])
    router.add_api_route("", lambda: None, methods=["POST"])
    router.add_api_route("/{thing_id}", lambda: None, methods=["DELETE"])
    index = RouteMethodIndex("/api", [router])

    def methods(path):
        return {method.strip() for method in index.allowed_methods(path).split(",")}

    assert methods("/api/things") == {"GET", "POST"}
    assert methods("/api/things/5") == {"DELETE"}


# --- Errors of the framework ---


@pytest.mark.parametrize("path", ["/", "/unknown", f"{API}/unknown", f"{ITEMS}/a/b/c"])
def test_unknown_route(client, path):
    assert_error(client.get(path, headers=ALICE), ErrorCode.NOT_FOUND, 404)


@pytest.mark.parametrize(
    ("method", "path", "allowed"),
    [
        ("PUT", ITEMS, {"GET", "POST"}),
        ("DELETE", ITEMS, {"GET", "POST"}),
        ("GET", RECOMMENDATIONS, {"POST"}),
        ("PUT", BATCH, {"POST", "DELETE"}),
        ("POST", HEALTH, {"GET"}),
    ],
)
def test_wrong_method(client, method, path, allowed):
    response = client.request(method, path, headers=ALICE)

    assert_error(response, ErrorCode.METHOD_NOT_ALLOWED, 405)
    methods = {m.strip() for m in response.headers["Allow"].split(",")}
    assert methods
    assert methods <= allowed | {"HEAD", "OPTIONS"}
    if path == ITEMS:
        assert allowed <= methods
