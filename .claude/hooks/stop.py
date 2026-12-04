"""Claude Code Stop hook: Claude can't end a turn with the repo in a bad state.

1. If the working tree changed since the last passing check, run scripts/check.sh.
   If it fails, Claude has to keep going and fix it.
2. If code changed but no docs did, Claude has to check the docs first
   (AGENTS.md, "Keeping docs current"), or say why none need to change.

State lives in .git/claude-*: unchanged trees aren't checked or asked about twice.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CODE = ("musicbot/", "requirements", "pyproject.toml", "Dockerfile", ".forgejo/", "scripts/")
DOCS = ("README.md", "AGENTS.md", "docs/", ".claude/skills/")


def git(*args: str, env: dict[str, str] | None = None) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, env=env, capture_output=True, text=True, check=True
    ).stdout.strip()


def working_tree_id() -> str:
    """A hash of the whole working tree (tracked and untracked, minus ignored files)."""
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
        git("read-tree", "HEAD", env=env)
        git("add", "-A", env=env)
        return git("write-tree", env=env)


def changed_paths() -> list[str]:
    """Paths that differ from HEAD: modified, added, deleted and untracked."""
    changed = git("diff", "--name-only", "HEAD").splitlines()
    untracked = git("ls-files", "--others", "--exclude-standard").splitlines()
    return changed + untracked


def block(reason: str) -> None:
    print(json.dumps({"decision": "block", "reason": reason}))
    sys.exit(0)


def main() -> None:
    event = json.load(sys.stdin)
    retrying = bool(event.get("stop_hook_active"))
    state_dir = Path(git("rev-parse", "--absolute-git-dir"))
    passed_file = state_dir / "claude-check-passed"
    failed_file = state_dir / "claude-check-failed"
    reminded_file = state_dir / "claude-docs-reminded"

    tree = working_tree_id()
    passed = passed_file.read_text() if passed_file.exists() else ""
    failed = failed_file.read_text() if failed_file.exists() else ""

    if tree != passed and not (retrying and tree == failed):
        result = subprocess.run(
            [str(ROOT / "scripts" / "check.sh")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            failed_file.write_text(tree)
            output = (result.stdout + result.stderr).strip().splitlines()
            block(
                "scripts/check.sh fails, so the change isn't done. Fix it "
                "(`scripts/check.sh --fix` handles formatting and imports), or tell the user "
                "why you can't. Last lines:\n" + "\n".join(output[-40:])
            )
        passed_file.write_text(tree)

    # Ask about docs once per state of the tree, so "no docs needed" ends the turn.
    reminded = reminded_file.read_text() if reminded_file.exists() else ""
    paths = changed_paths()
    code = [path for path in paths if path.startswith(CODE)]
    if tree != reminded and code and not any(path.startswith(DOCS) for path in paths):
        reminded_file.write_text(tree)
        block(
            "Code changed but no docs did: "
            + ", ".join(code[:10])
            + ". Go through 'Keeping docs current' in AGENTS.md and update what's affected. "
            "If nothing needs to change, say so in one sentence and stop."
        )


if __name__ == "__main__":
    main()
