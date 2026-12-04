from discord import app_commands

from musicbot.ui import embeds
from tests.helpers import make_cog


def test_help_lists_every_command_with_usage() -> None:
    cog = make_cog()
    names = [command.name for command in cog.get_app_commands()]
    embed = embeds.help_page(
        command for command in cog.walk_app_commands() if isinstance(command, app_commands.Command)
    )
    description = embed.description or ""

    for name in names:
        assert f"`/{name}" in description
    assert "help" in names
    assert "`/move <source> <destination>` " in description
    assert "`/volume [level]` " in description
    assert "`/pause` Pause playback" in description
    assert len(description) <= 4096  # Discord's embed description limit
