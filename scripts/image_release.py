"""Version, publish and promote the Docker image. The GitHub workflows run this.

    python3 scripts/image_release.py version --build 42
    python3 scripts/image_release.py publish 1.4.0-42 --commit <sha> --image <local image> \\
        --registry <host> --repository river-levels/api
    python3 scripts/image_release.py promote 1.4.0-42 --repository river-levels/api

``version`` prints the version in ``pyproject.toml`` joined to the build number. ``publish``
pushes a local image and tags it. ``promote`` moves ``stable`` to an image that is already in
the registry, which is also how to roll back. See ``docs/adr/0007-image-tags-and-promotion.md``.

It uses only the standard library, and calls the ``aws`` and ``docker`` commands, so a workflow
can run it without installing anything. They must already be logged in, with ``AWS_REGION`` set.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

LATEST = "latest"
STABLE = "stable"

# No leading zeros: "01.4.0" and "1.4.0" would be two names for one version.
_NUMBER = r"(?:0|[1-9][0-9]*)"
_VERSION = re.compile(rf"{_NUMBER}\.{_NUMBER}\.{_NUMBER}")
_BUILD_TAG = re.compile(rf"{_VERSION.pattern}-([1-9][0-9]*)")
_COMMIT = re.compile(r"[0-9a-f]{40}")


class ReleaseError(Exception):
    """A problem to report to whoever ran the workflow, without a traceback."""


@dataclass(frozen=True)
class Image:
    """An image in the registry. The digest identifies its content; the manifest lists it."""

    digest: str
    manifest: str
    media_type: str


class Registry(Protocol):
    """The image repository, as ``publish`` and ``promote`` need it."""

    def find(self, tag: str) -> Image | None:
        """The image with this tag, or None if there isn't one."""

    def tags(self, image: Image) -> Sequence[str]:
        """Every tag on this image."""

    def push(self, local_image: str, tag: str) -> None:
        """Push an image from this machine, with this tag."""

    def add_tag(self, image: Image, tag: str) -> None:
        """Put this tag on an image that is already there, moving it if another has it."""


# --- Versions


def full_version(pyproject: str, build: str) -> str:
    """Join the version in the text of a ``pyproject.toml`` to a build number."""
    version = tomllib.loads(pyproject).get("project", {}).get("version")
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise ReleaseError(
            f"The version in pyproject.toml must be three numbers, such as 1.4.0, not {version!r}."
        )
    tag = f"{version}-{build}"
    build_number(tag)
    return tag


def build_number(version: str) -> int:
    """The build number at the end of a full version, which must be well formed."""
    match = _BUILD_TAG.fullmatch(version)
    if match is None:
        raise ReleaseError(
            f"{version!r} isn't a version and build number, such as 1.4.0-42. "
            "The summary of each CI run on main shows the one it published."
        )
    return int(match[1])


def commit_tag(commit: str) -> str:
    """The tag for a full commit hash, such as ``sha-3f2a1c9``."""
    if not _COMMIT.fullmatch(commit):
        raise ReleaseError(f"{commit!r} isn't a full commit hash.")
    return f"sha-{commit[:7]}"


def _version_of(registry: Registry, image: Image) -> str | None:
    """The full version an image was published as, or None if it has no such tag."""
    versions = [tag for tag in registry.tags(image) if _BUILD_TAG.fullmatch(tag)]
    return max(versions, key=build_number, default=None)


# --- Publish and promote


def publish(registry: Registry, local_image: str, version: str, commit: str) -> str:
    """Push an image and tag it, and return a summary.

    Each step first checks whether it has been done, so running this again completes a run that
    stopped half way, and changes nothing after one that finished.
    """
    build = build_number(version)
    sha_tag = commit_tag(commit)

    image = registry.find(version)
    if image is None:
        registry.push(local_image, version)
        image = registry.find(version)
        if image is None:
            raise ReleaseError(f"{version} was pushed, but the registry doesn't have it.")
        version_note = "Pushed"
    else:
        # A re-run may have rebuilt the image. The one already published is the one to keep.
        version_note = "Already there, left alone"

    tagged = registry.find(sha_tag)
    if tagged is None:
        registry.add_tag(image, sha_tag)
        sha_note = "Added"
    elif tagged.digest == image.digest:
        sha_note = "Already there, left alone"
    else:
        sha_note = "On an earlier build of the same commit, left alone"

    latest_note = _move_latest(registry, image, build)
    return "\n".join(
        [
            f"### Image `{version}`",
            "",
            "| Tag | Result |",
            "| --- | --- |",
            f"| `{version}` | {version_note} |",
            f"| `{sha_tag}` | {sha_note} |",
            f"| `{LATEST}` | {latest_note} |",
            "",
            f"To make it `{STABLE}`, run the Promote action with `{version}`.",
        ]
    )


def _move_latest(registry: Registry, image: Image, build: int) -> str:
    """Move ``latest`` to this image, unless it is already on this build or a newer one."""
    current = registry.find(LATEST)
    if current is not None:
        if current.digest == image.digest:
            return "Already on this build"
        current_version = _version_of(registry, current)
        if current_version is not None and build_number(current_version) >= build:
            return f"Not moved: it's on a newer build, `{current_version}`"
    registry.add_tag(image, LATEST)
    return "Moved to this build"


def promote(registry: Registry, version: str) -> str:
    """Move ``stable`` to the image with this version, and return a summary."""
    build_number(version)
    image = registry.find(version)
    if image is None:
        raise ReleaseError(
            f"There is no image {version}. It may never have been published, or have been "
            f"cleaned up. `{STABLE}` hasn't moved."
        )

    current = registry.find(STABLE)
    if current is None:
        registry.add_tag(image, STABLE)
        return f"`{STABLE}` is now `{version}`. There was none before."
    if current.digest == image.digest:
        return f"`{STABLE}` is already `{version}`. Nothing changed."
    previous = _version_of(registry, current) or current.digest
    registry.add_tag(image, STABLE)
    return f"`{STABLE}` was `{previous}`, now `{version}`."


# --- Amazon ECR


def _run(command: Sequence[str]) -> str:
    """Run a command and return its output. No shell is involved, so nothing is expanded."""
    result = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    if result.returncode != 0:
        detail = result.stderr.strip() or f"exit code {result.returncode}"
        raise ReleaseError(f"`{' '.join(command[:3])}` failed: {detail}")
    return result.stdout


class EcrRegistry:
    """One Amazon ECR repository, through the ``aws`` and ``docker`` commands."""

    def __init__(self, repository: str, host: str = "") -> None:
        self._repository = repository
        # Only needed to push. It holds the AWS account ID, so it is never printed.
        self._host = host

    def find(self, tag: str) -> Image | None:
        reply = self._ecr("batch-get-image", "--image-ids", f"imageTag={tag}")
        # A missing image isn't an error to ECR: the call succeeds and lists it as a failure.
        failures = reply.get("failures", [])
        if any(failure.get("failureCode") != "ImageNotFound" for failure in failures):
            raise ReleaseError(f"ECR couldn't look up {tag}: {json.dumps(failures)}")
        images = reply.get("images", [])
        if not images:
            return None
        found = images[0]
        return Image(
            digest=found["imageId"]["imageDigest"],
            manifest=found["imageManifest"],
            media_type=found["imageManifestMediaType"],
        )

    def tags(self, image: Image) -> Sequence[str]:
        reply = self._ecr("describe-images", "--image-ids", f"imageDigest={image.digest}")
        return [tag for detail in reply["imageDetails"] for tag in detail.get("imageTags", [])]

    def push(self, local_image: str, tag: str) -> None:
        remote = f"{self._host}/{self._repository}:{tag}"
        _run(["docker", "tag", local_image, remote])
        _run(["docker", "push", "--quiet", remote])

    def add_tag(self, image: Image, tag: str) -> None:
        # Sending the digest makes ECR refuse a manifest that was altered on the way.
        self._ecr(
            "put-image",
            "--image-tag",
            tag,
            "--image-digest",
            image.digest,
            "--image-manifest-media-type",
            image.media_type,
            "--image-manifest",
            image.manifest,
        )

    def _ecr(self, action: str, *arguments: str) -> dict[str, Any]:
        command = ["aws", "ecr", action, "--repository-name", self._repository]
        reply: dict[str, Any] = json.loads(_run([*command, *arguments, "--output", "json"]))
        return reply


# --- Command line


def _write_summary(text: str) -> None:
    """Print the summary, and show it on the run's page when GitHub is running this."""
    print(text)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with Path(path).open("a", encoding="utf-8") as summary:
            summary.write(f"{text}\n")


def _parse(arguments: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Version, publish and promote the Docker image.")
    commands = parser.add_subparsers(dest="command", required=True)

    version = commands.add_parser("version", help="print the full version")
    version.add_argument("--build", required=True, help="the workflow's run number")
    version.add_argument("--pyproject", type=Path, default=Path("pyproject.toml"))

    push = commands.add_parser("publish", help="push an image and tag it")
    push.add_argument("version", help="the full version, such as 1.4.0-42")
    push.add_argument("--commit", required=True, help="the full commit hash")
    push.add_argument("--image", required=True, help="the image on this machine")
    push.add_argument("--registry", required=True, help="the registry's host name")
    push.add_argument("--repository", required=True, help="such as river-levels/api")

    move = commands.add_parser("promote", help="move stable to a published image")
    move.add_argument("version", help="the full version, such as 1.4.0-42")
    move.add_argument("--repository", required=True, help="such as river-levels/api")
    return parser.parse_args(arguments)


def main(arguments: Sequence[str] | None = None) -> int:
    options = _parse(arguments)
    try:
        if options.command == "version":
            pyproject = options.pyproject.read_text(encoding="utf-8")
            print(full_version(pyproject, options.build))
        elif options.command == "publish":
            registry = EcrRegistry(options.repository, options.registry)
            _write_summary(publish(registry, options.image, options.version, options.commit))
        else:
            _write_summary(promote(EcrRegistry(options.repository), options.version))
    except ReleaseError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
