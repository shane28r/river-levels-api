# Design: Docker Image CI

**Feature:** `docker-image-ci`
**Stage:** 2 of 3 (Design). Approved 2026-12-23.
**Requirements:** [`requirements.md`](requirements.md), approved 2026-12-23
**Depends on:** `docker-image-ci` in `river-levels-infra`, applied first

## 1. Overview

| File | Change |
| --- | --- |
| `Dockerfile`, `.dockerignore` | New |
| `src/river_levels/config.py`, `app.py`, `routes/health.py` | The API reports the build version it was given |
| `scripts/image_release.py` | New: works out the version, publishes and promotes |
| `.github/workflows/ci.yml` | Two new jobs, `image` and `publish`, and a change to run cancelling |
| `.github/workflows/promote.yml` | New: the Promote action |
| `README.md`, `docs/adr/0007-image-tags-and-promotion.md` | Documentation |

```mermaid
graph LR
  subgraph "Pull request and main"
    C[checks]
    I[integration]
    B[image<br/>build, start, check /health]
  end
  subgraph "main only"
    P[publish<br/>log in to AWS, push, move latest]
  end
  subgraph "By hand"
    R[promote.yml<br/>move stable]
  end
  C --> P
  I --> P
  B -- the checked image --> P
  P --> ECR[(ECR<br/>river-levels/api)]
  R --> ECR
```

## 2. The image

A trial version of this Dockerfile was built and run on an ARM Mac: 17 seconds to build, 69 MB compressed, `/health` answered with no database, and it stopped in under a second.

Two stages, both from `python:3.12-slim-trixie`:

1. **Build:** copies in `uv`, installs the locked runtime dependencies, then installs the API itself as a normal package. `uv sync --locked` fails if `uv.lock` is out of date.
2. **Run:** copies only the finished virtual environment. There is no `uv`, source folder or tests in the final image. It runs as a user called `app`, not root, on port 8000, with one Uvicorn process.

- Dependencies are installed before the source is copied, so Docker can reuse that layer when only the code changes.
- Uvicorn is started directly, not through a shell, so it receives the stop signal and shuts down cleanly.
- `.dockerignore` excludes everything, then allows `pyproject.toml`, `uv.lock`, `README.md` and `src`. A `.env` file can't get in by accident. (The README is there because the package build reads it.)
- The base image is named by tag, not by exact digest, so each build picks up Python and Debian security fixes.

## 3. The version

```mermaid
graph LR
  T[pyproject.toml<br/>1.4.0] --> V[1.4.0-42]
  N[GitHub run number<br/>42] --> V
  V --> TAG[image tag]
  V --> ENV[RIVER_LEVELS_BUILD_VERSION<br/>inside the image]
  ENV --> H["/health and OpenAPI"]
```

- The Dockerfile takes a `BUILD_VERSION` argument and stores it as the environment variable `RIVER_LEVELS_BUILD_VERSION`. It's set last, so a new version doesn't rebuild the other layers.
- `Settings` gets an optional `build_version`. `create_app` uses it if it's set, and otherwise the package version, as now.
- `/health` returns `request.app.version`, the same value the OpenAPI document uses, so the two can't differ.
- The image's labels hold the version, the full commit and the repository URL.
- `scripts/image_release.py version` reads `pyproject.toml` and fails unless the version is three plain numbers.

## 4. The CI workflow

### `image` job (pull requests and `main`)

Runs on GitHub's ARM runner, `ubuntu-24.04-arm`, which is free for public repositories. An ordinary runner would have to emulate ARM, which is much slower.

1. Work out the version and build the image.
2. Start it, wait for `/health`, and compare the version it reports. On failure, print the container's logs.
3. On `main` only, save the image as a workflow artifact, kept for 1 day.

It runs alongside the existing jobs, so it adds little waiting. It doesn't run for a push to a feature branch, because the pull request covers that.

### `publish` job (`main` only)

Runs after `checks`, `integration` and `image` have all passed. It loads the saved image, so what's pushed is exactly what was checked.

It's a separate job so that it alone has `id-token: write`, the permission to ask for the AWS login. Pull request code never runs with it.

`scripts/image_release.py publish` then does these steps:

| Step | If it's already there |
| --- | --- |
| Push `1.4.0-42` | Leave it and use the one in ECR |
| Add `sha-3f2a1c9` to that image | Leave it |
| Move `latest` to that image | Skip if `latest` is already on this build or a higher build number |

Every step can be repeated safely, so re-running a half-finished job completes it. The last rule is what stops a slow older run from moving `latest` backwards.

Finally it writes the tags to the run's summary page.

### Runs that overlap

- Today, a new push cancels the run before it, on every branch. That stays for feature branches and pull requests. On `main`, each run gets its own group, so none is cancelled.
- `publish` jobs run one at a time, using a queue (`queue: max`) so that none is dropped.

### Something to remember

The build number belongs to the workflow file. Renaming `ci.yml` would start it again from 1, and `latest` would stop moving until the numbers caught up. A comment in the file will say so.

## 5. The Promote action

`promote.yml` appears on the repository's Actions page with a **Run workflow** button and one box, the version. It calls `scripts/image_release.py promote <version>`:

1. Check that it looks like `1.4.0-42`.
2. Find that image in ECR.
3. Note which version is `stable` now.
4. If it's a different image, put the `stable` tag on the chosen one. ECR does this from the image's manifest (its list of layers), so nothing is downloaded or rebuilt.
5. Write "`stable` was `1.3.2-37`, now `1.4.0-42`" to the summary.

Rolling back is the same action with the older version. Promotions queue behind each other.

It refuses to run from a branch other than `main`, with a message. AWS would refuse the login anyway.

## 6. Why a Python script

The rules for `latest`, re-runs and promotion need real tests, which is hard to do inside workflow files. The script uses only the standard library, calls the `aws` and `docker` commands that GitHub's runners already have, and keeps the decisions separate from those calls. It can be copied to the client and ingestor repositories as it is, because the image repository's name is an argument.

## 7. AWS access and secrets

- One GitHub secret: `AWS_ACCOUNT_ID`. The workflow builds the role name and the registry address from it, so GitHub hides the number wherever it would appear in the logs.
- The region and role name are plain text in the workflow.
- The version typed into Promote is passed as an environment variable and checked, never pasted into a shell command.
- Run summaries only show tags, not registry addresses.

## 8. When things go wrong

| Problem | What happens |
| --- | --- |
| `uv.lock` doesn't match the new version | The checks and the build fail, as now |
| The image starts but `/health` doesn't answer | The run fails and shows the container's logs |
| AWS login or push fails | The checks still show as passed, and the job can be re-run. The saved image lasts 1 day; after that, re-run the whole workflow |
| Promoting a version that doesn't exist, or has been cleaned up | Clear message, and `stable` doesn't move |
| Nothing is `stable` yet | The first promotion works, and says there was none before |

## 9. Testing

- **Unit tests for the script**, with a fake registry: version rules, first publish, re-run, half-finished re-run, `latest` not going backwards, promote, roll back, already stable, unknown version.
- **Unit tests for the API**: `/health` and OpenAPI with and without a build version.
- **The image** is tested by CI itself, and by building it locally before the pull request.
- **End to end**, after merging: check the first image in ECR, promote it, promote it again, and try a version that doesn't exist.

## 10. Getting it live

1. Merge and apply the infra change.
2. Add the `AWS_ACCOUNT_ID` secret to this repository.
3. Merge this change. The first image is pushed.
4. Run Promote with that version, which creates `stable`.

## 11. Requirements covered

| Requirement | Section |
| --- | --- |
| 1 The image | 2 |
| 2 The version is visible | 3 |
| 3 Pull requests | 4 |
| 4 Merges to `main` | 4 |
| 5 Promote and roll back | 5 |
| 6 Safe access to AWS | 4, 7 |
| 7 Documentation | 1, 10 |

## 12. Checked against

- [GitHub: controlling overlapping runs](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency) and [ARM runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)
- [ECR: permissions for pushing](https://docs.aws.amazon.com/AmazonECR/latest/userguide/image-push-iam.html) and [moving a tag](https://docs.aws.amazon.com/AmazonECR/latest/userguide/image-retag.html)
