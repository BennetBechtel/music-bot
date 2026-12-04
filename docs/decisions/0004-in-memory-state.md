# 0004: Keep all state in memory

Status: Accepted (2026-12-04)

## Context
The bot runs as one container on one host for a few servers. Queues are short-lived.

## Decision
Queues, players and per-server volume/loop settings live in memory only (`musicbot/audio/manager.py`). No database.

## Consequences
- A restart or deploy empties every queue. Acceptable for now.
- Persistence (e.g. saved playlists) would be a new decision record first, not a drive-by addition.
