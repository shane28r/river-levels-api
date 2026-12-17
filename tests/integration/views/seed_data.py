"""What the read model should return for ``db/seed.sql``, written out by hand."""

from datetime import date

from river_levels.domain.model import DailyReading, Location, Measure, TypicalRange
from river_levels.views import StationDetail

DEC_1, DEC_2, DEC_3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)

LEVEL_101 = "T1001-level-stage-i-15_min-mASD"
FLOW_102 = "T1001-flow--i-15_min-m3_s"
LEVEL_201 = "T1002-level-stage-i-15_min-mASD"


def _level(measure_id: str) -> Measure:
    return Measure(
        id=measure_id,
        parameter="level",
        qualifier="Stage",
        datum_type="mASD",
        period_seconds=900,
        unit="mASD",
        value_type="instantaneous",
    )


T1001 = StationDetail(
    reference="T1001",
    label="Millbrook Weir",
    town="Millbrook",
    river_name="River Test",
    ea_area="Thames",
    ea_region="South East",
    location=Location(latitude=51.50, longitude=-0.12),
    typical_range=TypicalRange(low=0.20, high=1.50),
    measures=(
        Measure(
            id=FLOW_102,
            parameter="flow",
            period_seconds=900,
            unit="m3/s",
            value_type="instantaneous",
        ),
        _level(LEVEL_101),
    ),
)
T1002 = StationDetail(
    reference="T1002",
    label="Ashford Bridge",
    town="Ashford",
    river_name="River Ash",
    ea_area="Thames",
    ea_region="South East",
    location=Location(latitude=51.43, longitude=-0.46),
    typical_range=None,
    measures=(_level(LEVEL_201),),
)
T1003 = StationDetail(
    reference="T1003",
    label="Hollow Lane",
    town="Hollowford",
    river_name="River Holl",
    ea_area="Wessex",
    ea_region="South West",
    location=None,
    typical_range=TypicalRange(low=0.10, high=0.90),
    measures=(_level("T1003-level-stage-i-15_min-mASD"),),
)
T1004 = StationDetail(
    reference="T1004",
    label="Kingsmead (first)",
    town="Kingsmead",
    river_name="River King",
    ea_area="Anglian",
    ea_region="East",
    location=Location(latitude=52.20, longitude=0.12),
    typical_range=TypicalRange(low=0.30, high=2.00),
    measures=(_level("T1004-level-stage-i-15_min-mASD"),),
)
T1006 = StationDetail(
    reference="T1006",
    label="Quiet Pool",
    town="Stillwater",
    river_name="River Still",
    ea_area="Midlands",
    ea_region="Central",
    location=Location(latitude=52.48, longitude=-1.90),
    typical_range=TypicalRange(low=0.05, high=0.75),
)

STATIONS = (T1001, T1002, T1003, T1004, T1006)

# Daily maxima as the database should compute them.
DAILY_MAXIMA = (
    DailyReading(DEC_1, FLOW_102, 12.50),
    DailyReading(DEC_1, LEVEL_101, 0.90),
    DailyReading(DEC_2, LEVEL_101, 0.40),
    DailyReading(DEC_1, LEVEL_201, 1.10),
)
