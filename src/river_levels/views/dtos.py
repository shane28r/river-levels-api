"""Read model DTOs: the shapes the station queries return.

They are values, not entities: frozen, compared field by field, and free of any framework.
They are built from the domain value objects, so every value still passes the domain's rules.
"""

from dataclasses import dataclass

from river_levels.domain.exceptions import InvalidDomainValueError
from river_levels.domain.model import (
    Location,
    Measure,
    TypicalRange,
    require_optional_text,
    require_text,
)


def _unique_measure_ids(owner: str, reference: str, ids: list[str]) -> None:
    """Reject two measures with the same id: a measure id names one series."""
    seen: set[str] = set()
    for measure_id in ids:
        if measure_id in seen:
            raise InvalidDomainValueError(
                f"{owner} {reference!r} has more than one measure with id {measure_id!r}"
            )
        seen.add(measure_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class MeasureSummary:
    """What the station list shows about one measure."""

    id: str
    parameter: str
    qualifier: str | None = None

    def __post_init__(self) -> None:
        require_text("MeasureSummary.id", self.id)
        require_text("MeasureSummary.parameter", self.parameter)
        require_optional_text("MeasureSummary.qualifier", self.qualifier)

    @classmethod
    def from_measure(cls, measure: Measure) -> "MeasureSummary":
        return cls(id=measure.id, parameter=measure.parameter, qualifier=measure.qualifier)


@dataclass(frozen=True, slots=True, kw_only=True)
class StationSummary:
    """One entry in the station list: just enough to draw a map marker or a picker entry."""

    reference: str
    label: str
    location: Location | None = None
    measures: tuple[MeasureSummary, ...] = ()

    def __post_init__(self) -> None:
        require_text("StationSummary.reference", self.reference)
        require_text("StationSummary.label", self.label)
        # Copy into a tuple, so a list passed by the caller can't be changed afterwards.
        object.__setattr__(self, "measures", tuple(self.measures))
        _unique_measure_ids(
            "StationSummary", self.reference, [measure.id for measure in self.measures]
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class SearchableStation:
    """What the station search looks at and returns for one station.

    The names it matches on (label, town, river and reference), plus what a result row shows:
    the location and a short list of the measures.
    """

    reference: str
    label: str
    town: str | None = None
    river_name: str | None = None
    location: Location | None = None
    measures: tuple[MeasureSummary, ...] = ()

    def __post_init__(self) -> None:
        require_text("SearchableStation.reference", self.reference)
        require_text("SearchableStation.label", self.label)
        require_optional_text("SearchableStation.town", self.town)
        require_optional_text("SearchableStation.river_name", self.river_name)
        object.__setattr__(self, "measures", tuple(self.measures))
        _unique_measure_ids(
            "SearchableStation", self.reference, [measure.id for measure in self.measures]
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class StationDetail:
    """Everything the database holds about one station, with all of its measures."""

    reference: str
    label: str
    town: str | None = None
    river_name: str | None = None
    ea_area: str | None = None
    ea_region: str | None = None
    location: Location | None = None
    typical_range: TypicalRange | None = None
    measures: tuple[Measure, ...] = ()

    def __post_init__(self) -> None:
        require_text("StationDetail.reference", self.reference)
        require_text("StationDetail.label", self.label)
        require_optional_text("StationDetail.town", self.town)
        require_optional_text("StationDetail.river_name", self.river_name)
        require_optional_text("StationDetail.ea_area", self.ea_area)
        require_optional_text("StationDetail.ea_region", self.ea_region)
        object.__setattr__(self, "measures", tuple(self.measures))
        _unique_measure_ids(
            "StationDetail", self.reference, [measure.id for measure in self.measures]
        )

    def summary(self) -> StationSummary:
        """The list entry for this station, with the measures in the same order."""
        return StationSummary(
            reference=self.reference,
            label=self.label,
            location=self.location,
            measures=tuple(MeasureSummary.from_measure(measure) for measure in self.measures),
        )

    def searchable(self) -> SearchableStation:
        """What the search needs from this station, with the measures in the same order."""
        return SearchableStation(
            reference=self.reference,
            label=self.label,
            town=self.town,
            river_name=self.river_name,
            location=self.location,
            measures=tuple(MeasureSummary.from_measure(measure) for measure in self.measures),
        )
