---
name: issue-loop
description: Take a Forgejo issue through the whole loop with subagents (implement, review, fix) until the pull request is green and approved, then hand it to the user to merge.
disable-model-invocation: true
argument-hint: <issue number>
---

You coordinate; subagents do the work. Keep your own context small: pass issue and pull
request numbers, not code.

1. Read the issue (`tea issues <N>`). If it lacks acceptance criteria, stop and suggest
   the `write-issue` skill instead.
2. Start the `implementer` agent with `isolation: "worktree"`: "Work on issue #<N>."
   It returns the branch and pull request number.
3. Verify yourself, don't trust the report: in the worktree, run `scripts/check.sh`, and
   confirm the pull request exists (`tea pulls <PR>`).
4. Start the `reviewer` agent: "Review pull request #<PR> for issue #<N>."
5. If it requested changes, start the `implementer` again on the same branch and worktree:
   "Fix the review findings on pull request #<PR>." Then review again. At most 2 rounds;
   after that, stop and summarise the disagreement for the user.
6. Wait for CI on the pull request. If it fails, give the failure to the implementer
   (counts as a round).
7. Finish with: pull request link, what changed, review outcome, CI status, and anything
   needing a manual check in Discord. Never merge; the user does.
