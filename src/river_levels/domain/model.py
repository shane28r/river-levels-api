"""Entities and value objects for the read side of the river levels API.

Every type validates itself when it is built, so an object that exists is valid.
Missing data is `None`, never a sentinel such as `-1` or `0.0`.
"""

import math
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from river_levels.domain.exceptions import InvalidDomainValueError, MeasureNotFoundError


def _require_text(field_name: str, value: str) -> None:
    """Reject empty or whitespace-only strings. The value is kept as given, not stripped."""
    if not value.strip():
        raise InvalidDomainValueError(f"{field_name} must not be blank: got {value!r}")


def _require_optional_text(field_name: str, value: str | None) -> None:
    """Allow `None` for missing, but reject a blank string used as a stand-in for it."""
    if value is not None:
        _require_text(field_name, value)


def _require_finite(field_name: str, value: float) -> None:
    """Reject NaN, +inf and -inf."""
    if not math.isfinite(value):
        raise InvalidDomainValueError(f"{field_name} must be a finite number: got {value!r}")


class LevelStatus(StrEnum):
    """Where a value sits against a station's typical range.

    Deliberately unordered: `UNKNOWN` has no place on the low to high scale. A plain
    `StrEnum` would compare its values as strings (so `HIGH < LOW`), so the ordering
    operators are switched off and comparing two statuses raises `TypeError`.
    Equality with the string values still works, for serialisation.
    """

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    UNKNOWN = "unknown"

    def __lt__(self, other: object) -> bool:
        return NotImplemented

    def __le__(self, other: object) -> bool:
        return NotImplemented

    def __gt__(self, other: object) -> bool:
        return NotImplemented

    def __ge__(self, other: object) -> bool:
        return NotImplemented


@dataclass(frozen=True, slots=True, kw_only=True)
class TypicalRange:
    """The band a station's level normally sits in. Both bounds are inclusive."""

    low: float
    high: float

    def __post_init__(self) -> None:
        _require_finite("TypicalRange.low", self.low)
        _require_finite("TypicalRange.high", self.high)
        if self.low >= self.high:
            raise InvalidDomainValueError(
                f"TypicalRange.low must be less than TypicalRange.high: "
                f"got low={self.low!r}, high={self.high!r}"
            )

    def classify(self, value: float) -> LevelStatus:
        """Return LOW below the band, HIGH above it, and NORMAL within it (inclusive)."""
        _require_finite("TypicalRange.classify value", value)
        if value < self.low:
            return LevelStatus.LOW
        if value > self.high:
            return LevelStatus.HIGH
        return LevelStatus.NORMAL


@dataclass(frozen=True, slots=True, kw_only=True)
class Location:
    """A point in WGS84 degrees. The bounds are inclusive.

    Keyword-only, because a swapped latitude and longitude are often both in range.
    """

    latitude: float
    longitude: float

    def __post_init__(self) -> None:
        _require_finite("Location.latitude", self.latitude)
        _require_finite("Location.longitude", self.longitude)
        if not -90.0 <= self.latitude <= 90.0:
            raise InvalidDomainValueError(
                f"Location.latitude must be between -90 and 90: got {self.latitude!r}"
            )
        if not -180.0 <= self.longitude <= 180.0:
            raise InvalidDomainValueError(
                f"Location.longitude must be between -180 and 180: got {self.longitude!r}"
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class Measure:
    """One time series at a station, such as a level in mAOD or a flow in m3/s.

    `id` is the EA measure notation, for example `E13880-level-stage-i-15_min-mAOD`.
    """

    id: str
    parameter: str
    qualifier: str | None = None
    datum_type: str | None = None
    period_seconds: int | None = None
    unit: str | None = None
    value_type: str | None = None

    def __post_init__(self) -> None:
        _require_text("Measure.id", self.id)
        _require_text("Measure.parameter", self.parameter)
        _require_optional_text("Measure.qualifier", self.qualifier)
        _require_optional_text("Measure.datum_type", self.datum_type)
        _require_optional_text("Measure.unit", self.unit)
        _require_optional_text("Measure.value_type", self.value_type)
        # bool is a subclass of int, so True would otherwise pass as a one-second period.
        if self.period_seconds is not None and (
            isinstance(self.period_seconds, bool) or self.period_seconds <= 0
        ):
            raise InvalidDomainValueError(
                f"Measure.period_seconds must be a positive integer: got {self.period_seconds!r}"
            )


@dataclass(frozen=True, slots=True, kw_only=True, eq=False)
class Station:
    """A monitoring station, identified by its EA reference."""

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
        _require_text("Station.reference", self.reference)
        _require_text("Station.label", self.label)
        _require_optional_text("Station.town", self.town)
        _require_optional_text("Station.river_name", self.river_name)
        _require_optional_text("Station.ea_area", self.ea_area)
        _require_optional_text("Station.ea_region", self.ea_region)
        # Copy into a tuple, so a list passed by the caller can't be changed afterwards.
        # object.__setattr__ is the standard way to set a field on a frozen dataclass.
        object.__setattr__(self, "measures", tuple(self.measures))
        seen: set[str] = set()
        for measure in self.measures:
            if measure.id in seen:
                raise InvalidDomainValueError(
                    f"Station {self.reference!r} has more than one measure with id {measure.id!r}"
                )
            seen.add(measure.id)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Station):
            return NotImplemented
        return self.reference == other.reference

    def __hash__(self) -> int:
        return hash(self.reference)

    def measure(self, measure_id: str) -> Measure:
        """Return the station's measure with this id, or raise `MeasureNotFoundError`.

        A linear scan: a station has a handful of measures, and keeping no index means
        the entity holds only its own fields.
        """
        for measure in self.measures:
            if measure.id == measure_id:
                return measure
        raise MeasureNotFoundError(self.reference, measure_id)

    def level_status(self, value: float | None) -> LevelStatus:
        """Classify a value against the typical range, or UNKNOWN if either is missing."""
        if self.typical_range is None or value is None:
            return LevelStatus.UNKNOWN
        return self.typical_range.classify(value)


@dataclass(frozen=True, slots=True, order=True)
class DailyReading:
    """The highest value of one measure on one UTC calendar day.

    Sorts by day, then measure id (then value, as a tie-breaker).
    """

    day: date
    measure_id: str
    max_value: float

    def __post_init__(self) -> None:
        if isinstance(self.day, datetime):
            raise InvalidDomainValueError(
                f"DailyReading.day must be a date, not a datetime: got {self.day!r}"
            )
        _require_text("DailyReading.measure_id", self.measure_id)
        _require_finite("DailyReading.max_value", self.max_value)
