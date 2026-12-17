# Requirements: Domain Model

**Feature:** `domain-model`
**Stage:** 1 of 3 (Requirements). Open questions answered; awaiting approval.
**Source:** `docs/PORT_PLAN.md`, Feature 1, and `docs/OVERVIEW.md` section 5
**Java reference:** `river-levels-model/.../Station.java`, `StationReadingType.java`, `StationReading.java` and their tests

## Introduction

This feature adds the pure domain layer for the read side of the river levels API. It defines the types that later features return and reason about: stations, their measures, typical ranges, locations, level status, daily maximum readings and domain errors.

The Java model is a set of JPA entities with getters and no behaviour. Missing values are stored as sentinels (`-1` for the typical range, `0.0` for latitude and longitude), and nothing checks that a typical range makes sense. This feature replaces that with small, immutable, validated types that hold the rules themselves. A value that exists is valid, and a value that is missing is `None`.

The domain imports nothing from FastAPI, Pydantic, SQLAlchemy or any other framework, and import-linter already enforces that.

### In scope

- `Station` entity: reference, label, town, river name, EA area, EA region, optional location, optional typical range, measures
- `Measure` value object: id, parameter, qualifier, datum type, period, unit, value type
- `TypicalRange` value object with its invariant and `classify(value) -> LevelStatus`
- `Location` value object (latitude and longitude, range-checked)
- `LevelStatus` enum: `LOW`, `NORMAL`, `HIGH`, `UNKNOWN`
- `DailyReading` value object (date, measure id, maximum value)
- Domain exceptions, including `StationNotFoundError`
- Unit tests and Hypothesis property tests, with Hypothesis added as a dev dependency
- The `docs/adr/` folder and ADR 0001 (float for measurements)

### Out of scope (later features or never)

- Commands, events and the message bus (ingestion concerns, which stay in Java)
- Raw individual readings (`Reading` with a timestamp); no endpoint needs them yet
- Mapping database rows or sentinels into these types (feature 3, `station-read-model`)
- Pydantic response schemas (feature 4)
- Persistence, ORM mapping and repositories
- The Java `ProcessedFile` entity (ingestor bookkeeping)

---

## Requirements

### Requirement 1: Typical range

**User story:** As an API consumer, I want each station's normal band expressed as a validated range, so that I can trust any status worked out from it.

**Acceptance criteria**

1. The domain SHALL provide an immutable `TypicalRange` value object with a `low` and a `high` value, both `float`.
2. WHEN a `TypicalRange` is created with `low` less than `high` THEN the system SHALL accept it, including when either value is zero or negative (levels in mAOD can be below datum).
3. IF a `TypicalRange` is created with `low` greater than or equal to `high` THEN the system SHALL raise a domain validation error that states both values.
4. IF either value is NaN or infinite THEN the system SHALL raise a domain validation error.
5. Two `TypicalRange` objects with the same `low` and `high` SHALL be equal and have the same hash.

### Requirement 2: Level status and classification

**User story:** As a frontend user, I want to know whether a river is low, normal or high, so that I can see at a glance whether it is out of its usual band.

**Acceptance criteria**

1. The domain SHALL provide a `LevelStatus` enum with the members `LOW`, `NORMAL`, `HIGH` and `UNKNOWN`.
2. WHEN `TypicalRange.classify(value)` is called with a value below `low` THEN it SHALL return `LOW`.
3. WHEN `classify` is called with a value from `low` to `high` inclusive THEN it SHALL return `NORMAL`.
4. WHEN `classify` is called with a value above `high` THEN it SHALL return `HIGH`.
5. IF `classify` is called with NaN or an infinite value THEN the system SHALL raise a domain validation error.
6. `classify` SHALL be monotonic: for any range and any two values `a <= b`, the status of `a` SHALL NOT be higher than the status of `b`, in the order `LOW` < `NORMAL` < `HIGH`.
7. WHEN a station's status is asked for a value and the station has no typical range, or the value is `None`, THEN the system SHALL return `UNKNOWN`.
8. `LevelStatus` values SHALL serialise to stable lowercase strings (`"low"`, `"normal"`, `"high"`, `"unknown"`), so that later API schemas can use them directly.

### Requirement 3: Location

**User story:** As a frontend developer, I want a station's position only when it is real, so that the map never drops a pin at 0, 0 off the coast of Africa.

**Acceptance criteria**

1. The domain SHALL provide an immutable `Location` value object with `latitude` and `longitude`.
2. IF `latitude` is outside -90 to 90 inclusive THEN the system SHALL raise a domain validation error.
3. IF `longitude` is outside -180 to 180 inclusive THEN the system SHALL raise a domain validation error.
4. IF either value is NaN or infinite THEN the system SHALL raise a domain validation error.
5. The boundary values (the poles and ±180) SHALL be accepted, as the Java tests require.
6. Two `Location` objects with the same coordinates SHALL be equal.

### Requirement 4: Measure

**User story:** As an API consumer, I want each time series at a station described clearly, so that I never mix a level in mAOD with a flow in m³/s.

**Acceptance criteria**

1. The domain SHALL provide an immutable `Measure` value object with `id`, `parameter`, `qualifier`, `datum_type`, `period_seconds`, `unit` and `value_type`.
2. The `id` SHALL be the EA measure notation (for example `E13880-level-stage-i-15_min-mAOD`), not the database's surrogate key and not the full URI.
3. IF `id` or `parameter` is empty or only whitespace THEN the system SHALL raise a domain validation error.
4. `qualifier`, `datum_type`, `unit` and `value_type` SHALL be optional (`None` when missing), because the EA does not supply them for every measure.
5. `period_seconds` SHALL be optional, and IF it is given and is not a positive integer THEN the system SHALL raise a domain validation error.
6. Two `Measure` objects with the same fields SHALL be equal.

### Requirement 5: Station

**User story:** As an API consumer, I want a station that carries its own details and measures, so that one object answers "where is it, what does it measure, and is it high?".

**Acceptance criteria**

1. The domain SHALL provide a `Station` entity with `reference`, `label`, `town`, `river_name`, `ea_area`, `ea_region`, `location`, `typical_range` and `measures`.
2. IF `reference` or `label` is empty or only whitespace THEN the system SHALL raise a domain validation error.
3. `town`, `river_name`, `ea_area`, `ea_region`, `location` and `typical_range` SHALL be optional, with `None` meaning missing. Sentinel values (`-1`, `0.0`, empty strings) SHALL NOT be used to mean missing.
4. `measures` SHALL be an immutable, ordered collection, and MAY be empty (a station with no measures is still a station).
5. IF two measures on one station share an `id` THEN the system SHALL raise a domain validation error naming the duplicate.
6. WHEN `station.measure(measure_id)` is called with the id of one of its measures THEN it SHALL return that measure.
7. IF `station.measure(measure_id)` is called with an id the station does not have THEN the system SHALL raise `MeasureNotFoundError` naming the station and the measure.
8. WHEN `station.level_status(value)` is called THEN it SHALL return the typical range's classification of the value, or `UNKNOWN` as set out in Requirement 2.7.
9. Two `Station` objects SHALL be equal when their `reference` is equal, and SHALL hash on `reference` only, because a station is an entity identified by its EA reference.

### Requirement 6: Daily reading

**User story:** As a frontend user, I want one maximum value per day for one measure, so that I can chart a year of levels without mixing different measures.

**Acceptance criteria**

1. The domain SHALL provide an immutable `DailyReading` value object with `day` (a calendar date), `measure_id` and `max_value`.
2. `day` SHALL be a `datetime.date`, not a `datetime`, and SHALL mean the UTC calendar day.
3. IF `day` is a `datetime` THEN the system SHALL raise a domain validation error, so that a time of day can't slip in.
4. IF `measure_id` is empty or only whitespace THEN the system SHALL raise a domain validation error.
5. IF `max_value` is NaN or infinite THEN the system SHALL raise a domain validation error.
6. Daily readings SHALL sort by `day` and then by `measure_id`.

### Requirement 7: Domain errors

**User story:** As a developer of the API layer, I want a small, explicit set of domain exceptions, so that I can map each one to the right HTTP response in one place.

**Acceptance criteria**

1. The domain SHALL define a base `DomainError` exception that every domain exception inherits from.
2. The domain SHALL define `InvalidDomainValueError` (also a `ValueError`) for every validation failure in Requirements 1 to 6.
3. The domain SHALL define `StationNotFoundError`, carrying the `reference` that was not found and a message that includes it.
4. The domain SHALL define `MeasureNotFoundError`, carrying the station reference and the measure id.
5. Domain exception messages SHALL NOT contain HTTP status codes or framework terms.

### Requirement 8: Framework-free, typed and tested

**User story:** As a maintainer, I want the domain to be plain, typed Python with strong tests, so that I can read it in one sitting and trust it.

**Acceptance criteria**

1. The domain package SHALL import only from the standard library and from itself, and `lint-imports` SHALL pass.
2. All domain code SHALL pass `mypy --strict` and Ruff with the existing configuration, with no new blanket ignores.
3. The domain SHALL have unit tests for every acceptance criterion above, in `tests/unit/domain/`.
4. The tests SHALL include Hypothesis property tests for at least: `classify` monotonicity, `classify` agreeing with the range boundaries, and `TypicalRange` accepting exactly the pairs where `low < high`.
5. WHEN `make check` runs THEN all checks SHALL pass and total coverage SHALL stay at or above 90%, with the domain package at 100% line and branch coverage.
6. Hypothesis SHALL be added to the dev dependency group, with `uv.lock` updated.

---

### Requirement 9: Architecture decision records

**User story:** As a maintainer, I want the significant design choices written down with their reasons, so that I can see the trade-offs were deliberate.

**Acceptance criteria**

1. The repository SHALL contain a `docs/adr/` folder with a short README that explains the format and lists every ADR.
2. Each ADR SHALL be a numbered Markdown file (`NNNN-short-title.md`) with the sections Status, Context, Decision and Consequences.
3. This feature SHALL add `docs/adr/0001-float-for-measurements.md`, which records the choice of `float` over `Decimal` for measured values.
4. WHEN a later feature makes a significant design choice THEN it SHALL add a new ADR rather than editing an accepted one.

---

## Decisions (Shane, 2026-12-17)

1. **Numeric type:** measured values (typical range bounds, daily maximum, coordinates) are `float`, with NaN and infinity rejected. Recorded in ADR 0001 (Requirement 9).
2. **Classification boundaries:** the normal band is inclusive, so a value equal to `low` or `high` is `NORMAL`.
3. **Raw `Reading`:** left out of this feature.
4. **ADRs:** start `docs/adr/` in this feature.
5. **Exception names:** the exceptions carry an `Error` suffix (`InvalidDomainValueError`, `StationNotFoundError`, `MeasureNotFoundError`), as Ruff's N818 rule expects, so no ignores are needed. Decided during implementation.
