# ADR 0007: Image tags, and promoting by hand

**Status:** Accepted (2026-12-23)

## Context

The API is packaged as a Docker image and kept in Amazon ECR. A server needs a name for the image it should run, and people need to know which code that is, to release it at a time of their choosing, and to go back quickly when a release is bad.

A name that never changes is exact, but the server's configuration has to be edited for every release. A name that moves is convenient, but doesn't say which build is behind it. Relying on someone to bump the version for every merge fails the first time they forget.

## Decision

- **Every merge to `main` publishes one image with two fixed tags:** the version and build (`1.4.0-42`) and the commit (`sha-3f2a1c9`). The version comes from `pyproject.toml` and is bumped by hand. The build is the CI workflow's run number, so the tag is new even when the version isn't. They are joined with a hyphen because Docker tags can't contain `+`.
- **Two tags move.** `latest` follows the newest build. `stable` is the one a server runs, and moves only when someone runs the Promote action. ECR refuses to move any other tag.
- **Promoting puts `stable` on an image that already exists.** Nothing is rebuilt, so what was checked is what runs. Rolling back is promoting the older version.
- **The image knows its own version** and reports it in `/health`, because a server's configuration will only say `stable`.
- **Build numbers decide what is newer, not versions.** `latest` never moves to a lower build number, so a slow or repeated run can't move it backwards.
- **The rules are in `scripts/image_release.py`,** not in the workflow files, so that they have unit tests. It uses only the standard library and takes the repository's name as an argument, so other projects can copy it.
- **GitHub logs in to AWS with a short-lived role**, not a stored key. Only the publish and promote jobs can ask for it.

## Consequences

- Merging and releasing are separate decisions, and going back takes one action.
- Moving `stable` doesn't restart anything. Until there is an automatic deploy, a server has to pull the image again.
- Renaming `ci.yml` would restart its run numbers from 1. `latest` would then stay where it is until they caught up, and a version that wasn't bumped could meet a tag that is already taken. A comment in the file says so.
- Build numbers have gaps, since pull requests and branches use the same counter.
- Images are for ARM only. An Intel or AMD server would need a second build.
- Old images are cleaned up by rules in `river-levels-infra`, so a very old version can't be promoted. The `stable` one is always kept.
