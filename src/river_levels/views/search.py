"""Station search: word-prefix matching and ranking over an immutable, in-memory index.

Framework-free and without I/O or a clock. The index is built once from the read model's
searchable stations (see `search_cache` for when), with every name split into case-folded
words up front, so a search only compares prefixes. The SQL and fake read models only supply
stations, so there is exactly one copy of the matching and ranking rules: this module.

Matching: a term matches a field when one of the field's words starts with it, or, for the
reference, when the whole reference starts with it. A station matches when every term
matches at least one of label, town, river name or reference. Every character is compared
literally; there are no wildcards.

Ranking, best first (the first rule that holds):

1. one term, and the reference equals it;
2. the label, as words joined by single spaces, starts with the query;
3. every term starts a word of the label;
4. every term starts a word of the town, or every term starts a word of the river name;
5. one term, and the reference starts with it;
6. any other match (terms spread over several fields).

Ties are broken by label ignoring case, then by reference.
"""

import heapq
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from river_levels.views.dtos import SearchableStation

MatchedOn = Literal["reference", "label", "town", "river_name"]
"""The field a station's best match was in."""

# Anything that isn't a letter or digit separates words: spaces, hyphens, apostrophes,
# brackets, slashes, full stops and underscores.
_WORD_SEPARATORS = re.compile(r"[\W_]+")

_REFERENCE_EQUALS = 1
_LABEL_STARTS = 2
_LABEL_WORDS = 3
_TOWN_OR_RIVER_WORDS = 4
_REFERENCE_STARTS = 5
_SPREAD = 6


def words(text: str) -> tuple[str, ...]:
    """The case-folded words of ``text``, in order.

    ``casefold()`` rather than ``lower()``, so that ``STRASSE`` and ``Straße`` give the same word.
    """
    return tuple(word for word in _WORD_SEPARATORS.split(text.casefold()) if word)


def normalise_query(raw: str) -> str:
    """``raw`` trimmed, with every run of whitespace turned into one space. Case is kept."""
    return " ".join(raw.split())


def query_terms(query: str) -> tuple[str, ...]:
    """The search terms in ``query``: its words, split as names are, without repeats."""
    return tuple(dict.fromkeys(words(query)))


@dataclass(frozen=True, slots=True)
class SearchHit:
    """One matching station and the field its best match was in."""

    station: SearchableStation
    matched_on: MatchedOn


@dataclass(frozen=True, slots=True)
class SearchResult:
    """The best hits, ranked, and how many stations matched in all (before the limit)."""

    total: int
    hits: tuple[SearchHit, ...]


@dataclass(frozen=True, slots=True)
class _Entry:
    """A station with its names already split into words, ready to compare prefixes.

    Each name is kept as its words joined by single spaces, with a space in front: a term
    starts a word exactly when the text contains a space followed by the term, because words
    never contain spaces. That turns every word-prefix test into one ``in`` on a short string.
    """

    station: SearchableStation
    reference_key: str
    label_text: str
    town_text: str
    river_text: str
    all_text: str

    @classmethod
    def of(cls, station: SearchableStation) -> "_Entry":
        label_text = _spaced(station.label)
        town_text = _spaced(station.town)
        river_text = _spaced(station.river_name)
        return cls(
            station=station,
            reference_key=station.reference.casefold(),
            label_text=label_text,
            town_text=town_text,
            river_text=river_text,
            all_text=label_text + town_text + river_text,
        )

    def rank(
        self, terms: Sequence[str], spaced_terms: Sequence[str], query_text: str
    ) -> tuple[int, MatchedOn] | None:
        """The tier and ``matched_on``, or ``None`` if the station doesn't match.

        ``spaced_terms`` are the terms with a space in front, and ``query_text`` the terms
        joined by single spaces with a space in front, both worked out once per search.
        """
        reference = self.reference_key
        # Most stations don't match: rule them out with the cheapest test first.
        for term, spaced in zip(terms, spaced_terms, strict=True):
            if spaced not in self.all_text and not reference.startswith(term):
                return None
        single = len(terms) == 1
        if single and reference == terms[0]:
            return _REFERENCE_EQUALS, "reference"
        if self.label_text.startswith(query_text):
            return _LABEL_STARTS, "label"
        if all(spaced in self.label_text for spaced in spaced_terms):
            return _LABEL_WORDS, "label"
        if all(spaced in self.town_text for spaced in spaced_terms):
            return _TOWN_OR_RIVER_WORDS, "town"
        if all(spaced in self.river_text for spaced in spaced_terms):
            return _TOWN_OR_RIVER_WORDS, "river_name"
        if single and reference.startswith(terms[0]):
            return _REFERENCE_STARTS, "reference"
        first = spaced_terms[0]
        return _SPREAD, _first_field(
            first in self.label_text, first in self.town_text, first in self.river_text
        )


def _spaced(name: str | None) -> str:
    """`` ross on wye`` for ``Ross-on-Wye``: the words, each after one space. Empty for None."""
    if name is None:
        return ""
    return "".join(f" {word}" for word in words(name))


def _first_field(in_label: bool, in_town: bool, in_river: bool) -> MatchedOn:
    """The first of label, town, river name and reference that the first term matched."""
    if in_label:
        return "label"
    if in_town:
        return "town"
    if in_river:
        return "river_name"
    return "reference"


def _tie_break_key(entry: _Entry) -> tuple[str, str]:
    """Label ignoring case, then reference, both in code point order."""
    return entry.station.label.casefold(), entry.station.reference


class SearchIndex:
    """Every searchable station, prepared for word-prefix search. Immutable once built."""

    __slots__ = ("_entries",)

    def __init__(self, stations: Iterable[SearchableStation]) -> None:
        entries = (_Entry.of(station) for station in stations)
        # Kept in tie-break order, so a match's position in the tuple breaks ties.
        self._entries: tuple[_Entry, ...] = tuple(sorted(entries, key=_tie_break_key))

    @classmethod
    def build(cls, stations: Iterable[SearchableStation]) -> "SearchIndex":
        """An index over ``stations``, with every name split into words once, here."""
        return cls(stations)

    def __len__(self) -> int:
        return len(self._entries)

    def search(self, terms: Sequence[str], limit: int) -> SearchResult:
        """The best ``limit`` matches for ``terms``, ranked, and the number of matches in all.

        ``terms`` are case-folded words, as `query_terms` gives them. Raises ``ValueError`` for
        no terms or a ``limit`` below 1.
        """
        if not terms:
            raise ValueError("search needs at least one term")
        if limit < 1:
            raise ValueError(f"limit must be at least 1: got {limit}")
        spaced_terms = tuple(f" {term}" for term in terms)
        query_text = "".join(spaced_terms)
        matches: list[tuple[int, int, SearchHit]] = []
        for position, entry in enumerate(self._entries):
            ranked = entry.rank(terms, spaced_terms, query_text)
            if ranked is not None:
                tier, matched_on = ranked
                matches.append((tier, position, SearchHit(entry.station, matched_on)))
        # Ranking happens before the limit: the best of all matches, not the first found.
        # (tier, position) is unique per match, so the hit itself is never compared.
        best = heapq.nsmallest(limit, matches, key=lambda match: (match[0], match[1]))
        return SearchResult(total=len(matches), hits=tuple(hit for _, _, hit in best))
