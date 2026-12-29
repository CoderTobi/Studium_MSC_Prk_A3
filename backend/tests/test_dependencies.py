"""``json_body`` on a route of its own. The routers call it on import."""

from typing import Annotated

import pytest
from fastapi import Depends

from shopping_list.dependencies import json_body
from shopping_list.models import NewItem


@pytest.fixture
def echo_client(client):
    def echo(item: Annotated[NewItem, Depends(json_body(NewItem))]) -> str:
        return item.name

    client.app.add_api_route("/echo", echo, methods=["POST"])
    return client


def post(client, content_type, body=b'{"name": "Milk"}'):
    return client.post("/echo", content=body, headers={"Content-Type": content_type})


@pytest.mark.parametrize(
    "content_type",
    [
        "application/json",
        "Application/JSON ; charset=utf-8",
        "application/json; charset=utf-8; a=b",
    ],
)
def test_valid_body(echo_client, content_type):
    response = post(echo_client, content_type)
    assert response.status_code == 200
    assert response.json() == "Milk"


@pytest.mark.parametrize(
    "content_type", ["text/plain", "application/json-x", "a=b; application/json"]
)
def test_wrong_content_type(echo_client, content_type):
    response = post(echo_client, content_type)
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"


def test_invalid_body(echo_client):
    response = post(echo_client, "application/json", b'{"name": " "}')
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"] == [{"field": "name", "issue": "must not be empty"}]
