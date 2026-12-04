# Releasing

Releases are automatic; deploying is not. Every pull request carries one release label, and
every merge to master releases whatever is due.

## Labels

Each pull request has exactly one of these labels. CI fails without it. The implementer
sets it when opening the pull request, the reviewer checks it, and merging approves it.

| Label | When | Examples |
| --- | --- | --- |
| `release:major` | Whoever runs or uses the bot has to change something | Env var renamed or removed, slash command removed or renamed, a command's behaviour changes in a way that breaks how people use it |
| `release:minor` | Something new, nothing breaks | New command or option, new env var with a default, a noticeable new behaviour |
| `release:patch` | Fixes and internals the bot ships with | Bug fix, dependency bump, performance, refactor of code in `musicbot/` |
| `release:none` | Nothing in the image changes | Docs, tests, CI, agent setup (`.claude/`, AGENTS.md) |

When in doubt between two, take the higher one. The bot is at 0.x, but the rules apply as if
it were 1.0: a breaking change is major.

## What happens on merge

`.forgejo/workflows/release.yml` runs `scripts/release.py next-tag`:

1. Find the last `vX.Y.Z` tag and the commits on master since then. Each one is a
   squash-merged pull request.
2. Take the highest label among those pull requests. A commit without a pull request counts
   as a patch; an unlabelled pull request fails the run.
3. If it is `none`, stop. Otherwise create the next tag on the merge commit and build and push
   the image `git.<domain>/bennet/music-bot:<tag>`.

Because it looks at everything since the last tag, a failed run is caught up by the next merge.

Secrets: `REGISTRY_TOKEN` (write:package) pushes the image. Tags are created with the
workflow's own token; if that is refused, add a `RELEASE_TOKEN` secret (an access token with
write:repository) and the workflow uses it instead.

To release by hand (for example to re-release after a failed build), push a tag:
`git tag vX.Y.Z && git push origin vX.Y.Z`. Agents may not do this.

## Deploying (manual)

In the fleet repo:

1. Once: `sops secrets/bravo.yaml` → `apps: musicbot: discord-token: '<token>'`
2. Set the new tag in `hosts/bravo/configuration.nix` (`fleet.services.apps.containers.musicbot`)
   and run `colmena apply --on bravo`.
3. Watch `journalctl -u podman-app-musicbot -f` on bravo and check `GET /health`.

To roll back, set the previous tag and apply again. State is in memory only, so nothing
needs migrating either way.
