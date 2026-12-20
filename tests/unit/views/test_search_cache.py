"""The search index cache, with a fake clock and stub read models."""

import logging
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest

from river_levels.domain.model import DailyReading
from river_levels.views import (
    CachedSearchIndex,
    ReadModelUnavailableError,
    SearchableStation,
    SearchIndex,
    StationDetail,
    StationReadModel,
    StationSummary,
)

LOGGER = "river_levels.views.search_cache"
TTL = 300.0
RETRY = 30.0
WYE = SearchableStation(reference="W1", label="Wyebridge")
ROSS = SearchableStation(reference="R1", label="Ross-on-Wye")


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class StubReadModel(StationReadModel):
    """Answers `list_searchable_stations` from a script, and counts the calls.

    Each call takes the next outcome: a list of stations, or an exception to raise. The last
    one repeats. ``on_load`` runs inside each call, so a test can move the clock mid-load.
    """

    def __init__(self, *outcomes: Sequence[SearchableStation] | Exception) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0
        self.on_load: Callable[[], None] = lambda: None

    def list_searchable_stations(self) -> Sequence[SearchableStation]:
        self.calls += 1
        self.on_load()
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def list_stations(self) -> Sequence[StationSummary]:
        raise AssertionError("the search never lists stations")

    def get_station(self, reference: str) -> StationDetail:
        raise AssertionError("the search never gets a station")

    def daily_max_readings(
        self, reference: str, measure_id: str | None, start: date, end: date
    ) -> Sequence[DailyReading]:
        raise AssertionError("the search never reads daily maxima")


def found(index: SearchIndex) -> list[str]:
    """What the index finds for "wye", to tell one index's stations from another's."""
    return [hit.station.reference for hit in index.search(("wye",), 10).hits]


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


def make_cache(
    read_model: StationReadModel, clock: FakeClock, ttl: float = TTL
) -> CachedSearchIndex:
    return CachedSearchIndex(read_model, ttl_seconds=ttl, retry_seconds=RETRY, clock=clock)


def test_building_the_cache_loads_nothing(clock: FakeClock) -> None:
    read_model = StubReadModel([WYE])

    make_cache(read_model, clock)

    assert read_model.calls == 0


def test_the_first_call_loads(clock: FakeClock) -> None:
    read_model = StubReadModel([WYE])

    index = make_cache(read_model, clock).current()

    assert read_model.calls == 1
    assert found(index) == ["W1"]


def test_a_fresh_index_is_reused(clock: FakeClock) -> None:
    read_model = StubReadModel([WYE])
    cache = make_cache(read_model, clock)

    first = cache.current()
    clock.advance(TTL - 0.001)
    second = cache.current()

    assert second is first
    assert read_model.calls == 1


def test_a_stale_index_is_reloaded(clock: FakeClock) -> None:
    read_model = StubReadModel([WYE], [WYE, ROSS])
    cache = make_cache(read_model, clock)

    cache.current()
    clock.advance(TTL)
    index = cache.current()

    assert read_model.calls == 2
    assert found(index) == ["W1", "R1"]


def test_the_time_to_live_counts_from_the_end_of_the_load(clock: FakeClock) -> None:
    read_model = StubReadModel([WYE])
    read_model.on_load = lambda: clock.advance(100)  # a slow load
    cache = make_cache(read_model, clock)

    cache.current()  # starts at 1000, finishes at 1100
    clock.advance(TTL - 1)  # 1399: 299 s after the end, 399 s after the start
    cache.current()

    assert read_model.calls == 1


def test_a_time_to_live_of_zero_loads_every_time(clock: FakeClock) -> None:
    read_model = StubReadModel([WYE])
    cache = make_cache(read_model, clock, ttl=0)

    for _ in range(3):
        cache.current()

    assert read_model.calls == 3


def test_down_with_no_copy_raises(clock: FakeClock) -> None:
    read_model = StubReadModel(ReadModelUnavailableError())
    cache = make_cache(read_model, clock)

    with pytest.raises(ReadModelUnavailableError):
        cache.current()
    # No copy, so there's nothing to back off with: the next call tries again.
    with pytest.raises(ReadModelUnavailableError):
        cache.current()
    assert read_model.calls == 2


def test_down_with_a_copy_serves_it_and_backs_off(
    clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    read_model = StubReadModel([WYE], ReadModelUnavailableError())
    cache = make_cache(read_model, clock)
    first = cache.current()

    clock.advance(TTL)
    stale = cache.current()
    clock.advance(RETRY - 0.001)
    still_stale = cache.current()

    assert stale is first
    assert still_stale is first
    assert read_model.calls == 2  # no retry inside the back-off
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "serving the previous copy" in warnings[0].getMessage()


def test_after_the_back_off_it_tries_again_and_logs_repeats_at_debug(
    clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    read_model = StubReadModel([WYE], ReadModelUnavailableError())
    cache = make_cache(read_model, clock)
    cache.current()

    clock.advance(TTL)
    cache.current()
    clock.advance(RETRY)
    cache.current()

    assert read_model.calls == 3
    levels = [r.levelno for r in caplog.records]
    assert levels == [logging.WARNING, logging.DEBUG]


def test_the_back_off_is_never_longer_than_the_time_to_live(clock: FakeClock) -> None:
    read_model = StubReadModel([WYE], ReadModelUnavailableError())
    cache = make_cache(read_model, clock, ttl=5)
    cache.current()

    clock.advance(5)
    cache.current()  # fails, backs off for min(30, 5) = 5 s
    clock.advance(5)
    cache.current()

    assert read_model.calls == 3


def test_recovery_is_logged_once(clock: FakeClock, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)
    read_model = StubReadModel([WYE], ReadModelUnavailableError(), [WYE, ROSS])
    cache = make_cache(read_model, clock)
    cache.current()

    clock.advance(TTL)
    cache.current()  # fails
    clock.advance(RETRY)
    recovered = cache.current()
    clock.advance(TTL)
    cache.current()  # a normal reload

    assert found(recovered) == ["W1", "R1"]
    infos = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert infos == ["Search index reloaded; station search is current again"]


def test_log_messages_hold_no_connection_details(
    clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    read_model = StubReadModel([WYE], ReadModelUnavailableError())
    cache = make_cache(read_model, clock)
    cache.current()

    clock.advance(TTL)
    cache.current()

    for record in caplog.records:
        assert "postgresql" not in record.getMessage()
        assert record.exc_info is None


def test_another_error_propagates_and_keeps_the_old_copy(clock: FakeClock) -> None:
    read_model = StubReadModel([WYE], RuntimeError("schema changed"), [WYE, ROSS])
    cache = make_cache(read_model, clock)
    first = cache.current()

    clock.advance(TTL)
    with pytest.raises(RuntimeError, match="schema changed"):
        cache.current()
    # No back-off for a fault: the next call tries again, and succeeds.
    index = cache.current()

    assert index is not first
    assert found(index) == ["W1", "R1"]
    assert read_model.calls == 3


def test_another_error_with_no_copy_propagates(clock: FakeClock) -> None:
    cache = make_cache(StubReadModel(RuntimeError("boom")), clock)

    with pytest.raises(RuntimeError, match="boom"):
        cache.current()


@pytest.mark.parametrize(("ttl", "retry"), [(-1, 30), (300, -1)])
def test_negative_durations_are_rejected(ttl: float, retry: float) -> None:
    with pytest.raises(ValueError, match="must not be negative"):
        CachedSearchIndex(StubReadModel([WYE]), ttl_seconds=ttl, retry_seconds=retry)


def test_the_real_clock_is_the_default() -> None:
    read_model = StubReadModel([WYE])
    cache = CachedSearchIndex(read_model, ttl_seconds=TTL)

    first = cache.current()

    assert cache.current() is first
    assert read_model.calls == 1


# Concurrency

THREADS = 8


class BlockingReadModel(StubReadModel):
    """Blocks each load until the test sets ``release``, and says when a load has started."""

    def __init__(self, *outcomes: Sequence[SearchableStation] | Exception) -> None:
        super().__init__(*outcomes)
        self.started = threading.Event()
        self.release = threading.Event()
        self.block = True

        def wait() -> None:
            if self.block:
                self.started.set()
                assert self.release.wait(timeout=5), "the test never released the load"

        self.on_load = wait


def test_concurrent_first_calls_load_once(clock: FakeClock) -> None:
    read_model = BlockingReadModel([WYE])
    cache = make_cache(read_model, clock)

    with ThreadPoolExecutor(THREADS) as pool:
        futures = [pool.submit(cache.current) for _ in range(THREADS)]
        assert read_model.started.wait(timeout=5)
        read_model.release.set()
        indexes = [future.result(timeout=5) for future in futures]

    assert read_model.calls == 1
    assert all(index is indexes[0] for index in indexes)


def test_while_one_thread_reloads_the_others_get_the_stale_copy(clock: FakeClock) -> None:
    read_model = BlockingReadModel([WYE], [WYE, ROSS])
    read_model.block = False
    cache = make_cache(read_model, clock)
    stale = cache.current()
    clock.advance(TTL)
    read_model.block = True

    with ThreadPoolExecutor(THREADS) as pool:
        loader = pool.submit(cache.current)
        assert read_model.started.wait(timeout=5)
        # The loader holds the lock: everyone else returns the stale copy without waiting.
        others = [pool.submit(cache.current) for _ in range(THREADS - 1)]
        others_got = [future.result(timeout=5) for future in others]
        read_model.release.set()
        fresh = loader.result(timeout=5)

    assert all(index is stale for index in others_got)
    assert found(fresh) == ["W1", "R1"]
    assert read_model.calls == 2
    assert cache.current() is fresh
