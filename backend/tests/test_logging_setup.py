import logging
import re

import pytest

from shopping_list.logging_setup import LOGGER_NAME, configure_logging, get_logger
from shopping_list.request_context import request_id_var


@pytest.fixture(autouse=True)
def app_logger(monkeypatch):
    """The app's root logger as it is before ``configure_logging`` was called."""
    logger = logging.getLogger(LOGGER_NAME)
    level = logger.level
    monkeypatch.setattr(logger, "handlers", [])
    monkeypatch.setattr(logger, "propagate", True)
    yield logger
    logger.setLevel(level)


def test_loggers_are_children_of_the_app_logger():
    assert get_logger("x").name == "shopping_list.x"


def test_format_with_request_id(capsys):
    configure_logging("INFO")
    token = request_id_var.set("request-1")
    try:
        get_logger("x").info("Hello %s", "world")
    finally:
        request_id_var.reset(token)
    get_logger("x").warning("No request")
    first, second = capsys.readouterr().err.splitlines()
    time = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}"
    assert re.fullmatch(rf"{time} INFO \[request-1\] shopping_list\.x: Hello world", first)
    assert re.fullmatch(rf"{time} WARNING \[-\] shopping_list\.x: No request", second)


def test_level(capsys):
    configure_logging("WARNING")
    get_logger("x").info("hidden")
    get_logger("x").warning("shown")
    err = capsys.readouterr().err
    assert "hidden" not in err
    assert "shown" in err


def test_configuring_twice_does_not_log_twice(capsys):
    configure_logging("INFO")
    configure_logging("INFO")
    get_logger("x").info("Hello")
    assert capsys.readouterr().err.count("Hello") == 1


def test_handlers_of_others_are_kept(app_logger, capsys):
    other = logging.NullHandler()
    app_logger.addHandler(other)
    configure_logging("INFO")
    get_logger("x").info("Hello")
    assert other in app_logger.handlers
    assert capsys.readouterr().err.count("Hello") == 1


def test_records_do_not_reach_the_root_logger(caplog):
    # Uvicorn or a library may configure the root logger, which would log everything twice.
    configure_logging("INFO")
    get_logger("x").info("Hello")
    assert caplog.records == []
