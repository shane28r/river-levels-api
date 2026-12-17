# Design: Domain Model

**Feature:** `domain-model`
**Stage:** 2 of 3 (Design). Approved 2026-12-17; updated after the code review.
**Requirements:** [`requirements.md`](requirements.md), approved 2026-12-17

## 1. Overview

The domain is two small modules of plain, standard-library Python:

- `domain/model.py` holds the value objects (`TypicalRange`, `Location`, `Measure`, `DailyReading`), the `LevelStatus` enum and the `Station` entity.
- `domain/exceptions.py` holds the exception hierarchy.

Every type validates itself when it is built, so an object that exists is valid. Missing data is `None`, never a sentinel. Nothing in the domain knows about HTTP, SQL or Pydantic. The read model (feature 3) maps database rows into these types, and the API (features 4 and 5) maps them out into response schemas.

### Design principles

1. **Make invalid states unrepresentable.** Validation runs in `__post_init__`, so a `TypicalRange` with `low >= high` or a `Location` at latitude 91 can't exist.
2. **Immutable by default.** All types are frozen dataclasses with `slots=True`. The read side never changes a station, and immutable objects are safe to cache and share between threads (FastAPI runs sync endpoints in a thread pool).
3. **Behaviour lives with the data.** Classification is a method on `TypicalRange`. Measure lookup and level status are methods on `Station`. There are no "utils" modules.
4. **Standard library only.** `dataclasses`, `enum`, `math` and `datetime`. No `attrs` and no Pydantic, so import-linter's "Domain is framework-free" contract holds without exceptions.

---

## 2. Module layout

```
src/river_levels/domain/
├── __init__.py        # docstring only (unchanged); callers import from the modules
├── model.py           # LevelStatus, TypicalRange, Location, Measure, Station, DailyReading
└── exceptions.py      # DomainError and subclasses

tests/unit/domain/
├── conftest.py        # make_measure / make_station factory fixtures
├── test_level_status.py
├── test_typical_range.py        # includes Hypothesis properties
├── test_location.py
├── test_measure.py
├── test_station.py
├── test_daily_reading.py
└── test_exceptions.py

docs/adr/
├── README.md                          # format and index
└── 0001-float-for-measurements.md
```

`__init__.py` does not re-export names. Importing from `river_levels.domain.model` keeps each import's origin obvious and avoids import cycles as the package grows. This matches the Cosmic Python layout already sketched in `docs/OVERVIEW.md`.

The skeleton's `domain/__init__.py` docstring mentions commands and events. It is updated to say the package holds the model and its exceptions, since commands and events are out of scope.

---

## 3. Class diagram

```mermaid
classDiagram
    class LevelStatus {
        <<StrEnum>>
        LOW = "low"
        NORMAL = "normal"
        HIGH = "high"
        UNKNOWN = "unknown"
    }
    class TypicalRange {
        <<frozen value object>>
        +float low
        +float high
        +classify(value: float) LevelStatus
    }
    class Location {
        <<frozen value object>>
        +float latitude
        +float longitude
    }
    class Measure {
        <<frozen value object>>
        +str id
        +str parameter
        +str | None qualifier
        +str | None datum_type
        +int | None period_seconds
        +str | None unit
        +str | None value_type
    }
    class Station {
        <<entity, identity = reference>>
        +str reference
        +str label
        +str | None town
        +str | None river_name
        +str | None ea_area
        +str | None ea_region
        +Location | None location
        +TypicalRange | None typical_range
        +tuple~Measure~ measures
        +measure(measure_id: str) Measure
        +level_status(value: float | None) LevelStatus
    }
    class DailyReading {
        <<frozen value object, ordered>>
        +date day
        +str measure_id
        +float max_value
    }
    Station "1" o-- "0..1" Location
    Station "1" o-- "0..1" TypicalRange
    Station "1" o-- "0..*" Measure
    TypicalRange ..> LevelStatus : classify
    DailyReading ..> Measure : measure_id
```

`DailyReading` refers to its measure by id, not by holding a `Measure`. A year of daily readings is 365 small objects, and the caller already knows the measure.

---

## 4. Data models and interfaces

All signatures below are what mypy strict will check. Validation errors are `InvalidDomainValueError` (section 5).

### 4.1 Validation helpers (private, in `model.py`)

```python
def _require_text(field: str, value: str) -> None:
    """Reject empty or whitespace-only strings. The value is kept as given, not stripped."""

def _require_finite(field: str, value: float) -> None:
    """Reject NaN, +inf and -inf (math.isfinite)."""
```

Two small helpers keep every `__post_init__` to a few readable lines and give all error messages the same shape: `"<Type>.<field> must ...: got <value!r>"`.

### 4.2 `LevelStatus`

```python
class LevelStatus(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    UNKNOWN = "unknown"
```

`StrEnum` (Python 3.11+) gives the lowercase string values that Requirement 2.8 asks for. `str(LevelStatus.HIGH) == "high"`, and Pydantic will serialise it as `"high"` in feature 4 without a custom encoder.

The enum is not given an ordering. `UNKNOWN` has no place on the low to high scale, so `LOW < HIGH` would be a misleading operator. A plain `StrEnum` would still compare its values as strings (`HIGH < LOW`, because `"high" < "low"`), so `LevelStatus` overrides `<`, `<=`, `>` and `>=` to return `NotImplemented`, and comparing two statuses raises `TypeError`. Equality with the string values is unchanged. The monotonicity property test uses its own rank mapping instead.

### 4.3 `TypicalRange`

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class TypicalRange:
    low: float
    high: float

    def __post_init__(self) -> None:   # finite, and low < high
    def classify(self, value: float) -> LevelStatus:
        # value < low -> LOW; value > high -> HIGH; otherwise NORMAL (inclusive band)
```

- Zero and negative bounds are valid, because levels in mAOD can be below datum (the Java tests cover negative ranges too).
- `low == high` is rejected. A band of zero width can't say anything useful, and it is the shape a bad sentinel (`-1, -1`) would take.
- `classify` rejects a non-finite value. A NaN would otherwise fall through both comparisons and come back as `NORMAL`, which is a silent, wrong answer.
- `classify` never returns `UNKNOWN`. Only `Station.level_status` does, when there is no range or no value.

### 4.4 `Location`

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class Location:
    latitude: float     # -90..90 inclusive
    longitude: float    # -180..180 inclusive
```

`(0.0, 0.0)` is a valid `Location` in the domain, because it is a real point. Treating the Java `0.0, 0.0` as "missing" is the read model's job in feature 3, which is the only place that knows about that sentinel.

### 4.5 `Measure`

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class Measure:
    id: str                          # EA notation, e.g. "E13880-level-stage-i-15_min-mAOD"
    parameter: str                   # "level", "flow", ...
    qualifier: str | None = None     # "Stage", "Downstream Stage", ...
    datum_type: str | None = None
    period_seconds: int | None = None
    unit: str | None = None          # "mAOD", "mASD", "m3/s", ...
    value_type: str | None = None    # "instantaneous", ...
```

- `kw_only=True` here, and on `TypicalRange` and `Location`, because a swapped pair of positional floats can still be valid (a latitude and longitude are often both in range). For `Measure`, seven fields, five of them optional strings, are easy to pass in the wrong order.
- `id` is the EA notation (the last path segment of the measure URI). The Java table keeps the full URI in `station_reading_type.measure`. Feature 3 strips the prefix. The notation is stable, readable in URLs and unique across the EA network, while the surrogate `id` column is internal to the Java database.
- `datum_type` is kept as the string the source gives. Shortening the EA URI to `"datumAOD"` is a presentation choice for feature 4.
- `id` is a field name that shadows the built-in only inside the class body, where it is harmless. Ruff's `A` rules are not enabled, so this needs no ignore.

### 4.6 `Station`

```python
@dataclass(frozen=True, slots=True, kw_only=True, eq=False)
class Station:
    reference: str
    label: str
    town: str | None = None
    river_name: str | None = None
    ea_area: str | None = None
    ea_region: str | None = None
    location: Location | None = None
    typical_range: TypicalRange | None = None
    measures: tuple[Measure, ...] = ()

    def __post_init__(self) -> None:   # text checks, duplicate measure ids, build index
    def __eq__(self, other: object) -> bool:   # same type and same reference
    def __hash__(self) -> int:                 # hash(reference)
    def measure(self, measure_id: str) -> Measure:          # or raises MeasureNotFoundError
    def level_status(self, value: float | None) -> LevelStatus:
```

- **Entity identity.** `eq=False` turns off the generated field-by-field `__eq__`, and the hand-written `__eq__` and `__hash__` use `reference` only. Two loads of the same station with different labels are still the same station. `__eq__` returns `NotImplemented` for non-`Station` objects.
- **Frozen even though it is an entity.** This API only reads stations, and ingestion stays in Java. If a write side is added later, `Station` can drop `frozen` then, with an ADR. Until then immutability is the simpler, safer choice.
- **Measures as a tuple.** The type is `tuple[Measure, ...]`, so it can't be changed after creation and keeps the order the caller gave (feature 3 will order by id). `__post_init__` copies `measures` into a tuple with `object.__setattr__` (the standard way to set a field on a frozen dataclass), so a list passed at runtime can't be changed afterwards. `measure(id)` is a linear scan: a station has a handful of measures, and keeping no private index means the entity holds only its own fields (`dataclasses.asdict` shows nothing extra).
- **Optional text.** `town`, `river_name`, `ea_area` and `ea_region` (and the optional strings on `Measure`) may be `None` but not blank, so an empty string can't stand in for missing.
- **Duplicates.** If two measures share an id, `__post_init__` raises `InvalidDomainValueError` naming the station and the id. The Java schema has no unique constraint, so feature 3 must de-duplicate before building a `Station`.
- **`level_status`** returns `UNKNOWN` when `typical_range` is `None` or `value` is `None`. Otherwise it delegates to `typical_range.classify(value)`.

### 4.7 `DailyReading`

```python
@dataclass(frozen=True, slots=True, order=True)
class DailyReading:
    day: date          # UTC calendar day
    measure_id: str
    max_value: float
```

- `order=True` compares `(day, measure_id, max_value)` in field order, which gives the required sort by day then measure. `max_value` is only a tie-breaker.
- `datetime` is a subclass of `date`, so mypy alone would let one through. `__post_init__` checks `isinstance(self.day, datetime)` and raises, so a time of day can't slip in.

### 4.8 Exceptions (`exceptions.py`)

```python
class DomainError(Exception): ...

class InvalidDomainValueError(DomainError, ValueError): ...

class StationNotFoundError(DomainError):
    def __init__(self, reference: str) -> None:
        self.reference = reference
        super().__init__(f"No station with reference {reference!r}")

class MeasureNotFoundError(DomainError):
    def __init__(self, station_reference: str, measure_id: str) -> None:
        self.station_reference = station_reference
        self.measure_id = measure_id
        super().__init__(f"Station {station_reference!r} has no measure {measure_id!r}")
```

- `InvalidDomainValueError` also subclasses `ValueError`, so code that already catches `ValueError` still works, and it reads naturally to any Python developer.
- The not-found errors carry their identifiers as attributes, so the API's exception handler (feature 4) can build a Problem Details body without parsing the message. Both define `__reduce__`, so they rebuild from those identifiers and survive pickling (worker processes, some log handlers).
- `StationNotFoundError` is defined here but only raised from feature 3 onwards.

---

## 5. Error handling

| Situation | Raised | Where |
|---|---|---|
| Empty or whitespace `reference`, `label`, `Measure.id`, `parameter`, `DailyReading.measure_id`, or a blank optional string | `InvalidDomainValueError` | `__post_init__` |
| NaN or infinity in any float field, or passed to `classify` | `InvalidDomainValueError` | `__post_init__`, `classify` |
| `TypicalRange.low >= high` | `InvalidDomainValueError`, message shows both values | `TypicalRange.__post_init__` |
| Latitude or longitude out of range | `InvalidDomainValueError` | `Location.__post_init__` |
| `period_seconds` given and `<= 0`, or a `bool` | `InvalidDomainValueError` | `Measure.__post_init__` |
| Duplicate measure id on one station | `InvalidDomainValueError`, names station and id | `Station.__post_init__` |
| `DailyReading.day` is a `datetime` | `InvalidDomainValueError` | `DailyReading.__post_init__` |
| Unknown measure id on a station | `MeasureNotFoundError` | `Station.measure` |
| Unknown station reference | `StationNotFoundError` | Read model, feature 3 |

The domain does not log and does not catch its own exceptions. How each one becomes an HTTP status is decided in one exception handler in feature 4. Messages contain no HTTP or framework terms (Requirement 7.5).

Runtime type checks are limited to what mypy can't see: NaN and infinity, value ranges, and the `datetime` versus `date` case. The domain does not re-check that a `str` field is a `str`. mypy strict covers that at every call site in this codebase.

---

## 6. Numeric type: `float` (ADR 0001)

Decision, as agreed: measured values are `float`. `docs/adr/0001-float-for-measurements.md` records it:

- **Context.** The Java database stores levels, typical ranges and coordinates as `double precision`. The API returns JSON numbers. The domain only compares values and never adds money-like amounts.
- **Decision.** Use `float` in the domain, and reject NaN and infinity at construction.
- **Consequences.** No conversion layer between the database driver, the domain and Pydantic. `Decimal(0.1)` built from a double would show false precision (`0.1000000000000000055…`). Exact-decimal arithmetic is not available, and is not needed for comparisons against a typical range. If the schema moves to `NUMERIC` under Alembic, this ADR is revisited.

`docs/adr/README.md` describes the format (Status, Context, Decision, Consequences), the `NNNN-short-title.md` naming, the rule that accepted ADRs are superseded rather than edited, and an index table. The index lists the six decisions already planned in `docs/OVERVIEW.md` section 11 as "to be written", so the folder shows where it is heading.

---

## 7. How later features use this

```mermaid
flowchart LR
    DB[(Java PostgreSQL<br/>station, station_reading_type,<br/>station_reading)] --> RM[Feature 3: read model<br/>maps rows, drops sentinels,<br/>de-duplicates]
    RM --> D[Domain types<br/>Station, Measure,<br/>DailyReading]
    D --> API[Features 4 and 5: API<br/>Pydantic schemas,<br/>Problem Details]
```

| Java column | Domain field | Mapping in feature 3 |
|---|---|---|
| `station.station_reference` | `Station.reference` | As is |
| `station.lat`, `station.lon` | `Station.location` | `None` when both are `0.0` |
| `station.typical_range_low`, `_high` | `Station.typical_range` | `None` when either is `-1`, or when `low >= high` (logged) |
| `station.ea_area_name`, `ea_region_name` | `ea_area`, `ea_region` | Empty string to `None` |
| `station_reading_type.measure` | `Measure.id` | Strip the URI prefix to the notation |
| `station_reading_type.period` | `Measure.period_seconds` | `0` to `None` |
| `station_reading_type.unit_name` | `Measure.unit` | Empty string to `None` |

This table is guidance for feature 3, not part of this feature's code.

---

## 8. Testing strategy

All tests are unit tests in `tests/unit/domain/`. They need no services and should run in well under a second.

**Example-based tests (pytest).** One test module per type. Parametrised tests cover the boundaries: the poles and ±180 for `Location`, values exactly at `low` and `high` for `classify`, `low == high` and `low > high` for `TypicalRange`, empty and whitespace strings, `0` and negative periods, NaN, `inf` and `-inf`. Each acceptance criterion maps to at least one named test, and each test name says the behaviour it checks.

**Factories.** `tests/unit/domain/conftest.py` provides `make_measure` and `make_station` fixtures that return builder functions with sensible defaults (the Bourn Brook station `E24805` from the Java `TestDataBuilder`). Tests override only the fields they care about, which keeps them short.

**Property-based tests (Hypothesis).** Strategies build finite floats and valid ranges (`low` drawn, then `high = low + positive gap`).

| Property | Requirement |
|---|---|
| For any range and `a <= b`, `rank(classify(a)) <= rank(classify(b))` | 2.6 |
| `classify(v)` is `LOW` iff `v < low`, `HIGH` iff `v > high`, else `NORMAL` | 2.2 to 2.4 |
| `TypicalRange(low, high)` succeeds iff `low < high`, for any finite pair | 1.2, 1.3 |
| Any `Location` inside the bounds builds; any outside raises | 3.2, 3.3 |
| A `Station`'s `measure(m.id)` returns `m` for every measure it was built with | 5.6 |
| Sorting a shuffled list of `DailyReading` gives day then measure order | 6.6 |

Hypothesis is added to the dev dependency group. Its local database folder `.hypothesis/` is added to `.gitignore`. No custom Hypothesis profile is needed yet. The default settings are deterministic enough for these fast properties, and a failing example is printed in full.

**Coverage.** The domain is pure logic, so the target is 100% line and branch coverage for `river_levels.domain`. The global 90% floor in `pyproject.toml` stays as it is. Enforcing 100% on the domain needs a Makefile and CI change (a second coverage report filtered to the domain), which the remote tools can't write. That is an optional task in `tasks.md`, with the changed files attached for you to copy.

**Architecture.** `lint-imports` already forbids framework imports from the domain. No contract changes are needed.

---

## 9. Risks and trade-offs

| Risk | Mitigation |
|---|---|
| Frozen `Station` blocks a future write side | Only the read side exists. Dropping `frozen` later is a small, local change, and would come with an ADR. |
| `float` equality surprises (for example `0.1 + 0.2`) | The domain only compares readings with range bounds and never adds values. ADR 0001 explains this. |
| Strict validation could reject real data from the Java database | That is deliberate. Feature 3 maps or drops bad rows at the boundary and logs them, so one bad station never breaks a list. |
| Hypothesis tests becoming slow or flaky | The strategies are small and bounded, and the properties are pure functions with no I/O. |
