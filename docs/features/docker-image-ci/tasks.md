# Implementation Plan: Docker Image CI

**Feature:** `docker-image-ci`
**Stage:** 3 of 3 (Implementation Planning). Written 2026-12-23. Shane asked for implementation to follow straight on.
**Inputs:** [`requirements.md`](requirements.md) and [`design.md`](design.md), both approved 2026-12-23
**Status:** Tasks 1 to 11 done 2026-12-23. `actionlint` and the Bruno CLI are not installed on the Mac, so neither was run

Tasks marked with `*` are optional. Each task lists the requirements it covers (`R4.6` means Requirement 4, criterion 6) and the tasks that must come first. Work happens on `feature/docker-image-ci`, branched from `main` at `534880a`. Nothing is committed or pushed until Shane says so.

**Names that come from `river-levels-infra`:** the role `river-levels-github-images`, the image repository `river-levels/api`, the region `eu-west-2`, and the GitHub secret `AWS_ACCOUNT_ID`. All the code can be written and tested before the infra change is applied. Merging has to wait for it.

```mermaid
graph LR
  T1[1 version setting] --> T2[2 Dockerfile]
  T3[3 script: version] --> T4[4 script: publish]
  T4 --> T5[5 script: promote]
  T2 --> T6[6 image job]
  T3 --> T6
  T4 --> T7[7 publish job]
  T6 --> T7
  T5 --> T8[8 promote.yml]
  T7 --> T9[9 docs + ADR]
  T8 --> T9
  T9 --> T10[10 final checks]
```

---

## Tasks

- [x] **1. Let the API report a build version**
  - `config.py`: an optional `build_version`, read from `RIVER_LEVELS_BUILD_VERSION`. An empty value counts as not set.
  - `app.py`: use it as the app's version if set, otherwise `__version__`. `routes/health.py`: return `request.app.version`.
  - Tests: `/health` and OpenAPI agree, with and without a build version, and with an empty one.
  - _Requirements: R2.1 to R2.3, R2.5_
  - _Depends on: none_

- [x] **2. Add the Dockerfile and `.dockerignore`**
  - As design section 2: two stages, locked runtime dependencies, non-root user, port 8000, Uvicorn started directly. `BUILD_VERSION` and the labels (version, full commit, source) come last.
  - Build and run it locally: it's ARM, `/health` shows the build version with no database, the user isn't root, no `.env`, `uv` or tests inside, `docker stop` is quick, and a stale `uv.lock` fails the build.
  - _Requirements: R1.1 to R1.7, R2.1, R2.4_
  - _Depends on: 1_

- [x] **3. Script: work out the version**
  - `scripts/image_release.py version`, standard library only: read `pyproject.toml`, require three plain numbers, join the run number.
  - Bring the script under the lint and type checks (today they only cover `src` and `tests`), without pulling in `search_benchmark.py` if that needs unrelated changes.
  - Tests: good versions; `1.4`, `1.4.0rc1` and `01.4.0` rejected with a clear message.
  - _Requirements: R4.4_
  - _Depends on: none_

- [x] **4. Script: publish**
  - `publish` follows the table in design section 4. Keep the decisions apart from the `aws` and `docker` calls, so that the tests can use a fake registry.
  - Compare build numbers as numbers: build 100 is newer than build 99.
  - Write the tags to the run summary.
  - Tests: first publish, full re-run, re-run after stopping at each step, `latest` not moving backwards, a failed command stops the script.
  - _Requirements: R4.2, R4.5 to R4.7_
  - _Depends on: 3_

- [x] **5. Script: promote**
  - `promote <version>` follows design section 5. An image missing from ECR comes back as a "failure" entry in a successful `batch-get-image` reply, so check for it.
  - Tests: promote, roll back, already stable, nothing stable yet, unknown version, badly formed version (including shell characters), and `stable` not touched on any failure.
  - _Requirements: R5.1 to R5.5, R5.7_
  - _Depends on: 4_

- [x] **6. CI: the `image` job**
  - In `ci.yml`, on `ubuntu-24.04-arm`, for pull requests and `main`: version, build, start, compare `/health`, print the logs on failure. On `main`, save the image as an artifact for 1 day.
  - No AWS permission in this job.
  - _Requirements: R1.2, R3.1 to R3.3, R4.3_
  - _Depends on: 2, 3_

- [x] **7. CI: the `publish` job, and overlapping runs**
  - Needs `checks`, `integration` and `image`. Only for a push to `main`. The only job with `id-token: write`.
  - Log in with the role, load the artifact, run `publish`. One at a time, with `queue: max`.
  - Change the workflow's concurrency group so runs on `main` aren't cancelled. Add the comment about not renaming `ci.yml`.
  - _Requirements: R4.1 to R4.3, R4.6, R5.8, R6.1 to R6.3_
  - _Depends on: 4, 6_

- [x] **8. The Promote action**
  - `promote.yml`: started by hand, one version box, fails with a message off `main`, passes the version as an environment variable, queues behind other promotions.
  - _Requirements: R5.1, R5.6, R6.1 to R6.3_
  - _Depends on: 5_

- [x] **9. Documentation**
  - README: build and run locally, the tags, when to bump the version (and running `uv lock`), promote and roll back, the `AWS_ACCOUNT_ID` secret. Mention the new setting where the others are listed.
  - `docs/adr/0007-image-tags-and-promotion.md`, and its line in the ADR index.
  - _Requirements: R7.1 to R7.3_
  - _Depends on: 7, 8_

- [x] **10. Final checks**
  - `make check` and `make test-integration` pass, and the image check from task 2 passes again.
  - Check the workflow files with `actionlint` if it's available.
  - No 12-digit number, password or `.env` in the changes.
  - _Requirements: all_
  - _Depends on: 9_

- [x] **11.\* Add a Bruno check that `/health` returns a version**
  - _Requirements: R2.1_
  - _Depends on: 1_

## After review (Shane, or when Shane says so)

- [ ] **12.** Commit, push and open the pull request. Its own CI run proves the `image` job.
- [ ] **13.** Wait until the infra change is applied and the `AWS_ACCOUNT_ID` secret is added, then merge.
- [ ] **14.** Check the first image in ECR: its three tags, and the version it reports.
- [ ] **15.** Run Promote with that version, run it again, then try a version that doesn't exist.
