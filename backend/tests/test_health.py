import pytest

from tests.fakes import FakeAIClient

EMPTY_AI = {
    "enabled": True,
    "available": True,
    "latencyMs": {"last": None, "average": None},
    "tokens": {"prompt": 0, "output": 0, "total": 0},
    "errorRate": None,
}


def test_health_is_ok_without_auth(make_client):
    # A given authenticator turns debug mode off; health must not even call it.
    client = make_client(ai_client=FakeAIClient(), authenticator=object())
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    uptime = body.pop("uptimeSeconds")
    assert isinstance(uptime, int) and uptime >= 0
    assert body == {"status": "ok", "ai": EMPTY_AI}


def test_health_reports_uptime(make_client):
    client = make_client(ai_client=FakeAIClient())
    client.app.state.started_at -= 100
    assert 100 <= client.get("/api/v1/health").json()["uptimeSeconds"] < 160


def test_health_reports_metrics(make_client):
    client = make_client(ai_client=FakeAIClient())
    metrics = client.app.state.ai_metrics
    metrics.record_call(100.4, failed=False)
    metrics.record_call(201.4, failed=False)
    metrics.record_call(None, failed=True)
    metrics.record_tokens(120, 34)
    assert client.get("/api/v1/health").json()["ai"] == {
        "enabled": True,
        "available": True,
        "latencyMs": {"last": 201, "average": 151},
        "tokens": {"prompt": 120, "output": 34, "total": 154},
        "errorRate": 0.3333,
    }


@pytest.mark.parametrize("ai_client", [FakeAIClient(available=False), None])
def test_health_is_ok_when_ai_is_unavailable(make_client, ai_client):
    # None: the real client with an unreachable Ollama
    response = make_client(ai_client=ai_client).get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["ai"]["available"] is False


def test_health_has_request_id_and_no_rate_limit_headers(client):
    response = client.get("/api/v1/health")
    assert response.headers["X-Request-ID"]
    assert not any(name.lower().startswith("ratelimit") for name in response.headers)


def test_health_is_not_rate_limited(make_client):
    client = make_client(rate_limit_general_per_minute=1)
    assert all(client.get("/api/v1/health").status_code == 200 for _ in range(5))
