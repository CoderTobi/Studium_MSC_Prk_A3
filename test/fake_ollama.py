"""Fake Ollama server for the regression test dry run in CI.

Answers POST /api/chat like Ollama with "stream": false. There is no model: for a prompt
from cases.yaml it returns the first alternative of each expected ingredient group, for
any other prompt a fixed list. So the numbers of a run against this server say nothing
about the quality of the model; they only show that the pipeline (backend image ->
Ollama API -> eval script -> report) works end to end.

POST /api/show, which the backend uses to check whether the model is available, always
succeeds.

Usage: uv run fake_ollama.py [--port 11434]
"""

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import yaml

CASES = Path(__file__).with_name("cases.yaml")
FALLBACK_ITEMS = ["bread", "butter", "cheese"]
# The backend wraps the user's prompt in these tags (shopping_list/ollama.py).
PROMPT_RE = re.compile(r"<meal_request>\n(.*)\n</meal_request>", re.DOTALL)


def load_answers() -> dict[str, list[str]]:
    cases = yaml.safe_load(CASES.read_text(encoding="utf-8"))["cases"]
    return {
        case["prompt"].strip(): [group[0] for group in case.get("expected_ingredients") or []]
        for case in cases
    }


class Handler(BaseHTTPRequestHandler):
    answers: ClassVar[dict[str, list[str]]] = {}

    def do_GET(self) -> None:  # Ollama answers "Ollama is running" on /
        self._send(200, b"Ollama is running", "text/plain")

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        request = json.loads(self.rfile.read(length))
        if self.path == "/api/show":  # availability check: every model exists
            self._send(200, b"{}")
            return
        if self.path != "/api/chat":
            self._send(404, b'{"error": "not found"}')
            return
        user = next(m["content"] for m in request["messages"] if m["role"] == "user")
        match = PROMPT_RE.search(user)
        prompt = match.group(1).strip() if match else ""
        items = self.answers.get(prompt, FALLBACK_ITEMS)
        body = {
            "model": request.get("model", "fake"),
            "message": {
                "role": "assistant",
                "content": json.dumps({"items": [{"name": name} for name in items]}),
            },
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": len(user.split()),
            "eval_count": 5 * len(items),
        }
        self._send(200, json.dumps(body).encode())

    def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=11434)
    args = parser.parse_args()
    Handler.answers = load_answers()
    # All interfaces, so the backend container can reach it. Only used in CI.
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)  # nosec B104
    print(f"Fake Ollama listening on port {args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
