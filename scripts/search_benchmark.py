"""Time the station search: how long the index takes to build, and p50/p95 of a search.

Not part of ``make check`` or CI: timings on shared runners are too noisy to assert on. Run it
by hand and record the ``--live`` figure in the README.

    uv run python scripts/search_benchmark.py              # generated stations
    uv run python scripts/search_benchmark.py --live       # the stations in the database

With ``--live``, the stations are loaded through ``SqlStationReadModel`` from
``RIVER_LEVELS_DATABASE_URL`` (environment or ``.env``), read-only. The queries are drawn from
the loaded stations' own names, as a user would type them: word prefixes of two or more
letters, two-word queries, reference prefixes, and some that match nothing.
"""

import argparse
import random
import statistics
import sys
import time
from collections.abc import Sequence

from river_levels.views import SearchableStation, SearchIndex, normalise_query, query_terms
from river_levels.views.search import words

_PLACES = (
    "Abbey", "Ash", "Barton", "Beck", "Bourne", "Bridge", "Brook", "Burgh", "Castle", "Church",
    "Combe", "Cross", "Dale", "Ditton", "Ford", "Green", "Hall", "Ham", "Haven", "Hay", "Heath",
    "Hill", "Holme", "Hythe", "King", "Kings", "Lea", "Leigh", "Lock", "Marsh", "Mead", "Mill",
    "Minster", "Moor", "Newton", "Norton", "Pool", "Port", "Ross", "St Mary's", "Stoke",
    "Stow", "Sutton", "Thorpe", "Upton", "Wade", "Water", "Well", "Wick", "Worth",
)  # fmt: skip
_SUFFIXES = ("", "", "", " Weir", " Lock", " Bridge", " Mill", " Gauge", " (Upper)", " Sluice")
_RIVERS = (
    "Thames", "Severn", "Wye", "Trent", "Avon", "Ouse", "Test", "Itchen", "Tamar", "Exe",
    "Kennet", "Lea", "Mole", "Wey", "Medway", "Stour", "Derwent", "Eden", "Tyne", "Tees",
)  # fmt: skip


def generate_stations(count: int, rng: random.Random) -> list[SearchableStation]:
    """``count`` stations with names shaped like the EA's: compound places, rivers, towns."""
    stations = []
    for number in range(count):
        first, second = rng.sample(_PLACES, 2)
        label = f"{first}{second.lower()}" if rng.random() < 0.4 else f"{first}-on-{second}"
        label += rng.choice(_SUFFIXES)
        has_river = rng.random() < 0.7  # rain gauges often have no river or town
        stations.append(
            SearchableStation(
                reference=f"{rng.randint(1000, 99999)}{rng.choice(['', 'TH', 'SE', 'W'])}{number}",
                label=label,
                town=f"{rng.choice(_PLACES)} {rng.choice(_PLACES)}" if has_river else None,
                river_name=f"River {rng.choice(_RIVERS)}" if has_river else None,
            )
        )
    return stations


def load_live_stations() -> list[SearchableStation]:
    """Every station in the configured database, through the read-only read model."""
    from river_levels.adapters.database import create_engine_from_settings, make_session_factory
    from river_levels.config import get_settings
    from river_levels.views import SqlStationReadModel

    engine = create_engine_from_settings(get_settings())
    try:
        return list(SqlStationReadModel(make_session_factory(engine)).list_searchable_stations())
    finally:
        engine.dispose()


def typical_queries(
    stations: Sequence[SearchableStation], count: int, rng: random.Random
) -> list[str]:
    """Queries as someone typing into a search box would send them."""
    queries = []
    for _ in range(count):
        station = rng.choice(stations)
        names = [name for name in (station.label, station.town, station.river_name) if name]
        name_words = [word for word in words(rng.choice(names)) if len(word) >= 2]
        kind = rng.random()
        if kind < 0.1:
            queries.append(station.reference[: rng.randint(2, len(station.reference))])
        elif kind < 0.15:
            queries.append(rng.choice(["zz", "qxj", "nothing here"]))
        elif kind < 0.4 and len(name_words) >= 2:
            first, second = rng.sample(name_words, 2)
            queries.append(f"{first} {second[: rng.randint(1, len(second))]}")
        elif name_words:
            word = rng.choice(name_words)
            queries.append(word[: rng.randint(2, len(word))])
        else:
            queries.append(station.reference[:2])
    return queries


def percentile(values_ms: Sequence[float], percent: int) -> float:
    return statistics.quantiles(values_ms, n=100, method="inclusive")[percent - 1]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--live", action="store_true", help="load the stations from the database")
    parser.add_argument("--stations", type=int, default=4000, help="stations to generate")
    parser.add_argument("--queries", type=int, default=500, help="queries to time")
    parser.add_argument("--limit", type=int, default=10, help="results per search")
    parser.add_argument("--seed", type=int, default=1, help="random seed, for repeatable runs")
    args = parser.parse_args(argv)
    rng = random.Random(args.seed)  # noqa: S311 - test data, not security

    started = time.perf_counter()
    stations = load_live_stations() if args.live else generate_stations(args.stations, rng)
    load_ms = (time.perf_counter() - started) * 1000
    if not stations:
        print("No stations to search.", file=sys.stderr)
        return 1

    started = time.perf_counter()
    index = SearchIndex.build(stations)
    build_ms = (time.perf_counter() - started) * 1000

    queries = [
        query_terms(normalise_query(q)) for q in typical_queries(stations, args.queries, rng)
    ]
    queries = [terms for terms in queries if terms]
    for terms in queries[:50]:  # warm up
        index.search(terms, args.limit)
    timings_ms = []
    for terms in queries:
        started = time.perf_counter()
        index.search(terms, args.limit)
        timings_ms.append((time.perf_counter() - started) * 1000)

    source = "database" if args.live else "generated"
    print(f"Stations:      {len(index)} ({source}, loaded in {load_ms:.0f} ms)")
    print(f"Index build:   {build_ms:.1f} ms")
    print(f"Searches:      {len(timings_ms)}, limit {args.limit}")
    print(f"Search p50:    {percentile(timings_ms, 50):.2f} ms")
    print(f"Search p95:    {percentile(timings_ms, 95):.2f} ms")
    print(f"Search max:    {max(timings_ms):.2f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
