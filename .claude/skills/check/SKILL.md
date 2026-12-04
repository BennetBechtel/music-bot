---
name: check
description: Run the full project check (ruff format, ruff lint, mypy strict, pytest) in the Python 3.13 container, then fix what fails. Use before calling any change done.
---

1. Run `scripts/check.sh`.
2. If it fails, run `scripts/check.sh --fix` (formatting and safe lint fixes), then fix the
   remaining lint, mypy and test failures by hand. Re-run until it passes.
3. A failure in `tests/test_docs.py` means the docs drifted: update the doc it names
   (see "Keeping docs current" in AGENTS.md), don't loosen the test.
4. Fix the cause, not the symptom: no `# type: ignore`, `# noqa` or skipped tests unless the
   reason is written next to it and is outside our code (like the pytest filterwarnings entry
   in `pyproject.toml`).
5. Report what failed and what you changed. If something still fails, say so with the output.
