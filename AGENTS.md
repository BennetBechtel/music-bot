# AGENTS.md

Discord music bot: discord.py, yt-dlp, Spotify via its public embed page. Python 3.13.
This file is a map. Details live in the files it points to; keep it short.

## Where things are

- Architecture, commands, config, limitations, release: [README.md](README.md)
- Why things are the way they are: [docs/decisions/](docs/decisions/). Read the relevant one
  before changing dependencies, sources or URL handling.
- Open work and bugs: issues on the Forgejo repo (`bennet/music-bot`, the `origin` remote).
  If a task names an issue, read it first.
- Plans for bigger features: [docs/plans/](docs/plans/)
- Saved pages that scraping tests run against: [tests/fixtures/](tests/fixtures/)
- Repeatable workflows: [.claude/skills/](.claude/skills/) (`check`, `add-command`,
  `write-issue`, `work-issue`, `review-pr`, `issue-loop`); subagents in [.claude/agents/](.claude/agents/)

## How work flows

Issue (`write-issue`) → branch and pull request (`work-issue`) → independent review
(`review-pr`) → the user merges. `issue-loop` runs the middle with subagents. Forgejo access
is through `tea`, logged in as the `claude` account. Master is protected: changes land only
through pull requests with green CI, and only the user merges.

- The pull request is squash-merged; its description becomes the commit message on master.
  Write it as one: what changed and why, `Closes #N`.
- Decision records cite pull requests (`!12`), not branch commits, which squashing rewrites.
- Every pull request gets exactly one `release:*` label; merging releases automatically.
  Which label: [docs/releasing.md](docs/releasing.md). Agents never tag or deploy.

## Done means

`scripts/check.sh` passes (format, lint, mypy strict, pytest in the Python 3.13 container;
`--fix` applies formatting and import fixes first). CI runs the same on every push. Don't call a
change done until it passes. Bug fixes come with a test that failed before.

## Keeping docs current

Docs are part of every change, in the same commit. Nobody will ask you to update them.
`tests/test_docs.py` fails on the drift it can detect; the rest is on you.

| When you change | Update |
| --- | --- |
| A slash command (add, remove, rename, options) | README "Commands" table (tested) |
| An env var or its default | README "Configuration" table (tested) |
| A module (add, move, rename) | README "How it works" tree (tested) |
| Behaviour a user or operator would notice, a limit, a workaround | README "How it works" / "Limitations" |
| A dependency pin, a source, URL handling | The matching record in `docs/decisions/`; reversing one = new record |
| A non-obvious choice someone might later "fix" | New record in `docs/decisions/` |
| How the project is built, checked or released | README "Development"/"Release", `docs/releasing.md`, the matching skill, CI |
| A convention, or something the user had to correct you on | This file |
| A file that docs point to (move, delete) | The links (tested) |

Remove docs that are no longer true rather than adding caveats. A Claude Code Stop hook
(`.claude/hooks/stop.py`) runs the check and asks about docs when code changed without them.

## Rules the tooling doesn't enforce

- Errors meant for the user: raise `MusicError` (`musicbot/errors.py`); anything else is a bug.
- yt-dlp is blocking: call it only through `asyncio.to_thread` (see `sources/youtube.py`).
- Slash commands only, no prefix commands, no privileged intents.
- Don't bump `davey` ([0002](docs/decisions/0002-pin-davey-0.1.7.md)).
- Don't widen the URL allowlist ([0003](docs/decisions/0003-url-allowlist.md)).
- Don't switch Spotify to the Web API ([0001](docs/decisions/0001-spotify-embed-page.md)).
- Never read or print `DISCORD_TOKEN` or `.env` files.
