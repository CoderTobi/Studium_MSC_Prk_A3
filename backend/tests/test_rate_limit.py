import pytest
from fakes import FakeClock

from shopping_list.rate_limit import Bucket, RateLimiter


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


def make_limiter(clock: FakeClock, general: int = 3, ai: int = 2) -> RateLimiter:
    limits = {Bucket.GENERAL: general, Bucket.AI: ai}
    return RateLimiter(limits, window_seconds=60, clock=clock)


def test_requests_up_to_the_limit_are_allowed(clock):
    limiter = make_limiter(clock, general=3)

    decisions = [limiter.hit("alice", [Bucket.GENERAL]) for _ in range(4)]

    assert [d.allowed for d in decisions] == [True, True, True, False]
    assert [d.remaining for d in decisions] == [2, 1, 0, 0]
    assert {d.limit for d in decisions} == {3}


def test_every_user_has_an_own_limit(clock):
    limiter = make_limiter(clock, general=1)
    limiter.hit("alice", [Bucket.GENERAL])

    assert not limiter.hit("alice", [Bucket.GENERAL]).allowed
    assert limiter.hit("bob", [Bucket.GENERAL]).allowed


def test_buckets_are_independent(clock):
    limiter = make_limiter(clock, general=2, ai=1)
    limiter.hit("alice", [Bucket.AI])

    assert not limiter.hit("alice", [Bucket.AI]).allowed
    assert limiter.hit("alice", [Bucket.GENERAL]).remaining == 1


def test_request_counts_against_all_its_buckets(clock):
    limiter = make_limiter(clock, general=3, ai=2)
    limiter.hit("alice", [Bucket.AI, Bucket.GENERAL])

    assert limiter.hit("alice", [Bucket.GENERAL]).remaining == 1
    assert limiter.hit("alice", [Bucket.AI]).remaining == 0


@pytest.mark.parametrize("buckets", [[Bucket.AI, Bucket.GENERAL], [Bucket.GENERAL, Bucket.AI]])
def test_rejected_request_is_not_counted_in_any_bucket(clock, buckets):
    limiter = make_limiter(clock, general=3, ai=1)
    assert limiter.hit("alice", buckets).allowed
    assert not limiter.hit("alice", buckets).allowed
    assert not limiter.hit("alice", buckets).allowed

    # Only the first request was counted, so one of three is left after this one.
    assert limiter.hit("alice", [Bucket.GENERAL]).remaining == 1


@pytest.mark.parametrize(("general", "ai"), [(10, 2), (2, 10)])
def test_most_restrictive_bucket_is_reported(clock, general, ai):
    limiter = make_limiter(clock, general=general, ai=ai)

    decision = limiter.hit("alice", [Bucket.GENERAL, Bucket.AI])

    assert decision.limit == 2
    assert decision.remaining == 1


def test_exhausted_general_bucket_blocks_ai_requests(clock):
    limiter = make_limiter(clock, general=1, ai=5)
    limiter.hit("alice", [Bucket.GENERAL])

    decision = limiter.hit("alice", [Bucket.AI, Bucket.GENERAL])

    assert not decision.allowed
    assert decision.limit == 1


def test_window_is_reset_after_it_expired(clock):
    limiter = make_limiter(clock, general=1)
    limiter.hit("alice", [Bucket.GENERAL])
    clock.advance(59)
    assert not limiter.hit("alice", [Bucket.GENERAL]).allowed
    clock.advance(1)

    decision = limiter.hit("alice", [Bucket.GENERAL])

    assert decision.allowed
    assert decision.remaining == 0


def test_window_is_fixed_and_not_extended_by_requests(clock):
    limiter = make_limiter(clock, general=2)
    limiter.hit("alice", [Bucket.GENERAL])
    clock.advance(50)
    limiter.hit("alice", [Bucket.GENERAL])
    clock.advance(10)

    assert limiter.hit("alice", [Bucket.GENERAL]).remaining == 1


def test_window_starts_with_the_first_request_of_the_user(clock):
    limiter = make_limiter(clock, general=1)
    limiter.hit("alice", [Bucket.GENERAL])
    clock.advance(40)
    limiter.hit("bob", [Bucket.GENERAL])
    clock.advance(20)

    assert limiter.hit("alice", [Bucket.GENERAL]).allowed
    assert not limiter.hit("bob", [Bucket.GENERAL]).allowed


def test_reset_seconds_count_down(clock):
    limiter = make_limiter(clock, general=1)

    assert limiter.hit("alice", [Bucket.GENERAL]).reset_seconds == 60
    clock.advance(45)
    assert limiter.hit("alice", [Bucket.GENERAL]).reset_seconds == 15


def test_reset_seconds_never_promise_too_much(clock):
    """Waiting for the given number of seconds must be enough."""
    limiter = make_limiter(clock, general=1)
    limiter.hit("alice", [Bucket.GENERAL])
    clock.advance(59.5)
    decision = limiter.hit("alice", [Bucket.GENERAL])
    assert not decision.allowed
    assert decision.reset_seconds >= 1

    clock.advance(decision.reset_seconds)
    assert limiter.hit("alice", [Bucket.GENERAL]).allowed


def test_window_length_is_configurable(clock):
    limiter = RateLimiter({Bucket.GENERAL: 1}, window_seconds=5, clock=clock)
    limiter.hit("alice", [Bucket.GENERAL])
    clock.advance(5)

    assert limiter.hit("alice", [Bucket.GENERAL]).allowed
