# 0003: Only accept YouTube and Spotify URLs

Status: Accepted (2026-12-04)

## Context
yt-dlp accepts almost any URL and will fetch it. Anyone on the server could have made the
bot request arbitrary addresses, including the LAN it runs on (SSRF).

## Decision
`musicbot/sources/resolver.py` classifies input: YouTube hosts (`_YOUTUBE_HOSTS`,
`youtu.be`), Spotify links/URIs/short links, or plain text (YouTube search). Any other URL
is rejected before it reaches yt-dlp. YouTube URLs are rebuilt from the extracted ID
rather than passed through.

## Consequences
- Supporting a new site means adding it deliberately, with tests in `tests/test_resolver.py`.
- Don't "simplify" this by passing URLs straight to yt-dlp.
