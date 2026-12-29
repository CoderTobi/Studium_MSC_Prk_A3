"""Test doubles and helpers shared by the test modules."""

import base64
import json
import threading
from collections.abc import Callable, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from shopping_list.errors import ApiError, ErrorCode
from shopping_list.models import Item, NewItem, Recommendation

API = "/api/v1"
ITEMS = f"{API}/items"
BATCH = f"{API}/items/batch"
RECOMMENDATIONS = f"{API}/recommendations"
HEALTH = f"{API}/health"

ALICE = {"Authorization": "Bearer alice"}
BOB = {"Authorization": "Bearer bob"}


class FakeClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeAuthenticator:
    """Accepts ``Bearer <uid>``."""

    def authenticate(self, authorization: str | None) -> str:
        scheme, _, uid = (authorization or "").partition(" ")
        if scheme != "Bearer" or not uid:
            raise ApiError(ErrorCode.UNAUTHENTICATED)
        return uid


class InMemoryRepository:
    """Follows the documented contract of ``ItemRepository``."""

    def __init__(self, item_limit: int = 100) -> None:
        self.item_limit = item_limit
        self.items: dict[str, list[Item]] = {}
        self.calls = 0
        self._next_id = 0

    def list_items(self, uid: str) -> list[Item]:
        self.calls += 1
        return list(self.items.get(uid, []))

    def create_items(self, uid: str, new_items: Sequence[NewItem]) -> list[Item]:
        self.calls += 1
        existing = self.items.setdefault(uid, [])
        if len(existing) + len(new_items) > self.item_limit:
            raise ApiError(ErrorCode.ITEM_LIMIT_REACHED)
        created = []
        for new_item in new_items:
            self._next_id += 1
            # 20 alphanumeric characters, like the IDs that Firestore generates.
            item_id = f"item{self._next_id:016d}"
            created.append(Item(id=item_id, name=new_item.name, source=new_item.source))
        existing.extend(created)
        return created

    def delete_item(self, uid: str, item_id: str) -> None:
        self.calls += 1
        items = self.items.get(uid, [])
        remaining = [item for item in items if item.id != item_id]
        if len(remaining) == len(items):
            raise ApiError(ErrorCode.ITEM_NOT_FOUND)
        self.items[uid] = remaining


class FakeAIClient:
    def __init__(self, names: Sequence[str] = ("Spaghetti", "Tomatoes")) -> None:
        self.names = list(names)
        self.error: Exception | None = None
        self.available = True
        self.prompts: list[str] = []

    def recommend(self, prompt: str) -> list[Recommendation]:
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return [Recommendation(name=name) for name in self.names]

    def is_available(self) -> bool:
        return self.available


def chat_reply(content: Any, **overrides: Any) -> dict[str, Any]:
    """An answer of Ollama's ``/api/chat`` endpoint."""
    if not isinstance(content, str):
        content = json.dumps(content)
    return {
        "model": "test-model",
        "created_at": "2026-01-01T00:00:00Z",
        "message": {"role": "assistant", "content": content},
        "done": True,
        "done_reason": "stop",
        "total_duration": 1_000_000,
        "prompt_eval_count": 11,
        "eval_count": 7,
    } | overrides


class FakeOllama:
    """A local HTTP server that speaks as much of the Ollama API as the backend needs."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.chat_status = 200
        self.chat_body: bytes = b""
        self.show_status = 200
        self.hang = False
        self._release = threading.Event()
        self.reply({"items": [{"name": "Spaghetti"}, {"name": "Tomatoes"}]})

        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", 0))
                fake.requests.append((self.path, json.loads(self.rfile.read(length))))
                if fake.hang:
                    fake._release.wait(5)
                    return
                if self.path == "/api/chat":
                    status, body = fake.chat_status, fake.chat_body
                elif self.path == "/api/show":
                    status, body = fake.show_status, b'{"details": {}, "model_info": {}}'
                else:
                    status, body = 404, b'{"error": "not found"}'
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass  # The client may hang up early, e.g. if the body is too large.

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )
        self._thread.start()

    def reply(self, content: Any, **overrides: Any) -> None:
        self.chat_body = json.dumps(chat_reply(content, **overrides)).encode()

    def chat_payloads(self) -> list[dict[str, Any]]:
        return [payload for path, payload in self.requests if path == "/api/chat"]

    def close(self) -> None:
        self._release.set()
        self._server.shutdown()
        self._server.server_close()


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_jwt(
    claims: Any,
    header: dict[str, Any] | None = None,
    sign: Callable[[bytes], bytes] = lambda _: b"signature",
) -> str:
    header = {"alg": "RS256", "typ": "JWT"} if header is None else header
    signed = f"{b64url(json.dumps(header).encode())}.{b64url(json.dumps(claims).encode())}"
    return f"{signed}.{b64url(sign(signed.encode()))}"


def assert_error(response: Any, code: ErrorCode, status: int | None = None) -> dict[str, Any]:
    """Every error must be well-formed JSON with a defined code; returns the error object."""
    assert response.headers["content-type"].startswith("application/json")
    assert set(response.json()) == {"error"}
    error = response.json()["error"]
    assert error["code"] == code
    assert isinstance(error["message"], str) and error["message"]
    assert error["requestId"] == response.headers["X-Request-ID"]
    if status is None:
        assert 400 <= response.status_code < 600
    else:
        assert response.status_code == status
    return error
