"""The AI kill switch (``AI_DISABLED=true``)."""

import pytest

from shopping_list.models import Recommendation
from tests.fakes import FakeAIClient

ITEMS = "/api/v1/items"
RECOMMENDATIONS = "/api/v1/recommendations"


class CountingAIClient(FakeAIClient):
    """Counts every use, including the availability check."""

    def __init__(self) -> None:
        super().__init__([Recommendation(name="Spaghetti")])
        self.uses = 0

    def recommend(self, prompt):
        self.uses += 1
        return super().recommend(prompt)

    def is_available(self):
        self.uses += 1
        return super().is_available()


@pytest.fixture
def ai():
    return CountingAIClient()


def test_recommendations_are_refused_without_contacting_the_ai(make_client, ai):
    client = make_client(ai_client=ai, ai_disabled=True)
    response = client.post(RECOMMENDATIONS, json={"prompt": "pasta"})
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "AI_DISABLED"
    assert error["requestId"] == response.headers["X-Request-ID"]
    assert ai.uses == 0


@pytest.mark.parametrize("body", [b"", b"not json", b'{"prompt": ""}'])
def test_the_body_is_not_checked(make_client, ai, body):
    client = make_client(ai_client=ai, ai_disabled=True)
    response = client.post(RECOMMENDATIONS, content=body)
    assert response.json()["error"]["code"] == "AI_DISABLED"


def test_authentication_and_rate_limit_come_first(make_client, ai, auth):
    client = make_client(ai_client=ai, ai_disabled=True, rate_limit_ai_per_minute=1)
    malformed = {"Authorization": "Bearer nonsense"}
    assert client.post(RECOMMENDATIONS, headers=malformed).status_code == 401
    assert client.post(RECOMMENDATIONS, headers=auth("alice")).status_code == 503
    assert client.post(RECOMMENDATIONS, headers=auth("alice")).status_code == 429


def test_health_reports_disabled_without_checking_the_ai(make_client, ai):
    client = make_client(ai_client=ai, ai_disabled=True)
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["ai"]["enabled"] is False
    assert response.json()["ai"]["available"] is False
    assert ai.uses == 0


def test_items_including_ai_items_work_as_usual(make_client, ai):
    client = make_client(ai_client=ai, ai_disabled=True)
    new = [
        {"name": "Milk", "source": "manual"},
        {"name": "Tomatoes", "source": "ai_recommendation"},
    ]
    created = client.post(f"{ITEMS}/batch", json={"items": new})
    assert created.status_code == 201
    items = client.get(ITEMS).json()["items"]
    assert [{"name": i["name"], "source": i["source"]} for i in items] == new
    assert client.delete(f"{ITEMS}/{items[1]['id']}").status_code == 204
    assert [i["name"] for i in client.get(ITEMS).json()["items"]] == ["Milk"]


@pytest.mark.parametrize("disabled", [True, False])
def test_startup_log(make_client, app_logs, disabled):
    with make_client(ai_disabled=disabled):
        pass
    assert ("AI recommendations are disabled" in app_logs.text) is disabled
    assert ("Using Ollama at" in app_logs.text) is not disabled
