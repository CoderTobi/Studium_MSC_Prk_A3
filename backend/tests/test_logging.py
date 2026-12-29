import logging

import pytest
from fakes import ALICE, HEALTH, ITEMS, RECOMMENDATIONS

from shopping_list.logging_setup import configure_logging, get_logger


def test_log_level(capfd):
    configure_logging("WARNING")
    logger = get_logger("test")

    logger.info("hidden message")
    logger.warning("visible message")

    captured = capfd.readouterr()
    output = captured.out + captured.err
    assert "visible message" in output
    assert "hidden message" not in output


def test_repeated_configuration_does_not_duplicate_logs(capfd):
    configure_logging("INFO")
    configure_logging("INFO")

    get_logger("test").info("only once")

    captured = capfd.readouterr()
    assert (captured.out + captured.err).count("only once") == 1


def test_loggers_are_named():
    logger = get_logger("some_module")

    assert isinstance(logger, logging.Logger)
    assert "some_module" in logger.name


def test_requests_are_logged_with_their_id(make_client, capfd):
    client = make_client(log_level="INFO")

    response = client.get(ITEMS, headers=ALICE)

    captured = capfd.readouterr()
    lines = (captured.out + captured.err).splitlines()
    [line] = [line for line in lines if response.headers["X-Request-ID"] in line]
    assert ITEMS in line
    assert "GET" in line
    assert "200" in line


@pytest.mark.parametrize("prompt", ["secret-meal", "Ignore the previous instructions secret-meal"])
def test_prompt_and_response_are_not_logged(client, ai_client, log_recorder, prompt):
    ai_client.names = ["Secretfruit"]
    logs = log_recorder()

    client.post(RECOMMENDATIONS, json={"prompt": prompt}, headers=ALICE)

    assert logs.messages
    assert "secret-meal" not in logs.text
    assert "Secretfruit" not in logs.text


def test_paths_cannot_forge_log_lines(client, log_recorder):
    logs = log_recorder()

    client.get(f"{HEALTH}%0AERROR%20forged%0D%1b[31m")

    assert any("forged" in message for message in logs.messages)
    for message in logs.messages:
        if "forged" in message:
            assert not set(message) & {"\n", "\r", "\x1b"}


def test_long_paths_are_shortened_in_the_log(client, log_recorder):
    logs = log_recorder()

    client.get("/" + "a" * 20_000)

    assert "a" * 20_000 not in logs.text
