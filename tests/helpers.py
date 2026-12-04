from typing import Any, cast

from discord.ext import commands

from musicbot.audio.manager import PlayerManager
from musicbot.audio.track import Track
from musicbot.cogs.music import Music
from musicbot.sources.resolver import Resolver
from musicbot.sources.youtube import YouTubeClient


def make_track(name: str, duration: int | None = 100, *, is_live: bool = False) -> Track:
    url = f"https://www.youtube.com/watch?v={name}"
    return Track(title=name, requester_id=1, link=url, duration=duration, url=url, is_live=is_live)


def make_cog() -> Music:
    """The music cog with no dependencies, for inspecting its commands."""
    none: Any = None
    return Music(
        cast(commands.Bot, none),
        cast(PlayerManager, none),
        cast(Resolver, none),
        cast(YouTubeClient, none),
    )
