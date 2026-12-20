"""The search index: word splitting, matching and ranking, with no framework or data store."""

from typing import Any

import pytest

from river_levels.domain.model import Location
from river_levels.views import (
    MeasureSummary,
    SearchableStation,
    SearchHit,
    SearchIndex,
    SearchResult,
    normalise_query,
    query_terms,
)
from river_levels.views.search import words


def station(reference: str, label: str, **fields: Any) -> SearchableStation:
    return SearchableStation(reference=reference, label=label, **fields)


ROSS = station("T1007", "Ross-on-Wye", town="Ross-on-Wye", river_name="River Wye")
ST_MARYS = station(
    "T1008",
    "St Mary's Bridge",
    measures=(MeasureSummary(id="T1008-rainfall", parameter="rainfall"),),
)
WYEBRIDGE = station("T1009", "Wyebridge", town="Hay", river_name="River Wye")
KINGSTON = station("T1010", "Kingston", town="Kingston upon Thames", river_name="River Thames")
SEARCH_STATIONS = (ROSS, ST_MARYS, WYEBRIDGE, KINGSTON)


def search(stations: tuple[SearchableStation, ...], query: str, limit: int = 25) -> SearchResult:
    return SearchIndex.build(stations).search(query_terms(normalise_query(query)), limit)


def references(stations: tuple[SearchableStation, ...], query: str, limit: int = 25) -> list[str]:
    return [hit.station.reference for hit in search(stations, query, limit).hits]


# Words, normalising and terms


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Ross-on-Wye", ("ross", "on", "wye")),
        ("St Mary's Bridge", ("st", "mary", "s", "bridge")),
        ("Kingsmead (first)", ("kingsmead", "first")),
        ("Weir/Lock No. 3", ("weir", "lock", "no", "3")),
        ("under_score", ("under", "score")),
        ("3400TH", ("3400th",)),
        ("Straße", ("strasse",)),
        ("  leading and trailing  ", ("leading", "and", "trailing")),
        ("", ()),
        ("-- '' //", ()),
    ],
)
def test_words(text: str, expected: tuple[str, ...]) -> None:
    assert words(text) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Wye   Ross ", "Wye Ross"),
        ("Wye\u00a0Ross", "Wye Ross"),  # a non-breaking space is whitespace too
        ("Wye\u2003\u2003Ross", "Wye Ross"),
        ("KINGSTON", "KINGSTON"),  # case is kept, for the echoed query
        ("", ""),
    ],
)
def test_normalise_query(raw: str, expected: str) -> None:
    assert normalise_query(raw) == expected


def test_query_terms_split_like_names_and_drop_repeats() -> None:
    assert query_terms("Ross-on-Wye ross WYE") == ("ross", "on", "wye")


def test_query_terms_of_punctuation_only_are_empty() -> None:
    assert query_terms("__") == ()
    assert query_terms("--") == ()


# Matching


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("kingston", ["T1010"]),  # label
        ("upon", ["T1010"]),  # a later word of the town
        ("thames", ["T1010"]),  # town and river
        ("hay", ["T1009"]),  # town only
        ("river", ["T1010", "T1007", "T1009"]),  # river only: ranked by label
        ("t1008", ["T1008"]),  # reference
        ("mary", ["T1008"]),  # word after an apostrophe
        ("s", ["T1008"]),  # one letter: "st" and "s", never "ross" or "thames"
    ],
)
def test_each_field_is_searched(query: str, expected: list[str]) -> None:
    assert references(SEARCH_STATIONS, query) == expected


@pytest.mark.parametrize("query", ["thames", "THAMES", "Thames", "tHaMeS"])
def test_matching_ignores_case(query: str) -> None:
    assert references(SEARCH_STATIONS, query) == ["T1010"]


def test_case_folding_matches_sharp_s() -> None:
    strasse = station("D1", "Straße")

    assert references((strasse,), "STRASSE") == ["D1"]
    assert references((strasse,), "straß") == ["D1"]


@pytest.mark.parametrize("query", ["ton", "ngston", "bridge s", "ye"])
def test_a_term_never_matches_the_middle_of_a_word(query: str) -> None:
    assert references((KINGSTON, WYEBRIDGE), query) == []


def test_every_term_must_match_somewhere() -> None:
    assert references(SEARCH_STATIONS, "wye ross") == ["T1007"]
    assert references(SEARCH_STATIONS, "wye hay") == ["T1009"]
    assert references(SEARCH_STATIONS, "wye kingston") == []


def test_terms_may_match_different_fields() -> None:
    result = search(SEARCH_STATIONS, "kingston t1010")

    assert result.hits == (SearchHit(KINGSTON, "label"),)


def test_the_reference_matches_from_its_start_only() -> None:
    # All tier 5, so by label: Kingston, Ross-on-Wye, St Mary's Bridge, Wyebridge.
    assert references(SEARCH_STATIONS, "t10") == ["T1010", "T1007", "T1008", "T1009"]
    assert references(SEARCH_STATIONS, "1007") == []
    assert references(SEARCH_STATIONS, "007") == []


def test_area_region_and_measures_are_not_searched() -> None:
    # SearchableStation has no area or region; measures are there, but never matched.
    gauge = station(
        "R1",
        "Hilltop",
        measures=(MeasureSummary(id="R1-rainfall-tipping", parameter="rainfall", qualifier="Tip"),),
    )

    assert references((gauge,), "rainfall") == []
    assert references((gauge,), "tip") == []
    assert references((gauge,), "r1-rainfall") == []


@pytest.mark.parametrize("query", ["a%", "%a", "_a", "a_", "a*", "a\\", "a.*", "[a]", "a?"])
def test_wildcard_characters_are_literal_separators(query: str) -> None:
    # Pattern characters are punctuation, so they only separate words: "a%" is the term "a",
    # never "a followed by anything".
    stations = (station("A1", "Abbey"), station("A2", "Alder Mill"), station("B1", "Bala"))

    assert query_terms(query) == ("a",)
    assert references(stations, query) == ["A1", "A2"]


@pytest.mark.parametrize("query", ["%", "%%", "*", "\\", "__", ".*"])
def test_a_query_of_only_wildcard_characters_has_no_terms(query: str) -> None:
    assert query_terms(query) == ()


def test_a_literal_percent_in_a_name_is_not_a_word() -> None:
    odd = station("P1", "100% Pool")

    assert references((odd,), "100") == ["P1"]
    assert references((odd,), "pool") == ["P1"]


def test_stations_with_nothing_optional_still_match() -> None:
    bare = station("B1", "Bare Gauge")

    result = search((bare,), "bare")

    assert result.hits == (SearchHit(bare, "label"),)
    assert result.hits[0].station.location is None
    assert result.hits[0].station.measures == ()


def test_no_matches() -> None:
    assert search(SEARCH_STATIONS, "zebra") == SearchResult(total=0, hits=())


def test_an_empty_index_finds_nothing() -> None:
    index = SearchIndex.build([])

    assert len(index) == 0
    assert index.search(("wye",), 10) == SearchResult(total=0, hits=())


# Ranking: each tier beats the next, shown with a pair of stations


@pytest.mark.parametrize(
    ("better", "worse", "query"),
    [
        # 1 reference equals q, beats 2 label starts with q
        (station("ABC", "Zed"), station("X1", "Abc Mill"), "abc"),
        # 2 label starts with q, beats 3 a later label word starts with q
        (station("X1", "Wyebridge"), station("X2", "Ross-on-Wye"), "wye"),
        # 3 label word, beats 4 town or river
        (station("X2", "Upper Wye"), station("X1", "Aston", river_name="River Wye"), "wye"),
        # 4 town, beats 5 reference starts with q
        (station("X1", "Mill", town="Abbotsford"), station("ABBEY", "Aaron"), "abb"),
        # 4 river, beats 5 reference starts with q
        (station("X1", "Mill", river_name="Abbey Brook"), station("ABBEY", "Aaron"), "abb"),
        # 4 town with two terms, beats 6 the terms spread over town and river
        (
            station("X2", "Zed", town="Hay on Wye"),
            station("X1", "Mill", town="Hay", river_name="River Wye"),
            "wye hay",
        ),
        # 3 label with two terms, beats 6 the terms spread over label and town
        (station("X2", "Wye at Hay"), station("X1", "Wye Mill", town="Hay"), "wye hay"),
    ],
)
def test_tiers(better: SearchableStation, worse: SearchableStation, query: str) -> None:
    # The worse station sorts first by label wherever it can, so only the tier can explain it.
    assert references((worse, better), query) == [better.reference, worse.reference]


def test_tiers_1_and_5_and_6_never_meet() -> None:
    # Tiers 1 and 5 need one term and tier 6 needs two, so one query can't show 5 above 6.
    # With two terms, a reference prefix is just one more field a term can match: tier 6,
    # matched on the first term's field.
    spread = station("WY1", "Mill", town="Hay")

    assert search((spread,), "wy hay").hits == (SearchHit(spread, "reference"),)


def test_two_terms_in_label_order_rank_above_two_terms_out_of_order() -> None:
    in_order = station("X2", "St Mary's Bridge")
    other = station("X1", "Bridge of St Mary")

    # "st marys" -> terms st, marys: no label word starts with "marys", so neither matches.
    assert references((in_order, other), "st marys") == []
    # "st mary" starts "st mary s bridge" (tier 2); the other has both words (tier 3).
    assert references((other, in_order), "st mary") == ["X2", "X1"]


@pytest.mark.parametrize(
    ("stations", "query", "matched_on"),
    [
        ((station("ABC", "Zed"),), "abc", "reference"),  # tier 1
        ((station("X1", "Wyebridge"),), "wye", "label"),  # tier 2
        ((station("X1", "Ross-on-Wye"),), "wye", "label"),  # tier 3
        ((station("X1", "Mill", town="Hay", river_name="River Hay"),), "hay", "town"),  # tier 4
        ((station("X1", "Mill", river_name="River Hay"),), "hay", "river_name"),  # tier 4
        ((station("ABC1", "Zed"),), "abc", "reference"),  # tier 5
        ((station("X1", "Zed", town="Hay", river_name="River Wye"),), "wye hay", "river_name"),
        ((station("X1", "Hay Mill", town="Wyton"),), "hay wyt", "label"),  # tier 6
        ((station("X1", "Mill", town="Hay"),), "x1 hay", "reference"),  # tier 6
        ((station("X1", "Mill", town="Hay"),), "hay x1", "town"),  # tier 6
    ],
)
def test_matched_on(stations: tuple[SearchableStation, ...], query: str, matched_on: str) -> None:
    (hit,) = search(stations, query).hits

    assert hit.matched_on == matched_on


def test_ties_are_ordered_by_label_ignoring_case_then_reference() -> None:
    stations = (
        station("B", "abbey"),
        station("C", "Abbey Mill"),
        station("A", "Abbey"),
        station("D", "ABBEY"),
    )

    # All tier 2. "abbey" == "Abbey" == "ABBEY" ignoring case, so reference decides:
    # A, B, D; then "abbey mill".
    assert references(stations, "abb") == ["A", "B", "D", "C"]


def test_tie_break_by_reference_is_code_point_order() -> None:
    stations = (station("b1", "Weir"), station("B2", "Weir"), station("a3", "Weir"))

    assert references(stations, "weir") == ["B2", "a3", "b1"]


def test_ranking_happens_before_the_limit() -> None:
    # Labels that sort first are worse matches; the best match sorts last.
    stations = (
        *(station(f"X{n}", f"Aaa {n}", river_name="River Wye") for n in range(5)),
        station("Z1", "Wye Bridge"),
    )

    result = search(stations, "wye", limit=1)

    assert result.total == 6
    assert [hit.station.reference for hit in result.hits] == ["Z1"]


def test_total_counts_every_match_beyond_the_limit() -> None:
    result = search(SEARCH_STATIONS, "t10", limit=2)

    assert result.total == 4
    assert [hit.station.reference for hit in result.hits] == ["T1010", "T1007"]


def test_a_limit_larger_than_the_matches() -> None:
    result = search(SEARCH_STATIONS, "wye", limit=25)

    assert result.total == 2
    assert [hit.station.reference for hit in result.hits] == ["T1009", "T1007"]


def test_hits_carry_the_whole_station() -> None:
    located = station(
        "L1",
        "Located",
        town="Town",
        river_name="River",
        location=Location(latitude=51.0, longitude=-1.0),
        measures=(MeasureSummary(id="L1-level", parameter="level", qualifier="Stage"),),
    )

    assert search((located,), "loc").hits == (SearchHit(located, "label"),)


def test_the_index_counts_its_stations() -> None:
    assert len(SearchIndex.build(SEARCH_STATIONS)) == 4


def test_search_needs_a_term() -> None:
    with pytest.raises(ValueError, match="at least one term"):
        SearchIndex.build(SEARCH_STATIONS).search((), 10)


@pytest.mark.parametrize("limit", [0, -1])
def test_search_needs_a_positive_limit(limit: int) -> None:
    with pytest.raises(ValueError, match="limit must be at least 1"):
        SearchIndex.build(SEARCH_STATIONS).search(("wye",), limit)
