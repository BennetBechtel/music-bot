import pytest

from scripts.release import (
    ReleaseError,
    bump,
    highest,
    latest_tag,
    level_from_labels,
    release_level,
)


@pytest.mark.parametrize(
    ("tag", "level", "expected"),
    [
        ("v0.1.1", "patch", "v0.1.2"),
        ("v0.1.1", "minor", "v0.2.0"),
        ("v0.1.1", "major", "v1.0.0"),
        ("v1.9.9", "minor", "v1.10.0"),
        (None, "patch", "v0.0.1"),
    ],
)
def test_bump(tag: str | None, level: str, expected: str) -> None:
    assert bump(tag, level) == expected


def test_bump_refuses_none() -> None:
    with pytest.raises(ValueError, match="nothing to release"):
        bump("v0.1.1", "none")


def test_latest_tag_compares_numbers_and_ignores_other_tags() -> None:
    assert latest_tag(["v0.9.0", "v0.10.0", "v0.2.0", "test", "v1.0.0-rc1"]) == "v0.10.0"
    assert latest_tag([]) is None


def test_level_from_labels_needs_exactly_one() -> None:
    assert level_from_labels(["bug", "release:minor"]) == "minor"
    with pytest.raises(ReleaseError, match="found: none"):
        level_from_labels(["bug"])
    with pytest.raises(ReleaseError, match="found: release:patch, release:minor"):
        level_from_labels(["release:patch", "release:minor"])
    with pytest.raises(ReleaseError, match="Unknown"):
        level_from_labels(["release:huge"])


def test_highest_level_wins() -> None:
    assert highest(["patch", "none", "minor", "patch"]) == "minor"
    assert highest(["none"]) == "none"
    assert highest([]) == "none"


def test_release_level_over_merged_pull_requests() -> None:
    labels = {"a": ["release:none"], "b": ["release:patch"], "c": ["release:minor"]}
    assert release_level(["a", "b"], labels) == "patch"
    assert release_level(["a", "b", "c"], labels) == "minor"
    assert release_level(["a"], labels) == "none"


def test_commit_without_pull_request_counts_as_patch() -> None:
    assert release_level(["a", "unknown"], {"a": ["release:none"]}) == "patch"


def test_unlabelled_pull_request_fails_the_release() -> None:
    with pytest.raises(ReleaseError):
        release_level(["a"], {"a": []})
