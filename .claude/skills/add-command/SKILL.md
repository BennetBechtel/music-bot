---
name: add-command
description: Add or change a slash command in the Discord music bot. Use when a task asks for a new /command or new options on an existing one.
---

1. Add the command to the `Music` cog in `musicbot/cogs/music.py`, next to related commands.
   Copy an existing one of the same kind: `/pause` for a simple playback control, `/move`
   for one with arguments, `/queue` for one with buttons.
2. Playback controls call `ensure_listener` (`musicbot/checks.py`); commands that join call
   `user_voice_channel` and `ensure_can_join`. Errors for the user: `raise MusicError(...)`,
   which `cog_app_command_error` turns into a reply.
3. Logic that isn't Discord glue goes in `audio/` (queue, player) or `sources/`, where it
   can be tested without Discord. Embeds go in `ui/embeds.py`, buttons in `ui/views.py`.
4. `/help` lists commands automatically from the description and parameters; keep the
   description short. `tests/test_help.py` checks every command appears.
5. Tests: unit-test the new logic (`tests/test_queue.py`, `tests/test_player.py` show the style).
6. Add the command to the README "Commands" table (`tests/test_docs.py` checks this).
7. Run the `check` skill.
