import logging
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fakes import FakeAIClient, FakeAuthenticator, FakeOllama, InMemoryRepository
from fastapi.testclient import TestClient

from shopping_list.config import Settings
from shopping_list.main import create_app


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    """``create_app`` may configure logging globally; undo that after every test."""
    loggers = [logging.getLogger(name) for name in (None, "shopping_list")]
    saved = [
        (lg, lg.level, lg.propagate, lg.disabled, lg.handlers[:], lg.filters[:]) for lg in loggers
    ]
    yield
    for logger, level, propagate, disabled, handlers, filters in saved:
        logger.setLevel(level)
        logger.propagate = propagate
        logger.disabled = disabled
        logger.handlers[:] = handlers
        logger.filters[:] = filters


class LogRecorder(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if record.exc_info:
            message += "\n" + logging.Formatter().formatException(record.exc_info)
        self.messages.append(message)

    @property
    def text(self) -> str:
        return "\n".join(self.messages)


@pytest.fixture
def log_recorder() -> Callable[[], LogRecorder]:
    """Starts recording all logs. Call it after ``create_app``, which configures logging."""

    def start() -> LogRecorder:
        recorder = LogRecorder()
        logging.getLogger().addHandler(recorder)
        backend_logger = logging.getLogger("shopping_list")
        backend_logger.setLevel(logging.DEBUG)
        if not backend_logger.propagate:
            backend_logger.addHandler(recorder)
        return recorder

    return start


@pytest.fixture
def repository() -> InMemoryRepository:
    return InMemoryRepository()


@pytest.fixture
def ai_client() -> FakeAIClient:
    return FakeAIClient()


@pytest.fixture
def ollama() -> Iterator[FakeOllama]:
    server = FakeOllama()
    yield server
    server.close()


MakeClient = Callable[..., TestClient]


@pytest.fixture
def make_client(repository: InMemoryRepository, ai_client: FakeAIClient) -> MakeClient:
    """Builds a client for an app with the given settings.

    The storage, the model and the authentication are fakes, unless they are overridden.
    ``None`` selects the real implementation.
    """

    def make(
        *,
        ai: Any = ai_client,
        authenticator: Any = FakeAuthenticator(),  # noqa: B008
        **settings: Any,
    ) -> TestClient:
        settings.setdefault("google_cloud_project", "test-project")
        app = create_app(
            Settings(**settings),
            repository=repository,
            ai_client=ai,
            authenticator=authenticator,
        )
        return TestClient(app, raise_server_exceptions=False)

    return make


@pytest.fixture
def client(make_client: MakeClient) -> TestClient:
    return make_client()
