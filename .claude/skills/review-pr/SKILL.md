---
name: review-pr
description: Review a Forgejo pull request against its issue and AGENTS.md, and post the findings on the pull request. Use when asked to review PR #N.
---

You only read and comment. Don't edit files, push, or merge.

1. Gather context: `tea pulls <PR> --comments`, the linked issue (`tea issues <N> --comments`),
   AGENTS.md, and the decision records the change touches.
2. Get the diff: `git fetch origin && git diff origin/master...origin/<branch>`.
   Read the changed files in full where the diff alone isn't enough.
3. Check, in this order:
   - Does it meet every acceptance criterion of the issue? Anything out of scope?
   - Bugs: wrong behaviour, unhandled errors, races (the player is async), Discord limits
     (embed sizes, interaction response within 3 s).
   - AGENTS.md rules and decision records.
   - Tests: do they test the acceptance criteria, and would they fail without the change?
   - Docs: updated per "Keeping docs current"? Anything now untrue?
   - Release label: exactly one, and the right one per `docs/releasing.md`? A wrong label
     ships the wrong version, so treat it as a finding.
4. Report only real problems, each with file:line, what goes wrong, and a concrete
   scenario. No style nits that ruff doesn't flag. Say "none" if there are none.
5. Post it:
   - Problems found: `tea pulls reject <PR> "<findings>"` (requests changes).
   - None: `tea pulls approve <PR> "<one-line summary of what you checked>"`.
