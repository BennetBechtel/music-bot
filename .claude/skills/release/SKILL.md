---
name: release
description: Release a new version of the bot (tag, image build, deploy to bravo). Use only when the user asks to release or deploy.
disable-model-invocation: true
---

1. Make sure `origin/master` has everything to release (merged pull requests) and its CI is green.
2. Find the last tag (`git tag --sort=-v:refname | head -1`) and propose the next version.
   Summarize the commits since then. **Ask the user to confirm the version before tagging.**
3. The user tags and pushes: `git tag vX.Y.Z && git push origin vX.Y.Z` (tagging is denied to
   the agent in `.claude/settings.json` on purpose). The Forgejo workflow
   `.forgejo/workflows/release.yml` builds and pushes the image.
4. Deploy is in the separate fleet repo (see README "Release"): bump the tag in
   `hosts/bravo/configuration.nix`, then `colmena apply --on bravo`. Give the user these
   steps; don't run them.
5. Afterwards: `journalctl -u podman-app-musicbot -f` on bravo, and check `/health`.
