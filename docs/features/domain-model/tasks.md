# Implementation Plan: Domain Model

**Feature:** `domain-model`
**Stage:** 3 of 3 (Implementation Planning). Approved and implemented 2026-12-17.
**Inputs:** [`requirements.md`](requirements.md) and [`design.md`](design.md), both approved 2026-12-17

Tasks marked with `*` are optional. Each task says which requirements it covers (`R4.2` means Requirement 4, criterion 2) and which tasks must come first. Work happens on `feature/domain-model`. Nothing is committed or pushed until you say so.

Checks are run in the cloud container and the files copied to the repo, as for the skeleton. Files the remote tools can't write (`Makefile`, `.github/workflows/`) are attached for you to copy.

---

## Tasks

- [x] **1. Add Hypothesis as a dev dependency**
  - `uv add --dev hypothesis`, and update `uv.lock`.
  - Add `.hypothesis/` to `.gitignore` under "Tool caches and reports".
  - Confirm `uv sync --locked` passes and the existing tests are still green, including under `filterwarnings = ["error"]`.
  - _Requirements: R8.6_
  - _Depends on: none_

- [x] **2. Add the domain exceptions**
  - `src/river_levels/domain/exceptions.py` with `DomainError`, `InvalidDomainValueError(DomainError, ValueError)`, `StationNotFoundError(reference)` and `MeasureNotFoundError(station_reference, measure_id)`, as in design §4.8.
  - Update the `domain/__init__.py` docstring: the package holds the model and its exceptions (design §2).
  - _Requirements: R7.1, R7.2, R7.3, R7.4, R7.5_
  - _Depends on: none_

- [x] **3. Add `LevelStatus` and the validation helpers**
  - `src/river_levels/domain/model.py` with the `LevelStatus` `StrEnum` and the private `_require_text` and `_require_finite` helpers, both raising `InvalidDomainValueError` with the message shape in design §4.1.
  - _Requirements: R2.1, R2.8_
  - _Depends on: 2_

- [x] **4. Add `TypicalRange` with `classify`**
  - Frozen, slotted dataclass. `__post_init__` checks that both values are finite and that `low < high`, with both values in the message.
  - `classify`: rejects non-finite values; `< low` is LOW, `> high` is HIGH, otherwise NORMAL.
  - _Requirements: R1.1 to R1.5, R2.2 to R2.5_
  - _Depends on: 3_

- [x] **5. Add `Location`**
  - Frozen, slotted dataclass with finite and range checks. The bounds are inclusive.
  - _Requirements: R3.1 to R3.6_
  - _Depends on: 3_

- [x] **6. Add `Measure`**
  - Frozen, slotted, keyword-only dataclass. Checks that `id` and `parameter` are not blank, and that `period_seconds` is positive when given. The other fields are optional.
  - _Requirements: R4.1 to R4.6_
  - _Depends on: 3_

- [x] **7. Add `Station`**
  - Frozen, slotted, keyword-only dataclass with `eq=False`, plus hand-written `__eq__` and `__hash__` on `reference` (design §4.6).
  - `__post_init__`: `reference` and `label` not blank; reject duplicate measure ids, naming the station and the id; build the private `_measures_by_id` index.
  - `measure(measure_id)` raises `MeasureNotFoundError`. `level_status(value)` returns UNKNOWN when there is no range or no value, and otherwise delegates to `classify`.
  - _Requirements: R2.7, R5.1 to R5.9_
  - _Depends on: 4, 5, 6_

- [x] **8. Add `DailyReading`**
  - Frozen, slotted, ordered dataclass with fields in the order `day`, `measure_id`, `max_value`.
  - `__post_init__` rejects a `datetime` passed as `day`, a blank `measure_id` and a non-finite `max_value`.
  - _Requirements: R6.1 to R6.6_
  - _Depends on: 3_

- [x] **9. Write the example-based unit tests**
  - `tests/unit/domain/conftest.py` with `make_measure` and `make_station` factory fixtures (defaults from the Java `TestDataBuilder`: `E24805`, Bourn Brook).
  - One module per type, as listed in design §2. Parametrised boundary cases: poles and ±180; values exactly at `low` and `high`; `low == high` and `low > high`; negative and zero ranges; empty and whitespace strings; `0` and negative periods; NaN, `inf` and `-inf`; `datetime` passed as `day`; duplicate measure ids; station equality and hashing ignoring non-reference fields; exception attributes and messages.
  - Every acceptance criterion in R1 to R7 maps to at least one named test.
  - _Requirements: R8.3, and checks R1 to R7_
  - _Depends on: 2 to 8_

- [x] **10. Write the core Hypothesis property tests**
  - In `test_typical_range.py`: `classify` is monotonic; `classify` agrees with the boundaries; `TypicalRange(low, high)` builds exactly when `low < high`.
  - Strategies: finite floats, and valid ranges built as `low` plus a positive gap.
  - _Requirements: R8.4, and checks R1.2, R1.3, R2.2 to R2.4, R2.6_
  - _Depends on: 1, 4_

- [x] **11\*. Write the extra Hypothesis property tests**
  - Location bounds (inside builds, outside raises), station measure lookup for any set of unique measures, and `DailyReading` sort order on shuffled lists (design §8, properties 4 to 6).
  - _Requirements: checks R3.2, R3.3, R5.6, R6.6_
  - _Depends on: 1, 5, 7, 8_

- [x] **12. Add the ADR folder and ADR 0001**
  - `docs/adr/README.md`: the format (Status, Context, Decision, Consequences), `NNNN-short-title.md` naming, the rule that accepted ADRs are superseded rather than edited, and an index. The index lists 0001 as Accepted and the six decisions from OVERVIEW §11 as "to be written".
  - `docs/adr/0001-float-for-measurements.md`, as in design §6.
  - _Requirements: R9.1 to R9.4_
  - _Depends on: none_

- [x] **13. Run all checks and verify coverage**
  - `make check` (Ruff lint and format, mypy strict, `lint-imports`, pytest with coverage) passes with no new ignores.
  - Total coverage is at least 90%, and `river_levels.domain` shows 100% line and branch coverage in the report.
  - Copy all new and changed files to the repo, then run `git status` to confirm only the expected files changed.
  - _Requirements: R8.1, R8.2, R8.5_
  - _Depends on: 1 to 12_

- [x] **14\*. Enforce 100% domain coverage in `make check` and CI**
  - Add a `cov-domain` Makefile target that reports coverage for `river_levels.domain` alone with `--fail-under=100`, include it in `check`, and add a "Domain coverage" step to `ci.yml`.
  - The remote tools can't write the Makefile or the workflow, so these two files are attached for you to copy.
  - _Requirements: strengthens R8.5_
  - _Depends on: 13_

- [x] **15\*. Update the README roadmap**
  - Mark the domain model as done in the README's roadmap and link `docs/adr/`.
  - _Requirements: none (housekeeping)_
  - _Depends on: 13_

---

## Order of work

```mermaid
graph LR
  T1[1 Hypothesis] --> T10[10 core properties]
  T2[2 exceptions] --> T3[3 LevelStatus + helpers]
  T3 --> T4[4 TypicalRange]
  T3 --> T5[5 Location]
  T3 --> T6[6 Measure]
  T3 --> T8[8 DailyReading]
  T4 --> T7[7 Station]
  T5 --> T7
  T6 --> T7
  T4 --> T10
  T7 --> T9[9 unit tests]
  T8 --> T9
  T9 --> T11[11* extra properties]
  T10 --> T13[13 checks]
  T9 --> T13
  T12[12 ADRs] --> T13
  T13 --> T14[14* coverage gate]
  T13 --> T15[15* README]
```

In practice each type and its tests are written together (test first where it helps), and the tasks are ticked off as each pair goes green.

## Requirement coverage

| Requirement | Tasks |
|---|---|
| R1 Typical range | 4, 9, 10 |
| R2 Level status and classification | 3, 4, 7, 9, 10 |
| R3 Location | 5, 9, 11* |
| R4 Measure | 6, 9 |
| R5 Station | 7, 9, 11* |
| R6 Daily reading | 8, 9, 11* |
| R7 Domain errors | 2, 9 |
| R8 Framework-free, typed and tested | 1, 9, 10, 13, 14* |
| R9 ADRs | 12 |
