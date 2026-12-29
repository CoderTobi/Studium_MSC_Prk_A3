import json
import socket

import pytest

from shopping_list.ai_metrics import AIMetrics
from shopping_list.errors import ApiError, ErrorCode
from shopping_list.ollama import MAX_RESPONSE_BYTES, OllamaClient, build_messages


@pytest.fixture
def metrics() -> AIMetrics:
    return AIMetrics()


@pytest.fixture
def make_ollama_client(ollama, metrics):
    def make(**overrides) -> OllamaClient:
        arguments = {
            "base_url": ollama.url,
            "model": "test-model",
            "timeout_seconds": 5,
            "max_output_tokens": 123,
            "think": None,
            "metrics": metrics,
        }
        return OllamaClient(**arguments | overrides)

    return make


@pytest.fixture
def unreachable_url() -> str:
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{unused.getsockname()[1]}"


def assert_fails(client: OllamaClient, code: ErrorCode) -> ApiError:
    with pytest.raises(ApiError) as caught:
        client.recommend("pasta")
    assert caught.value.code == code
    return caught.value


# --- Request ---


def test_prompt_is_separated_from_the_instructions():
    messages = build_messages("pasta for two")

    assert messages[0]["role"] == "system"
    assert "pasta for two" not in messages[0]["content"]
    assert messages[-1]["role"] == "user"
    _, _, after_tag = messages[-1]["content"].partition("<meal_request>")
    assert "pasta for two" in after_tag.partition("</meal_request>")[0]


def test_instructions_do_not_depend_on_the_prompt():
    assert build_messages("pasta")[0] == build_messages("pizza")[0]


def test_request_to_ollama(ollama, make_ollama_client):
    make_ollama_client().recommend("pasta for two")

    [(path, payload)] = ollama.requests
    assert path == "/api/chat"
    assert payload["model"] == "test-model"
    assert payload["messages"] == build_messages("pasta for two")
    assert payload["stream"] is False
    assert payload["options"]["num_predict"] == 123


def test_output_format_only_allows_item_names(ollama, make_ollama_client):
    make_ollama_client().recommend("pasta")

    schema = ollama.chat_payloads()[0]["format"]
    assert schema["type"] == "object"
    assert set(schema["properties"]) == {"items"}
    assert set(schema["properties"]["items"]["items"]["properties"]) == {"name"}


@pytest.mark.parametrize("think", [True, False])
def test_thinking_can_be_configured(ollama, make_ollama_client, think):
    make_ollama_client(think=think).recommend("pasta")

    assert ollama.chat_payloads()[0]["think"] is think


def test_thinking_is_not_sent_if_unset(ollama, make_ollama_client):
    make_ollama_client(think=None).recommend("pasta")

    assert "think" not in ollama.chat_payloads()[0]


def test_base_url_with_trailing_slash(ollama, make_ollama_client):
    make_ollama_client(base_url=ollama.url + "/").recommend("pasta")

    assert ollama.requests[0][0] == "/api/chat"


# --- Response ---


def test_recommendations_are_returned(make_ollama_client):
    recommendations = make_ollama_client().recommend("pasta")

    assert [r.name for r in recommendations] == ["Spaghetti", "Tomatoes"]


@pytest.mark.parametrize("status", [400, 404, 500, 503])
def test_http_error(ollama, make_ollama_client, status):
    ollama.chat_status = status
    ollama.chat_body = b'{"error": "internal detail"}'

    error = assert_fails(make_ollama_client(), ErrorCode.AI_UNAVAILABLE)

    assert "internal detail" not in str(error)


def test_unreachable_server(make_ollama_client, unreachable_url):
    assert_fails(make_ollama_client(base_url=unreachable_url), ErrorCode.AI_UNAVAILABLE)


def test_timeout(ollama, make_ollama_client):
    ollama.hang = True

    assert_fails(make_ollama_client(timeout_seconds=0.1), ErrorCode.AI_TIMEOUT)


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"<html>",
        b"\xff\xfe",
        b"[]",
        b"null",
        b"{}",
        b'{"message": null}',
        b'{"message": "text"}',
        b'{"message": {"role": "assistant"}}',
        b'{"message": {"role": "assistant", "content": 5}}',
    ],
)
def test_response_that_is_no_chat_reply(ollama, make_ollama_client, body):
    ollama.chat_body = body

    assert_fails(make_ollama_client(), ErrorCode.AI_INVALID_RESPONSE)


@pytest.mark.parametrize("content", ["", "Here is a poem", {"poem": "text"}, '{"items": [{"na'])
def test_unusable_model_output(ollama, make_ollama_client, content):
    ollama.reply(content)

    assert_fails(make_ollama_client(), ErrorCode.AI_INVALID_RESPONSE)


def test_response_size_is_limited(ollama, make_ollama_client):
    ollama.reply({"items": ["Milk"]}, padding="x" * MAX_RESPONSE_BYTES)

    assert_fails(make_ollama_client(), ErrorCode.AI_INVALID_RESPONSE)


def test_response_with_the_maximum_size_is_accepted(ollama, make_ollama_client):
    ollama.reply({"items": ["Milk"]})
    ollama.chat_body = ollama.chat_body.ljust(MAX_RESPONSE_BYTES)

    assert [r.name for r in make_ollama_client().recommend("pasta")] == ["Milk"]


# --- Metrics ---


def test_successful_call_is_recorded(ollama, make_ollama_client, metrics):
    ollama.reply({"items": []}, prompt_eval_count=30, eval_count=12)
    client = make_ollama_client()
    client.recommend("pasta")
    client.recommend("pizza")

    snapshot = metrics.snapshot()
    assert (snapshot.prompt_tokens, snapshot.output_tokens) == (60, 24)
    assert snapshot.error_rate == 0
    assert 0 < snapshot.last_latency_ms < 5000


def test_tokens_of_an_unusable_answer_are_recorded(ollama, make_ollama_client, metrics):
    ollama.reply("Here is a poem", prompt_eval_count=30, eval_count=12)
    assert_fails(make_ollama_client(), ErrorCode.AI_INVALID_RESPONSE)

    snapshot = metrics.snapshot()
    assert (snapshot.prompt_tokens, snapshot.output_tokens) == (30, 12)
    assert snapshot.error_rate == 1
    assert snapshot.last_latency_ms is not None


@pytest.mark.parametrize("count", [None, "many", -5, 1.5, [], True])
def test_invalid_token_counts_are_ignored(ollama, make_ollama_client, metrics, count):
    ollama.reply({"items": ["Milk"]}, prompt_eval_count=count, eval_count=count)

    assert [r.name for r in make_ollama_client().recommend("pasta")] == ["Milk"]
    assert (metrics.snapshot().prompt_tokens, metrics.snapshot().output_tokens) == (0, 0)


def test_refused_connection_has_no_latency(make_ollama_client, unreachable_url, metrics):
    assert_fails(make_ollama_client(base_url=unreachable_url), ErrorCode.AI_UNAVAILABLE)

    assert metrics.snapshot().error_rate == 1
    assert metrics.snapshot().last_latency_ms is None


def test_timeout_is_recorded_as_failure(ollama, make_ollama_client, metrics):
    ollama.hang = True
    assert_fails(make_ollama_client(timeout_seconds=0.1), ErrorCode.AI_TIMEOUT)

    assert metrics.snapshot().error_rate == 1


def test_metrics_are_optional(make_ollama_client):
    assert make_ollama_client(metrics=None).recommend("pasta")


# --- Availability ---


def test_available_model(ollama, make_ollama_client, metrics):
    assert make_ollama_client().is_available() is True

    [(path, payload)] = ollama.requests
    assert path == "/api/show"
    assert "test-model" in payload.values()
    assert metrics.snapshot().error_rate is None


@pytest.mark.parametrize("status", [404, 500])
def test_missing_model_is_not_available(ollama, make_ollama_client, status):
    ollama.show_status = status

    assert make_ollama_client().is_available() is False


def test_unreachable_server_is_not_available(make_ollama_client, unreachable_url):
    assert make_ollama_client(base_url=unreachable_url).is_available() is False


# --- Logging ---


def test_model_and_tokens_are_logged_but_no_content(ollama, make_ollama_client, log_recorder):
    ollama.reply({"items": ["Secretfruit"]}, prompt_eval_count=4321, eval_count=8765)
    logs = log_recorder()

    make_ollama_client().recommend("secret-meal")

    assert "test-model" in logs.text
    assert "4321" in logs.text
    assert "8765" in logs.text
    assert "secret-meal" not in logs.text
    assert "Secretfruit" not in logs.text


@pytest.mark.parametrize("status", [200, 500])
def test_failures_are_logged_without_content(ollama, make_ollama_client, log_recorder, status):
    ollama.chat_status = status
    ollama.chat_body = json.dumps({"message": {"content": "secret-output"}}).encode()
    logs = log_recorder()

    with pytest.raises(ApiError):
        make_ollama_client().recommend("secret-meal")

    assert "secret-meal" not in logs.text
    assert "secret-output" not in logs.text
