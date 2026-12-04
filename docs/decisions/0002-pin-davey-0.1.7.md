# 0002: Pin davey to 0.1.7

Status: Accepted (2026-12-04)

## Context
davey implements DAVE, Discord's voice end-to-end encryption. davey 0.2 changed how keys
are rotated and discord.py 2.7.1 doesn't handle it: the bot appears to speak, but
listeners hear silence. No error is logged, so tests and the health check don't catch it.

## Decision
Pin `davey==0.1.7` in `requirements.txt` (commit 89a8b30).

## Consequences
- Don't bump davey on its own, and don't let a dependency update bump it.
- Revisit when a discord.py release supports davey 0.2. Verify by actually listening in a
  voice channel, not by tests.
