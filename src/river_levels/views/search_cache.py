"""The search index cache: one `SearchIndex` per process, reloaded after a time to live.

A search never touches the data store while the index is fresh. When it goes stale, one
request reloads it through the read model while the others keep using the old copy; only the
very first search, with no copy at all, waits for the load. If a reload can't reach the data
store, the old copy is kept and served, and the next attempt waits for a back-off, so an
outage doesn't add a failed query per keystroke.

Framework-free: the time to live arrives as a number, not as the settings object.
"""

import logging
import threading
import time
from collections.abc import Callable

from river_levels.views.port import ReadModelUnavailableError, StationReadModel
from river_levels.views.search import SearchIndex

logger = logging.getLogger(__name__)

DEFAULT_RETRY_SECONDS = 30.0


class CachedSearchIndex:
    """Holds the current search index and decides when to build a new one.

    ``ttl_seconds`` counts from the end of the load that built the index; ``0`` reloads on every
    search. After a failed reload, the stale copy is served for ``retry_seconds`` (or the time
    to live, if shorter) before the next attempt. ``clock`` is monotonic seconds; tests pass a
    fake one.

    Routes are plain ``def`` functions, which FastAPI runs in a thread pool, so loading is
    guarded by a thread lock. Building the cache does no I/O: the first search loads.
    """

    def __init__(
        self,
        read_model: StationReadModel,
        *,
        ttl_seconds: float,
        retry_seconds: float = DEFAULT_RETRY_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if ttl_seconds < 0:
            raise ValueError(f"ttl_seconds must not be negative: got {ttl_seconds}")
        if retry_seconds < 0:
            raise ValueError(f"retry_seconds must not be negative: got {retry_seconds}")
        self._read_model = read_model
        self._ttl = ttl_seconds
        self._retry = retry_seconds
        self._clock = clock
        self._lock = threading.Lock()
        # The index and when its load finished, replaced together in one assignment, so a
        # reader without the lock never pairs an index with another index's load time.
        self._loaded: tuple[SearchIndex, float] | None = None
        self._retry_at = 0.0
        self._down = False

    def current(self) -> SearchIndex:
        """The index to search now: the held one if fresh, otherwise a newly loaded one.

        Raises `ReadModelUnavailableError` only when the data store can't be reached and no
        index has ever loaded. Any other error from the read model propagates, and the held
        index, if any, stays for the next call.
        """
        loaded = self._loaded
        if loaded is not None and self._is_fresh(loaded):
            return loaded[0]  # the common case: no lock, no data store
        if loaded is not None:
            if not self._lock.acquire(blocking=False):
                return loaded[0]  # another thread is reloading: use the stale copy meanwhile
        else:
            self._lock.acquire()  # nothing to serve yet: wait for whoever is loading
        try:
            return self._load_if_needed()
        finally:
            self._lock.release()

    def _is_fresh(self, loaded: tuple[SearchIndex, float]) -> bool:
        return self._clock() - loaded[1] < self._ttl

    def _load_if_needed(self) -> SearchIndex:
        """Runs with the lock held."""
        stale = self._loaded
        if stale is not None:
            if self._is_fresh(stale):
                return stale[0]  # loaded by the thread this one waited for
            if self._clock() < self._retry_at:
                return stale[0]  # backing off after a failed reload
        try:
            stations = self._read_model.list_searchable_stations()
        except ReadModelUnavailableError:
            if stale is None:
                raise
            self._log_outage()
            self._retry_at = self._clock() + min(self._retry, self._ttl)
            return stale[0]
        index = SearchIndex.build(stations)
        self._loaded = (index, self._clock())
        if self._down:
            self._down = False
            logger.info("Search index reloaded; station search is current again")
        return index

    def _log_outage(self) -> None:
        """A warning for the first failed reload of an outage; repeats are debug."""
        level = logging.DEBUG if self._down else logging.WARNING
        self._down = True
        logger.log(
            level,
            "Could not reload the search index (station data store unavailable); "
            "serving the previous copy",
        )
