"""The image release rules, against a fake registry, and the ECR calls, against fake commands."""

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from scripts import image_release
from scripts.image_release import (
    EcrRegistry,
    Image,
    ReleaseError,
    build_number,
    commit_tag,
    full_version,
    main,
    promote,
    publish,
)

COMMIT = "3f2a1c9" + "0" * 33
OTHER_COMMIT = "b" * 40
BAD_VERSIONS = [
    "",
    "1.4.0",
    "1.4-42",
    "1.4.0-0",
    "1.4.0-042",
    "01.4.0-42",
    "1.4.0rc1-42",
    "v1.4.0-42",
    "1.4.0-42\n",
    "1.4.0-٤٢",
    "latest",
    "stable",
    "sha-3f2a1c9",
    "1.4.0-42; echo hello",
    "$(whoami)",
    "--help",
]


class RegistryStoppedError(Exception):
    """The fake registry's stand-in for a command that fails."""


class FakeRegistry:
    """Images by tag, with fixed tags enforced as ECR does. Records every write."""

    def __init__(self) -> None:
        self.images: dict[str, Image] = {}
        self.writes: list[str] = []
        self.stop_before: str | None = None

    def find(self, tag: str) -> Image | None:
        return self.images.get(tag)

    def tags(self, image: Image) -> Sequence[str]:
        return [tag for tag, tagged in self.images.items() if tagged == image]

    def push(self, local_image: str, tag: str) -> None:
        self._write(Image(f"sha256:{local_image}", f"manifest of {local_image}", "type"), tag)

    def add_tag(self, image: Image, tag: str) -> None:
        self._write(image, tag)

    def _write(self, image: Image, tag: str) -> None:
        if tag == self.stop_before:
            raise RegistryStoppedError(tag)
        assert tag in {"latest", "stable"} or tag not in self.images, f"{tag} can't be moved"
        self.images[tag] = image
        self.writes.append(tag)

    def digests(self) -> dict[str, str]:
        return {tag: image.digest for tag, image in self.images.items()}


@pytest.fixture
def registry() -> FakeRegistry:
    return FakeRegistry()


@pytest.fixture
def two_builds(registry: FakeRegistry) -> FakeRegistry:
    """Builds 37 and 42, neither of them stable."""
    publish(registry, "old", "1.3.2-37", OTHER_COMMIT)
    publish(registry, "new", "1.4.0-42", COMMIT)
    registry.writes.clear()
    return registry


# --- Versions


@pytest.mark.parametrize("version", ["0.1.0", "1.4.0", "10.20.30"])
def test_full_version_joins_the_build_number(version: str) -> None:
    assert full_version(f'[project]\nversion = "{version}"', "42") == f"{version}-42"


@pytest.mark.parametrize("version", ["1.4", "1.4.0rc1", "01.4.0", "1.4.0.1", "1.4.0-1", ""])
def test_a_version_that_is_not_three_numbers_is_rejected(version: str) -> None:
    with pytest.raises(ReleaseError, match=r"three numbers, such as 1\.4\.0"):
        full_version(f'[project]\nversion = "{version}"', "42")


@pytest.mark.parametrize("pyproject", ["", "[project]\nname = 'x'", "[project]\nversion = 1"])
def test_a_missing_version_is_rejected(pyproject: str) -> None:
    with pytest.raises(ReleaseError, match="three numbers"):
        full_version(pyproject, "42")


@pytest.mark.parametrize("build", ["", "0", "x", "-1"])
def test_a_bad_build_number_is_rejected(build: str) -> None:
    with pytest.raises(ReleaseError, match="version and build number"):
        full_version('[project]\nversion = "1.4.0"', build)


def test_build_number_is_a_number() -> None:
    assert build_number("1.4.0-100") > build_number("1.4.0-99")


@pytest.mark.parametrize("version", BAD_VERSIONS)
def test_a_badly_formed_full_version_is_rejected(version: str) -> None:
    with pytest.raises(ReleaseError, match="version and build number"):
        build_number(version)


@pytest.mark.parametrize("commit", ["", "3f2a1c9", "main", COMMIT.upper()])
def test_a_commit_must_be_a_full_hash(commit: str) -> None:
    with pytest.raises(ReleaseError, match="full commit hash"):
        commit_tag(commit)


# --- Publish


def test_first_publish_sets_three_tags_on_one_image(registry: FakeRegistry) -> None:
    summary = publish(registry, "new", "1.4.0-42", COMMIT)

    assert registry.digests() == {
        "1.4.0-42": "sha256:new",
        "sha-3f2a1c9": "sha256:new",
        "latest": "sha256:new",
    }
    for tag in registry.images:
        assert f"`{tag}`" in summary


def test_publishing_again_changes_nothing(registry: FakeRegistry) -> None:
    publish(registry, "new", "1.4.0-42", COMMIT)
    before = registry.digests()
    registry.writes.clear()

    # A full re-run rebuilds the image, so its digest differs.
    publish(registry, "rebuilt", "1.4.0-42", COMMIT)

    assert registry.writes == []
    assert registry.digests() == before


@pytest.mark.parametrize("stop_before", ["1.4.0-42", "sha-3f2a1c9", "latest"])
def test_a_run_that_stopped_part_way_is_completed_by_a_re_run(
    registry: FakeRegistry, stop_before: str
) -> None:
    registry.stop_before = stop_before
    with pytest.raises(RegistryStoppedError):
        publish(registry, "new", "1.4.0-42", COMMIT)
    first_image = "rebuilt" if stop_before == "1.4.0-42" else "new"

    registry.stop_before = None
    publish(registry, "rebuilt", "1.4.0-42", COMMIT)

    assert registry.digests() == dict.fromkeys(
        ["1.4.0-42", "sha-3f2a1c9", "latest"], f"sha256:{first_image}"
    )


def test_latest_moves_to_a_newer_build(registry: FakeRegistry) -> None:
    # As text, "99" would come after "100".
    publish(registry, "old", "1.4.0-99", OTHER_COMMIT)
    publish(registry, "new", "1.4.0-100", COMMIT)

    assert registry.digests()["latest"] == "sha256:new"


def test_latest_does_not_move_back_to_an_older_build(registry: FakeRegistry) -> None:
    publish(registry, "new", "1.4.0-100", COMMIT)
    # The version is higher, but the build is older, and builds decide.
    summary = publish(registry, "old", "1.5.0-99", OTHER_COMMIT)

    assert registry.digests()["latest"] == "sha256:new"
    assert registry.digests()["1.5.0-99"] == "sha256:old"
    assert "newer build, `1.4.0-100`" in summary


def test_latest_moves_off_an_image_with_no_version(registry: FakeRegistry) -> None:
    registry.push("by-hand", "latest")

    publish(registry, "new", "1.4.0-42", COMMIT)

    assert registry.digests()["latest"] == "sha256:new"


def test_a_second_build_of_a_commit_leaves_its_commit_tag(registry: FakeRegistry) -> None:
    publish(registry, "first", "1.4.0-42", COMMIT)
    publish(registry, "second", "1.4.0-43", COMMIT)

    assert registry.digests()["sha-3f2a1c9"] == "sha256:first"
    assert registry.digests()["latest"] == "sha256:second"


def test_publish_never_moves_stable(two_builds: FakeRegistry) -> None:
    promote(two_builds, "1.3.2-37")
    publish(two_builds, "newest", "1.4.1-50", "c" * 40)

    assert two_builds.digests()["stable"] == "sha256:old"


def test_publish_rejects_bad_input_before_writing(registry: FakeRegistry) -> None:
    with pytest.raises(ReleaseError):
        publish(registry, "new", "1.4.0", COMMIT)
    with pytest.raises(ReleaseError):
        publish(registry, "new", "1.4.0-42", "3f2a1c9")

    assert registry.writes == []


def test_a_push_that_leaves_no_image_is_an_error(registry: FakeRegistry) -> None:
    class LosingRegistry(FakeRegistry):
        def push(self, local_image: str, tag: str) -> None:
            pass

    with pytest.raises(ReleaseError, match="doesn't have it"):
        publish(LosingRegistry(), "new", "1.4.0-42", COMMIT)


# --- Promote


def test_the_first_promotion_creates_stable(two_builds: FakeRegistry) -> None:
    summary = promote(two_builds, "1.3.2-37")

    assert two_builds.digests()["stable"] == "sha256:old"
    assert summary == "`stable` is now `1.3.2-37`. There was none before."


def test_promoting_moves_only_stable_and_names_both_versions(two_builds: FakeRegistry) -> None:
    promote(two_builds, "1.3.2-37")
    before = two_builds.digests()
    two_builds.writes.clear()

    summary = promote(two_builds, "1.4.0-42")

    assert two_builds.writes == ["stable"]
    assert two_builds.digests() == before | {"stable": "sha256:new"}
    assert summary == "`stable` was `1.3.2-37`, now `1.4.0-42`."


def test_promoting_an_older_version_rolls_back(two_builds: FakeRegistry) -> None:
    promote(two_builds, "1.4.0-42")

    summary = promote(two_builds, "1.3.2-37")

    assert two_builds.digests()["stable"] == "sha256:old"
    assert summary == "`stable` was `1.4.0-42`, now `1.3.2-37`."


def test_promoting_the_stable_version_changes_nothing(two_builds: FakeRegistry) -> None:
    promote(two_builds, "1.4.0-42")
    two_builds.writes.clear()

    summary = promote(two_builds, "1.4.0-42")

    assert two_builds.writes == []
    assert summary == "`stable` is already `1.4.0-42`. Nothing changed."


@pytest.mark.parametrize("version", ["1.4.0-43", *BAD_VERSIONS])
def test_a_version_that_cannot_be_promoted_leaves_stable(
    two_builds: FakeRegistry, version: str
) -> None:
    promote(two_builds, "1.3.2-37")
    two_builds.writes.clear()

    with pytest.raises(ReleaseError):
        promote(two_builds, version)

    assert two_builds.writes == []
    assert two_builds.digests()["stable"] == "sha256:old"


# --- Amazon ECR and the command line

FOUND = {
    "images": [
        {
            "imageId": {"imageDigest": "sha256:abc", "imageTag": "1.4.0-42"},
            "imageManifest": '{\n   "schemaVersion": 2\n}',
            "imageManifestMediaType": "application/vnd.oci.image.manifest.v1+json",
        }
    ],
    "failures": [],
}
MISSING = {"images": [], "failures": [{"failureCode": "ImageNotFound"}]}
IMAGE = Image(
    "sha256:abc", '{\n   "schemaVersion": 2\n}', "application/vnd.oci.image.manifest.v1+json"
)


class FakeCommands:
    """Answers commands from a list of replies, in order, and records them."""

    def __init__(self) -> None:
        self.replies: list[object] = []
        self.commands: list[list[str]] = []

    def __call__(self, command: Sequence[str]) -> str:
        self.commands.append(list(command))
        return json.dumps(self.replies.pop(0)) if self.replies else "{}"


@pytest.fixture
def commands(monkeypatch: pytest.MonkeyPatch) -> FakeCommands:
    fake = FakeCommands()
    monkeypatch.setattr(image_release, "_run", fake)
    return fake


def test_ecr_finds_an_image(commands: FakeCommands) -> None:
    commands.replies = [FOUND]

    assert EcrRegistry("river-levels/api").find("1.4.0-42") == IMAGE
    assert commands.commands == [
        [
            *("aws", "ecr", "batch-get-image", "--repository-name", "river-levels/api"),
            *("--image-ids", "imageTag=1.4.0-42", "--output", "json"),
        ]
    ]


def test_ecr_reports_a_missing_image_in_a_successful_reply(commands: FakeCommands) -> None:
    commands.replies = [MISSING]

    assert EcrRegistry("river-levels/api").find("1.4.0-42") is None


def test_any_other_ecr_failure_is_an_error(commands: FakeCommands) -> None:
    commands.replies = [{"images": [], "failures": [{"failureCode": "KmsError"}]}]

    with pytest.raises(ReleaseError, match="KmsError"):
        EcrRegistry("river-levels/api").find("1.4.0-42")


def test_ecr_lists_the_tags_of_an_image(commands: FakeCommands) -> None:
    commands.replies = [{"imageDetails": [{"imageTags": ["1.4.0-42", "latest"]}]}]

    assert EcrRegistry("river-levels/api").tags(IMAGE) == ["1.4.0-42", "latest"]


def test_ecr_is_sent_the_manifest_unchanged(commands: FakeCommands) -> None:
    EcrRegistry("river-levels/api").add_tag(IMAGE, "stable")

    command = commands.commands[0]
    assert command[2] == "put-image"
    assert command[command.index("--image-manifest") + 1] == IMAGE.manifest
    assert command[command.index("--image-digest") + 1] == IMAGE.digest


def test_ecr_push_uses_the_registry_address(commands: FakeCommands) -> None:
    EcrRegistry("river-levels/api", "registry.test").push("local:1", "1.4.0-42")

    remote = "registry.test/river-levels/api:1.4.0-42"
    assert commands.commands == [
        ["docker", "tag", "local:1", remote],
        ["docker", "push", "--quiet", remote],
    ]


def test_a_failed_command_stops_the_script() -> None:
    with pytest.raises(ReleaseError, match="failed: ls: "):
        image_release._run(["ls", "/no/such/folder"])


def test_version_command_reads_pyproject(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nversion = "1.4.0"')

    assert main(["version", "--build", "42", "--pyproject", str(pyproject)]) == 0
    assert capsys.readouterr().out == "1.4.0-42\n"


def test_promote_command_writes_the_run_summary(
    commands: FakeCommands, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    commands.replies = [FOUND, MISSING, {}]

    assert main(["promote", "1.4.0-42", "--repository", "river-levels/api"]) == 0
    assert summary.read_text() == "`stable` is now `1.4.0-42`. There was none before.\n"


def test_a_failure_is_one_clear_line_and_no_summary(
    commands: FakeCommands,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    commands.replies = [MISSING]

    assert main(["promote", "1.4.0-42", "--repository", "river-levels/api"]) == 1
    assert capsys.readouterr().err.startswith("Error: There is no image 1.4.0-42.")
    assert not summary.exists()
