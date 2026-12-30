"""Metrics about the AI calls and the availability of the AI service, for ``GET /health``.

Everything is kept in the backend's memory, like the rate limits: there is exactly one
backend instance, and the values reset when it restarts. Only numbers are stored, never
prompts or model output.
"""

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from shopping_list.logging_setup import get_logger

logger = get_logger("ai_metrics")

# Number of most recent calls that the average latency and the error rate cover.
CALL_WINDOW = 100

# How long a result of the availability check is reused.
AVAILABILITY_TTL_SECONDS = 10
# How long GET /health waits for a running check. Must stay well below the shortest
# timeout of the health probes (Cloud Run: 1 s).
AVAILABILITY_MAX_WAIT_SECONDS = 0.5


@dataclass(frozen=True, slots=True)
class AIMetricsSnapshot:
    last_latency_ms: float | None
    average_latency_ms: float | None
    prompt_tokens: int
    output_tokens: int
    error_rate: float | None


class AIMetrics:
    """Thread-safe counters, because requests run in a thread pool."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latencies_ms: deque[float] = deque(maxlen=CALL_WINDOW)
        self._prompt_tokens = 0
        self._output_tokens = 0
        # One entry per call: whether it failed.
        self._failures: deque[bool] = deque(maxlen=CALL_WINDOW)

    def record_call(self, latency_ms: float | None, *, failed: bool) -> None:
        """Count one finished call. ``latency_ms`` is ``None`` if it says nothing about
        the speed of the model, e.g. because the connection was refused."""
        with self._lock:
            self._failures.append(failed)
            if latency_ms is not None:
                self._latencies_ms.append(latency_ms)

    def record_tokens(self, prompt_tokens: int, output_tokens: int) -> None:
        with self._lock:
            self._prompt_tokens += prompt_tokens
            self._output_tokens += output_tokens

    def snapshot(self) -> AIMetricsSnapshot:
        with self._lock:
            latencies = self._latencies_ms
            failures = self._failures
            return AIMetricsSnapshot(
                last_latency_ms=latencies[-1] if latencies else None,
                average_latency_ms=sum(latencies) / len(latencies) if latencies else None,
                prompt_tokens=self._prompt_tokens,
                output_tokens=self._output_tokens,
                error_rate=sum(failures) / len(failures) if failures else None,
            )


class AvailabilityMonitor:
    """Runs ``check`` on demand, without letting it slow down or flood anything.

    The check runs in its own thread, at most one at a time, and its result is reused for
    ``ttl_seconds``. ``get`` waits at most ``max_wait_seconds`` for it and otherwise
    returns the previous result, or ``None`` if there is none yet.
    """

    def __init__(
        self,
        check: Callable[[], bool],
        ttl_seconds: float = AVAILABILITY_TTL_SECONDS,
        max_wait_seconds: float = AVAILABILITY_MAX_WAIT_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._check = check
        self._ttl = ttl_seconds
        self._max_wait = max_wait_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._running = False
        self._checked_at: float | None = None
        self._available: bool | None = None

    def get(self) -> bool | None:
        with self._lock:
            fresh = self._checked_at is not None and self._clock() - self._checked_at < self._ttl
            if fresh or self._running:
                return self._available
            done = threading.Event()
            threading.Thread(target=self._run, args=(done,), daemon=True).start()
            self._running = True
        # Only the caller that started the check waits for it.
        done.wait(self._max_wait)
        with self._lock:
            return self._available

    def _run(self, done: threading.Event) -> None:
        try:
            available = self._check()
        except Exception:
            logger.exception("The availability check of the AI service failed")
            available = False
        with self._lock:
            changed = available != self._available
            self._available = available
            self._checked_at = self._clock()
            self._running = False
        done.set()
        if changed:
            if available:
                logger.info("The AI service is available")
            else:
                logger.warning("The AI service is not available")
