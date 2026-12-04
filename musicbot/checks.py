"""Voice-channel checks shared by slash commands and buttons."""

from __future__ import annotations

import discord

from musicbot.audio.player import GuildPlayer
from musicbot.errors import MusicError


def user_voice_channel(interaction: discord.Interaction) -> discord.VoiceChannel:
    member = interaction.user
    voice = member.voice if isinstance(member, discord.Member) else None
    if voice is None or voice.channel is None:
        raise MusicError("Join a voice channel first.")
    channel = voice.channel
    if not isinstance(channel, discord.VoiceChannel):
        raise MusicError("Stage channels aren't supported, use a normal voice channel.")
    return channel


def ensure_listener(interaction: discord.Interaction, player: GuildPlayer) -> None:
    """Only people in the bot's voice channel may control playback."""
    member = interaction.user
    if (
        not isinstance(member, discord.Member)
        or member.voice is None
        or member.voice.channel is None
        or member.voice.channel.id != player.channel.id
    ):
        raise MusicError(f"You need to be in {player.channel.mention} to do that.")


def ensure_can_join(channel: discord.VoiceChannel) -> None:
    permissions = channel.permissions_for(channel.guild.me)
    if not (permissions.view_channel and permissions.connect and permissions.speak):
        raise MusicError(
            f"I need the View Channel, Connect and Speak permissions in {channel.mention}."
        )
