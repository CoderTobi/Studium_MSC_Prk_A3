import threading
import time

import pytest
from fakes import FakeClock

from shopping_list.ai_metrics import AIMetrics, AvailabilityMonitor


def test_snapshot_without_calls():
    snapshot = AIMetrics().snapshot()

    assert snapshot.last_latency_ms is None
    assert snapshot.average_latency_ms is None
    assert snapshot.error_rate is None
    assert snapshot.prompt_tokens == 0
    assert snapshot.output_tokens == 0


def test_latency_of_calls():
    metrics = AIMetrics()
    metrics.record_call(100.0, failed=False)
    metrics.record_call(400.0, failed=False)

    snapshot = metrics.snapshot()

    assert snapshot.last_latency_ms == 400.0
    assert snapshot.average_latency_ms == pytest.approx(250.0)


def test_call_without_latency_only_counts_for_the_error_rate():
    metrics = AIMetrics()
    metrics.record_call(100.0, failed=False)
    metrics.record_call(None, failed=True)

    snapshot = metrics.snapshot()

    assert snapshot.last_latency_ms == 100.0
    assert snapshot.average_latency_ms == pytest.approx(100.0)
    assert snapshot.error_rate == pytest.approx(0.5)


def test_only_calls_without_latency():
    metrics = AIMetrics()
    metrics.record_call(None, failed=True)

    snapshot = metrics.snapshot()

    assert snapshot.last_latency_ms is None
    assert snapshot.average_latency_ms is None
    assert snapshot.error_rate == 1.0


def test_failed_call_with_latency_counts_for_the_latency():
    metrics = AIMetrics()
    metrics.record_call(100.0, failed=False)
    metrics.record_call(300.0, failed=True)

    assert metrics.snapshot().last_latency_ms == 300.0
    assert metrics.snapshot().average_latency_ms == pytest.approx(200.0)


@pytest.mark.parametrize(("failures", "expected"), [(0, 0.0), (1, 0.25), (3, 0.75), (4, 1.0)])
def test_error_rate(failures, expected):
    metrics = AIMetrics()
    for i in range(4):
        metrics.record_call(10.0, failed=i < failures)

    assert metrics.snapshot().error_rate == pytest.approx(expected)


def test_tokens_are_summed_up_separately():
    metrics = AIMetrics()
    metrics.record_tokens(10, 3)
    metrics.record_tokens(5, 4)

    assert metrics.snapshot().prompt_tokens == 15
    assert metrics.snapshot().output_tokens == 7


def test_snapshot_does_not_change_afterwards():
    metrics = AIMetrics()
    metrics.record_tokens(1, 2)
    before = metrics.snapshot()
    metrics.record_tokens(1, 2)
    metrics.record_call(5.0, failed=True)

    assert (before.prompt_tokens, before.output_tokens) == (1, 2)
    assert before.last_latency_ms is None


def test_metrics_are_thread_safe():
    metrics = AIMetrics()

    def work():
        for _ in range(200):
            metrics.record_tokens(1, 2)
            metrics.record_call(10.0, failed=False)

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    snapshot = metrics.snapshot()
    assert (snapshot.prompt_tokens, snapshot.output_tokens) == (1600, 3200)
    assert snapshot.average_latency_ms == pytest.approx(10.0)


class Check:
    """An availability check that counts its calls and can be blocked."""

    def __init__(self, result: bool = True) -> None:
        self.result = result
        self.calls = 0
        self.unblocked = threading.Event()
        self.unblocked.set()

    def __call__(self) -> bool:
        self.calls += 1
        result = self.result
        self.unblocked.wait(5)
        return result


def wait_for(monitor: AvailabilityMonitor, expected: bool) -> None:
    deadline = time.monotonic() + 5
    while monitor.get() is not expected:
        assert time.monotonic() < deadline, f"the monitor never returned {expected}"
        time.sleep(0.005)


@pytest.mark.parametrize("available", [True, False])
def test_monitor_returns_the_result_of_the_check(available):
    monitor = AvailabilityMonitor(Check(available), max_wait_seconds=5)

    assert monitor.get() is available


def test_monitor_reuses_the_result_within_the_ttl():
    clock, check = FakeClock(), Check(True)
    monitor = AvailabilityMonitor(check, ttl_seconds=30, max_wait_seconds=5, clock=clock)
    monitor.get()
    check.result = False
    clock.advance(29)

    assert monitor.get() is True
    assert check.calls == 1


def test_monitor_checks_again_after_the_ttl():
    clock, check = FakeClock(), Check(True)
    monitor = AvailabilityMonitor(check, ttl_seconds=30, max_wait_seconds=5, clock=clock)
    monitor.get()
    check.result = False
    clock.advance(31)

    assert monitor.get() is False
    assert check.calls == 2


def test_monitor_does_not_wait_for_a_slow_check():
    check = Check(True)
    check.unblocked.clear()
    monitor = AvailabilityMonitor(check, max_wait_seconds=0.02, clock=FakeClock())

    started = time.monotonic()
    assert monitor.get() is None
    assert time.monotonic() - started < 2

    check.unblocked.set()
    wait_for(monitor, True)


def test_monitor_returns_the_previous_result_while_a_check_is_slow():
    clock, check = FakeClock(), Check(True)
    monitor = AvailabilityMonitor(check, ttl_seconds=30, max_wait_seconds=0.5, clock=clock)
    assert monitor.get() is True
    check.result = False
    check.unblocked.clear()
    clock.advance(31)

    assert monitor.get() is True

    check.unblocked.set()
    wait_for(monitor, False)


def test_monitor_runs_only_one_check_at_a_time():
    check = Check(True)
    check.unblocked.clear()
    monitor = AvailabilityMonitor(check, max_wait_seconds=0.01, clock=FakeClock())
    for _ in range(3):
        monitor.get()

    assert check.calls == 1

    check.unblocked.set()


def test_monitor_survives_a_crashing_check():
    def check() -> bool:
        raise RuntimeError("check crashed")

    monitor = AvailabilityMonitor(check, max_wait_seconds=5)

    assert not monitor.get()
