# musicbot

Discord music bot: plays songs from YouTube by name or link, YouTube playlists, and
Spotify tracks, albums and playlists, with a per-server queue. Slash commands only.

## Commands

| Command | What it does |
| --- | --- |
| `/play <query>` | Song name (YouTube search), YouTube video/playlist link, or Spotify track/album/playlist link (`open.spotify.com`, `spotify:` URI, `spotify.link`). Joins your voice channel. |
| `/playnext <query>` | Same, but puts it at the front of the queue |
| `/search <query>` | Pick one of the top 5 YouTube results |
| `/pause` `/resume` `/skip` `/stop` | `/stop` clears the queue and stays in the channel |
| `/skipto <pos>` `/seek <1:30>` `/volume [0-150]` `/loop off\|track\|queue` | |
| `/nowplaying` `/queue [page]` | With buttons (pause, skip, stop, loop, queue / page through) |
| `/remove <pos>` `/move <from> <to>` `/shuffle` `/clear` | Queue editing |
| `/join` `/leave` `/help` | `/help` lists all commands (only visible to you) |

Only people in the bot's voice channel can control playback. The bot leaves after
`IDLE_TIMEOUT` seconds with nothing to play or nobody listening.

## How it works

```
musicbot/
  __main__.py      entry point, signal handling        config.py   env vars -> Settings
  bot.py           intents, wiring, command sync        health.py   GET /health
  diagnostics.py   logs event-loop stalls and late button clicks
  checks.py        voice-channel permission checks      errors.py   MusicError (user-facing)
  audio/           track.py (Track, Stream), queue.py (TrackQueue, loop modes),
                   player.py (GuildPlayer: one playback task per server), manager.py,
                   prebuffer.py (buffers the start of upcoming tracks in memory)
  sources/         resolver.py (input -> tracks), youtube.py (yt-dlp), spotify.py
  cogs/music.py    slash commands and voice events
  ui/              embeds.py, views.py (buttons/selects), notifier.py (channel
                   messages), format.py (text formatting)
```

- **YouTube** goes through yt-dlp, in worker threads. yt-dlp needs Deno for YouTube's
  JavaScript challenges (included in the image). Stream URLs only become valid a few
  seconds after extraction (`available_at`), so the player resolves the **next** track
  while the current one plays.
- **Spotify** tracks are matched to YouTube (`artist - title`, closest duration among the
  top 5 results) just before they play. Since February 2026, Spotify's Web API only lets
  hobby (Development Mode) apps read playlists the logged-in user owns. The bot reads the
  public embed page instead, so it needs no Spotify account or keys.
- Only YouTube and Spotify URLs are accepted. Other URLs are rejected rather than handed
  to yt-dlp, which could otherwise be made to fetch arbitrary LAN addresses.
- The "Now playing" message is edited when its progress knob moves one cell (every 5-15 s,
  to stay well under Discord's edit rate limit) and right after a pause, seek, volume or
  loop change.
- When buttons feel slow, check the logs: `Event loop was blocked for N s` means the bot
  itself was stuck; `Interaction … reached the bot N s after the click` without such a line
  points at Discord or the network (or a wrong clock on the host).
- State lives in memory only. A restart empties the queues.

## Limitations

- Spotify's embed page lists at most **100 tracks** of a playlist; the bot says so when a
  playlist hits that limit. The page is not an official API and may change; if Spotify
  links stop working, `musicbot/sources/spotify.py` and its fixtures are the place to look.
- `spotify.link` short links are followed through Spotify's redirects only. This was
  checked against Spotify's redirect behaviour, not with a real shared link.
- YouTube changes often. When playback breaks, bump `yt-dlp` in `requirements.txt` first.

## Discord setup

1. <https://discord.com/developers/applications> → New Application → **Bot** → Reset
   Token. No privileged intents needed.
2. Invite (replace `APP_ID`), with View Channel, Send Messages, Embed Links, Connect, Speak:
   `https://discord.com/oauth2/authorize?client_id=APP_ID&scope=bot+applications.commands&permissions=3165184`

## Configuration

| Variable | Default | |
| --- | --- | --- |
| `DISCORD_TOKEN` | required | Bot token |
| `DEV_GUILD_ID` | unset | Sync commands to this server only (instant); unset = global |
| `PORT` | `8090` | Health check (`GET /health`: 200 connected, 503 not) |
| `IDLE_TIMEOUT` | `300` | Seconds before leaving when idle or alone |
| `DEFAULT_VOLUME` | `50` | Percent, 0-150 |
| `MAX_QUEUE` | `500` | Tracks per server |
| `MAX_PLAYLIST` | `200` | Tracks loaded from one playlist |
| `PREFETCH_COUNT` | `3` | Upcoming tracks resolved and partly downloaded ahead of time (0 turns it off) |
| `LOG_LEVEL` | `INFO` | |

## Development

Tests, lint and types run in a Python 3.13 container (the image's version), same as CI:

```bash
scripts/check.sh        # add --fix to apply formatting and import fixes first
```

`tests/test_docs.py` checks that this README matches the code (commands, settings, modules,
links). Working with an agent: see [AGENTS.md](AGENTS.md).

Run locally:

```bash
podman build -t musicbot .
podman run --rm -e DISCORD_TOKEN=... -e DEV_GUILD_ID=... -p 8090:8090 musicbot
curl localhost:8090/health
```

## Release

Automatic: every pull request has a `release:major|minor|patch|none` label, and merging to
master creates the next version tag and builds the image. Deploying to bravo stays manual
(`colmena apply`). Rules, secrets and deploy steps: [docs/releasing.md](docs/releasing.md).

Logs: `journalctl -u podman-app-musicbot -f` on bravo.
