import pytest
from fakes import ALICE, HEALTH, RECOMMENDATIONS


def ask(client):
    return client.post(RECOMMENDATIONS, json={"prompt": "secret-meal"}, headers=ALICE)


def test_health_without_ai_calls(client):
    response = client.get(HEALTH)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["uptimeSeconds"] >= 0
    assert body["ai"] == {
        "enabled": True,
        "available": True,
        "latencyMs": {"last": None, "average": None},
        "tokens": {"prompt": 0, "output": 0, "total": 0},
        "errorRate": None,
    }


def test_health_works_if_the_ai_is_down(client, ai_client):
    ai_client.available = False

    response = client.get(HEALTH)

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["ai"]["available"] is False


def test_health_reports_the_kill_switch(make_client):
    ai = make_client(ai_disabled=True).get(HEALTH).json()["ai"]

    assert ai["enabled"] is False
    assert not ai["available"]


def test_health_is_not_rate_limited(make_client):
    client = make_client(rate_limit_general_per_minute=1)

    assert {client.get(HEALTH).status_code for _ in range(5)} == {200}


@pytest.fixture
def ollama_app(make_client, ollama):
    return make_client(ai=None, ollama_url=ollama.url, ollama_model="secret-model")


def test_health_shows_the_metrics_of_the_ai_calls(ollama_app, ollama):
    ollama.reply({"items": ["Milk"]}, prompt_eval_count=30, eval_count=12)
    ask(ollama_app)
    ollama.reply("Here is a poem", prompt_eval_count=10, eval_count=5)
    ask(ollama_app)

    ai = ollama_app.get(HEALTH).json()["ai"]

    assert ai["available"] is True
    assert ai["tokens"] == {"prompt": 40, "output": 17, "total": 57}
    assert ai["errorRate"] == pytest.approx(0.5)
    assert isinstance(ai["latencyMs"]["last"], int)
    assert isinstance(ai["latencyMs"]["average"], int)


def test_health_check_does_not_call_the_model(ollama_app, ollama):
    ollama_app.get(HEALTH)

    assert ollama.chat_payloads() == []


def test_health_does_not_reveal_confidential_data(ollama_app, ollama):
    ask(ollama_app)

    text = ollama_app.get(HEALTH).text

    for secret in ("secret-meal", "secret-model", "Spaghetti", "alice", ollama.url):
        assert secret not in text
