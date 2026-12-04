---
name: work-issue
description: Implement a Forgejo issue end to end, from branch to open pull request. Use when asked to work on, fix or implement issue #N.
---

1. Read the issue and its comments: `tea issues <N> --comments`. If it's unclear or
   conflicts with AGENTS.md or a decision record, comment on the issue with the question
   (`tea comment <N> "..."`) and stop instead of guessing.
2. Start from current master: `git fetch origin && git switch -c <N>-<short-slug> origin/master`.
3. Implement. Follow AGENTS.md, copy the patterns of nearby code, add tests for every
   acceptance criterion, and update docs per "Keeping docs current".
4. Run `scripts/check.sh` until it passes (`--fix` first for formatting).
5. Commit with a message that says what and why. Small follow-up commits are fine: the
   pull request is squashed.
6. `git push -u origin <branch>`, then open the pull request:

   ```
   tea pulls create --base master --head <branch> --title "<title>" --description "<body>" \
     --labels release:<level>
   ```

   Pick exactly one release label with `docs/releasing.md`; merging releases it automatically.

   The description becomes the squash commit message on master, so write it as one:

   ```markdown
   <What changed and why, 1-3 short paragraphs.>

   Closes #<N>

   Release: <level>, because <one line>.

   ## Verification
   - scripts/check.sh passes; tests added: ...
   - Needs a manual check in Discord: <what, or "no">
   ```

7. Report the pull request number. Never merge it.

When fixing review findings: read them with `tea pulls <PR> --comments`, fix on the same
branch, re-run the check, push, and reply with `tea comment <PR> "..."` saying what changed
for each finding (or why you disagree).
