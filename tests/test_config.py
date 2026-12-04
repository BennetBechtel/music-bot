import pytest

from musicbot.config import ConfigError, Settings


def test_defaults() -> None:
    settings = Settings.from_env({"DISCORD_TOKEN": "abc"})
    assert settings == Settings(discord_token="abc")
    assert settings.port == 8090
    assert settings.dev_guild_id is None


def test_all_values() -> None:
    settings = Settings.from_env(
        {
            "DISCORD_TOKEN": " abc ",
            "DEV_GUILD_ID": "123456789012345678",
            "PORT": "9000",
            "IDLE_TIMEOUT": "60",
            "DEFAULT_VOLUME": "80",
            "MAX_QUEUE": "100",
            "MAX_PLAYLIST": "50",
            "LOG_LEVEL": "debug",
            "PREFETCH_COUNT": "0",
        }
    )
    assert settings == Settings("abc", 123456789012345678, 9000, 60, 80, 100, 50, "DEBUG", 0)


def test_empty_optional_values_use_defaults() -> None:
    settings = Settings.from_env({"DISCORD_TOKEN": "abc", "DEV_GUILD_ID": "", "PORT": " "})
    assert settings.dev_guild_id is None
    assert settings.port == 8090


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({}, "DISCORD_TOKEN"),
        ({"DISCORD_TOKEN": "  "}, "DISCORD_TOKEN"),
        ({"DISCORD_TOKEN": "a", "PORT": "http"}, "PORT must be an integer"),
        ({"DISCORD_TOKEN": "a", "PORT": "0"}, "PORT must be between"),
        ({"DISCORD_TOKEN": "a", "DEFAULT_VOLUME": "151"}, "DEFAULT_VOLUME"),
        ({"DISCORD_TOKEN": "a", "DEV_GUILD_ID": "x"}, "DEV_GUILD_ID"),
        ({"DISCORD_TOKEN": "a", "LOG_LEVEL": "LOUD"}, "LOG_LEVEL"),
        ({"DISCORD_TOKEN": "a", "PREFETCH_COUNT": "11"}, "PREFETCH_COUNT"),
    ],
)
def test_invalid(env: dict[str, str], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        Settings.from_env(env)
