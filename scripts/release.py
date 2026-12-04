"""Release versions from the release:* labels of pull requests. Rules: docs/releasing.md.

    release.py check-label   in CI on a pull request: exactly one release:* label?
    release.py next-tag      in CI on master: create the next tag, if anything is to release

Standard library only: it runs in CI before any dependencies are installed.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Iterable, Mapping
from typing import Any

LABEL_PREFIX = "release:"
LEVELS = ("none", "patch", "minor", "major")  # ordered: the highest one wins
_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


class ReleaseError(Exception):
    """Something a person has to fix, such as a missing label."""


def level_from_labels(labels: Iterable[str]) -> str:
    """The release level of one pull request: exactly one release:* label."""
    levels = [
        label.removeprefix(LABEL_PREFIX) for label in labels if label.startswith(LABEL_PREFIX)
    ]
    if len(levels) != 1:
        found = ", ".join(LABEL_PREFIX + level for level in levels) or "none"
        raise ReleaseError(
            f"A pull request needs exactly one of {', '.join(LABEL_PREFIX + n for n in LEVELS)} "
            f"(found: {found}). See docs/releasing.md."
        )
    level = levels[0]
    if level not in LEVELS:
        raise ReleaseError(f"Unknown release label {LABEL_PREFIX}{level}. See docs/releasing.md.")
    return level


def highest(levels: Iterable[str]) -> str:
    return max(levels, key=LEVELS.index, default="none")


def latest_tag(tags: Iterable[str]) -> str | None:
    versions = [tag for tag in tags if _TAG.match(tag)]
    return max(versions, key=_parse, default=None)


def bump(tag: str | None, level: str) -> str:
    major, minor, patch = _parse(tag) if tag else (0, 0, 0)
    if level == "major":
        return f"v{major + 1}.0.0"
    if level == "minor":
        return f"v{major}.{minor + 1}.0"
    if level == "patch":
        return f"v{major}.{minor}.{patch + 1}"
    raise ValueError(f"nothing to release for level {level!r}")


def release_level(commits: Iterable[str], labels_by_commit: Mapping[str, list[str]]) -> str:
    """The level for commits on master since the last tag.

    Each commit is a squash-merged pull request. A commit without one (which branch
    protection should prevent) counts as a patch, so nothing ships silently.
    """
    levels = []
    for commit in commits:
        labels = labels_by_commit.get(commit)
        if labels is None:
            print(f"warning: {commit[:10]} has no pull request, counting it as a patch")
            levels.append("patch")
        else:
            levels.append(level_from_labels(labels))
    return highest(levels)


def _parse(tag: str) -> tuple[int, int, int]:
    match = _TAG.match(tag)
    if not match:
        raise ValueError(f"not a version tag: {tag!r}")
    return int(match[1]), int(match[2]), int(match[3])


# --- CI glue -------------------------------------------------------------------------------


def _api(path: str, data: dict[str, Any] | None = None) -> Any:
    url = f"{os.environ['GITHUB_SERVER_URL']}/api/v1/repos/{os.environ['GITHUB_REPOSITORY']}{path}"
    request = urllib.request.Request(
        url,
        data=json.dumps(data).encode() if data is not None else None,
        headers={
            "Authorization": f"token {os.environ['TOKEN']}",
            "Content-Type": "application/json",
        },
        method="POST" if data is not None else "GET",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def _git(*args: str) -> list[str]:
    output = subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout
    return output.split()


def _merged_pull_labels() -> dict[str, list[str]]:
    """Labels of recently merged pull requests, by their commit on master."""
    labels: dict[str, list[str]] = {}
    for page in range(1, 6):
        pulls = _api(f"/pulls?state=closed&sort=recentupdate&limit=50&page={page}")
        for pull in pulls:
            if pull.get("merged") and pull.get("merge_commit_sha"):
                labels[pull["merge_commit_sha"]] = [label["name"] for label in pull["labels"]]
        if len(pulls) < 50:
            break
    return labels


def check_label() -> None:
    with open(os.environ["GITHUB_EVENT_PATH"]) as file:
        event = json.load(file)
    labels = [label["name"] for label in event["pull_request"].get("labels") or []]
    print(f"release level: {level_from_labels(labels)}")


def next_tag() -> None:
    sha = os.environ["GITHUB_SHA"]
    last = latest_tag(_git("tag", "--list", "v*"))
    commits = _git("rev-list", f"{last}..{sha}" if last else sha)
    level = release_level(commits, _merged_pull_labels())
    print(f"last tag: {last or 'none'}, {len(commits)} commit(s) since, release level: {level}")
    if level == "none":
        return
    tag = bump(last, level)
    try:
        _api("/tags", {"tag_name": tag, "target": sha, "message": f"Release {tag}"})
    except urllib.error.HTTPError as error:
        raise ReleaseError(
            f"Creating tag {tag} failed ({error.code} {error.reason}). If the workflow token may "
            "not create tags, add a repo secret RELEASE_TOKEN (see docs/releasing.md)."
        ) from error
    print(f"created {tag}")
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write(f"tag={tag}\n")


def main(argv: list[str]) -> int:
    commands = {"check-label": check_label, "next-tag": next_tag}
    if len(argv) != 2 or argv[1] not in commands:
        print(__doc__)
        return 2
    try:
        commands[argv[1]]()
    except ReleaseError as error:
        print(f"error: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
