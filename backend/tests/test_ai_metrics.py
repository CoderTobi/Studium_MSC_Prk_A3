import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from shopping_list.ai_metrics import CALL_WINDOW, AIMetrics, AvailabilityMonitor
from tests.conftest import logged


class TestAIMetrics:
    def test_empty(self):
        snapshot = AIMetrics().snapshot()
        assert snapshot.last_latency_ms is None
        assert snapshot.average_latency_ms is None
        assert snapshot.error_rate is None
        assert (snapshot.prompt_tokens, snapshot.output_tokens) == (0, 0)

    def test_latency_tokens_and_error_rate(self):
        metrics = AIMetrics()
        metrics.record_call(100, failed=False)
        metrics.record_call(300, failed=False)
        metrics.record_call(200, failed=True)
        metrics.record_call(None, failed=True)
        metrics.record_tokens(10, 5)
        metrics.record_tokens(20, 7)
        snapshot = metrics.snapshot()
        assert snapshot.last_latency_ms == 200
        assert snapshot.average_latency_ms == 200
        assert snapshot.error_rate == 0.5
        assert (snapshot.prompt_tokens, snapshot.output_tokens) == (30, 12)

    def test_average_and_error_rate_cover_only_recent_calls(self):
        metrics = AIMetrics()
        metrics.record_call(1_000_000, failed=True)
        for _ in range(CALL_WINDOW):
            metrics.record_call(50, failed=False)
        snapshot = metrics.snapshot()
        assert snapshot.average_latency_ms == 50
        assert snapshot.error_rate == 0

    def test_concurrent_calls(self):
        metrics = AIMetrics()

        def work(_):
            for _ in range(200):
                metrics.record_call(1, failed=True)
                metrics.record_tokens(2, 3)

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(work, range(8)))
        snapshot = metrics.snapshot()
        assert (snapshot.prompt_tokens, snapshot.output_tokens) == (3200, 4800)
        assert snapshot.error_rate == 1


class TestAvailabilityMonitor:
    @pytest.mark.parametrize("available", [True, False])
    def test_returns_result(self, available):
        assert AvailabilityMonitor(lambda: available, max_wait_seconds=5).get() is available

    def test_result_is_cached_until_ttl(self):
        now = 0.0
        results = [True, False]
        monitor = AvailabilityMonitor(
            lambda: results.pop(0), ttl_seconds=10, max_wait_seconds=5, clock=lambda: now
        )
        assert monitor.get() is True
        now = 9.9
        assert monitor.get() is True
        assert results == [False]
        now = 10
        assert monitor.get() is False

    def test_exception_means_unavailable(self, app_logs):
        def check():
            raise RuntimeError("boom")

        assert AvailabilityMonitor(check, max_wait_seconds=5).get() is False
        assert ("ERROR", "The availability check of the AI service failed") in logged(
            app_logs, "ai_metrics"
        )

    def test_only_changes_are_logged(self, app_logs):
        results = [True, True, False, False, True]
        threads = []

        def check():
            threads.append(threading.current_thread())
            return results.pop(0)

        monitor = AvailabilityMonitor(check, ttl_seconds=0, max_wait_seconds=5)
        while results:
            monitor.get()
            threads[-1].join(5)  # the change is logged after get() was released
        # The check of an earlier test may still be logging, so look only at our threads.
        ours = {thread.name for thread in threads}
        records = [record for record in app_logs.records if record.threadName in ours]
        assert [(record.levelname, record.getMessage()) for record in records] == [
            ("INFO", "The AI service is available"),
            ("WARNING", "The AI service is not available"),
            ("INFO", "The AI service is available"),
        ]

    def test_check_does_not_keep_the_process_alive(self):
        monitor = AvailabilityMonitor(lambda: threading.current_thread().daemon, max_wait_seconds=5)
        assert monitor.get() is True

    def test_slow_check_blocks_nobody_and_runs_once(self):
        release = threading.Event()
        calls = []

        def check():
            calls.append(1)
            return release.wait(10)

        monitor = AvailabilityMonitor(check, max_wait_seconds=0.05)
        started = time.perf_counter()
        assert [monitor.get() for _ in range(5)] == [None] * 5
        assert time.perf_counter() - started < 2
        assert len(calls) == 1

        release.set()
        deadline = time.monotonic() + 5
        while monitor.get() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert monitor.get() is True
        assert len(calls) == 1
