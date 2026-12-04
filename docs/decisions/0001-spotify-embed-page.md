# 0001: Read Spotify through the public embed page

Status: Accepted (2026-12-04)

## Context
Since February 2026, Spotify's Web API only lets Development Mode (hobby) apps read
playlists owned by the logged-in user. Shared playlists from other people would not work.

## Decision
Fetch the public embed page (`open.spotify.com/embed/...`) and parse the track list out of
it (`musicbot/sources/spotify.py`). No Spotify account or keys. Each Spotify track is
matched to YouTube (`artist - title`, closest duration among the top 5) just before it plays.

## Consequences
- At most 100 tracks per playlist; the bot tells the user when it hits that limit.
- The page is not an API and can change. Tests run against saved pages in
  `tests/fixtures/spotify_*.html`; when links break, save a fresh page there and fix the parser.
- Revisit if Spotify opens the Web API to hobby apps again.
