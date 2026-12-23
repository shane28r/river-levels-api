# Requirements: Docker Image CI

**Feature:** `docker-image-ci`
**Stage:** 1 of 3 (Requirements). Approved 2026-12-23.
**Pairs with:** `docker-image-ci` in the `river-levels-infra` repository, which gives GitHub its AWS access and sets the tag rules. That part has to be applied before this one can push an image.

## Introduction

This feature packages the API as a Docker image and has GitHub Actions build it. A pull request proves the image builds and starts. A merge to `main` also pushes it to Amazon ECR, in the `river-levels/api` repository. A separate manual action, Promote, chooses which image is `stable`, the one a server will run.

The API has no Dockerfile yet, so this feature adds one.

### How the tags work

Every image gets two fixed tags, which never move, and can also carry two movable ones:

| Tag | Example | Moves? | Set when | Meaning |
| --- | --- | --- | --- | --- |
| Version and build | `1.4.0-42` | No | Merge to `main` | This exact build. The one to quote and promote |
| Commit | `sha-3f2a1c9` | No | Merge to `main` | The code it was built from |
| `latest` | `latest` | Yes | Merge to `main` | The newest build that passed the checks |
| `stable` | `stable` | Yes | Promote | The build a server should run |

- `1.4.0` is the `version` in `pyproject.toml`, bumped by hand in the pull request: patch for a fix, minor for a feature, major for a breaking API change.
- `42` is the run number of the GitHub workflow. It goes up by itself, so forgetting to bump the version still gives a new tag. The CI workflow also runs on branches and pull requests, so there are gaps between builds.
- Docker tags can't contain `+`, so the two parts are joined with a hyphen.

### In scope

- A Dockerfile and `.dockerignore` for the API
- Building and checking the image on pull requests and on `main`
- Pushing and tagging the image on merges to `main`
- The Promote action, which is also how to roll back
- Showing the full version in `/health` and the OpenAPI document
- README instructions

### Out of scope

- Deploying to a server, or creating one (Promote could trigger a deploy later)
- Docker Compose
- Images for the client and the ingestor, though this should be easy to copy for them
- Bumping the version automatically, Git tags, GitHub releases and changelogs
- Failing the build on vulnerability scan results (ECR already scans each image when it's pushed)
- Images for Intel/AMD servers

---

## Requirements

### Requirement 1: The image

**User story:** As the operator of the API, I want one self-contained image, so that the same build runs on my Mac, in CI and on a server.

**Acceptance criteria**

1. WHEN the image is started with no command THEN it SHALL serve the API over HTTP on a documented port, reachable from outside the container.
2. The image SHALL be built for ARM (`linux/arm64`).
3. The image SHALL install exactly the runtime dependencies in `uv.lock`, without the development ones. IF `uv.lock` is out of date THEN the build SHALL fail.
4. The API SHALL run as a non-root user.
5. The image SHALL take its settings from the existing `RIVER_LEVELS_*` environment variables. It SHALL NOT contain a `.env` file, a password or any AWS details.
6. WHEN the database is unreachable THEN the container SHALL still start and answer `/health`, as the API does today.
7. WHEN the container is told to stop THEN the API SHALL shut down cleanly rather than be killed after a timeout.

### Requirement 2: The version is visible

**User story:** As the operator, I want a running API to tell me which build it is, because the server's configuration will only say `stable`.

**Acceptance criteria**

1. WHEN the API runs from an image built on `main` THEN `GET /health` SHALL return the full version, such as `"version": "1.4.0-42"`, matching the image's tag.
2. The version in the OpenAPI document SHALL be the same value.
3. WHEN the API runs outside an image, as with `make run`, THEN both SHALL show the plain version from `pyproject.toml`, as they do now.
4. The image SHALL carry the standard labels for its version, its full commit and its source repository, so that it can be traced without starting it.
5. Moving `latest` or `stable` SHALL NOT change the version an image reports.

### Requirement 3: Pull requests

**User story:** As a developer, I want a pull request to prove that the image works, so that a broken Dockerfile never reaches `main`.

**Acceptance criteria**

1. WHEN a pull request is opened or updated THEN GitHub SHALL run the existing checks and also build the image.
2. WHEN the image is built THEN GitHub SHALL start it and check that `/health` answers with the expected version. IF it doesn't THEN the run SHALL fail.
3. A pull request SHALL NOT push an image, and SHALL NOT log in to AWS.

### Requirement 4: Merges to main

**User story:** As a developer, I want every merge to produce a tagged image without me doing anything, so that there is always a build ready to promote.

**Acceptance criteria**

1. WHEN a commit reaches `main` THEN GitHub SHALL run the lint, type, architecture, unit and integration checks. IF any fail THEN no image SHALL be pushed.
2. WHEN the checks and the image check in Requirement 3 pass THEN GitHub SHALL push the image to `river-levels/api` with its version-and-build tag, its commit tag and `latest`.
3. The image that is pushed SHALL be the one that was checked.
4. IF the version in `pyproject.toml` isn't three numbers, such as `1.4.0`, THEN the run SHALL fail with a message saying so.
5. A fixed tag SHALL never be moved to a different image. WHEN a run that already pushed its image is run again THEN it SHALL leave that image alone and still succeed.
6. WHEN two merges happen close together THEN each SHALL still get its own image, and `latest` SHALL end up on the newer one, whichever finishes first. (Today a newer run on `main` cancels the one before it, so this needs a change.)
7. WHEN the run finishes THEN its summary page SHALL show the tags it pushed, so that the version to promote is easy to copy.

### Requirement 5: Promote and roll back

**User story:** As the operator, I want to choose which build is `stable`, and go back to an earlier one quickly, so that merging and releasing are separate decisions.

**Acceptance criteria**

1. There SHALL be a Promote action, started by hand from the GitHub Actions page, that asks for a version such as `1.4.0-42`.
2. WHEN it runs THEN it SHALL move `stable` to that existing image, without rebuilding it or changing its other tags.
3. IF the version isn't a version-and-build tag, or no image has it, THEN the action SHALL fail with a clear message and leave `stable` where it was.
4. WHEN an older version is promoted THEN `stable` SHALL move back to it. That is the whole rollback.
5. WHEN the version is already `stable` THEN the action SHALL succeed without changing anything.
6. The action SHALL only work from the `main` branch.
7. WHEN it finishes THEN its summary SHALL show the version that was `stable` before and the one that is now, so that the version to roll back to is on record.
8. Merging to `main` SHALL never move `stable`.

### Requirement 6: Safe access to AWS

**User story:** As the owner of the AWS account, I want GitHub to push images without a stored AWS key, so that there is no key to leak.

**Acceptance criteria**

1. GitHub SHALL log in to AWS with the short-lived login set up in `river-levels-infra`. No AWS access key SHALL be stored in GitHub or in this repository.
2. Only the steps that push or promote SHALL be able to request that login.
3. The AWS account ID SHALL NOT appear in the repository. It is part of the role name and the registry address, and this repository's workflow logs are public, so it SHALL be held as a GitHub secret and hidden in the logs.

### Requirement 7: Documentation

**User story:** As someone new to the project, I want to know how to build, release and roll back, so that I don't have to read the workflow files.

**Acceptance criteria**

1. The README SHALL explain how to build and run the image locally, the tags, when to bump the version, and how to promote and roll back.
2. It SHALL say that bumping the version means running `uv lock` too. `uv.lock` also records the version, and CI fails if the two differ.
3. It SHALL list the GitHub settings the workflows need, without their values.

---

## Decisions (agreed 2026-12-23)

The tag scheme, hand-bumped versions, ARM images, manual promotion and servers running `stable` are already agreed. These are new:

1. **First version.** `pyproject.toml` says `0.1.0`, so the first image would be `0.1.0-<build>`. *Agreed:* keep it, and move to `1.0.0` when the API first goes live.
2. **What the image check covers.** *Agreed:* only that the image starts and `/health` answers. The integration tests already cover the database, so running them again inside the image would add time for little gain.
