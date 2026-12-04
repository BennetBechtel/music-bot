---
name: write-issue
description: Turn an idea or bug report into a Forgejo issue that an agent with no other context can implement. Use when the user wants to file, write or plan an issue.
---

The issue is the only context the implementer gets. Write it for someone who has read
AGENTS.md but not this conversation.

1. Understand the idea: read the code it touches and the relevant `docs/decisions/`.
   Ask the user about anything the code can't answer (scope, behaviour, trade-offs).
   Don't guess at product decisions.
2. If it's too big for one pull request (more than a day of work, or several independent
   parts), propose splitting it into several issues first.
3. Draft the issue and show it to the user before creating it:

   ```markdown
   ## Goal
   What should be different, and why (the user-visible reason).

   ## Acceptance criteria
   - [ ] Concrete, checkable outcomes. Include error cases.

   ## Context
   - Files: `musicbot/<package>/<module>.py` where the change goes, and an existing example to copy.
   - Constraints: decision records or AGENTS.md rules that apply.
   - Out of scope: what not to do.

   ## Verify
   Tests to add, and anything that needs a manual check in Discord.
   ```

4. After the user approves: `tea issues create --title "<imperative title>" --description "<body>"`.
   Reply with the issue number and link.
