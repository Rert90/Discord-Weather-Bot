"""The Discord bot: wiring of config, database, weather client and cogs."""

from __future__ import annotations

import logging
import sys

import discord
from discord import app_commands
from discord.ext import commands

from . import formatting as fmt
from .config import Config, ConfigError
from .database import Database
from .weather_api import WeatherAPIClient

log = logging.getLogger("weather_bot")

EXTENSIONS = (
    "weather_bot.cogs.weather",
    "weather_bot.cogs.preferences",
    "weather_bot.cogs.notifications",
)


class WeatherTree(app_commands.CommandTree):
    """Command tree with a global, user-friendly error handler."""

    async def on_error(self, interaction: discord.Interaction,
                       error: app_commands.AppCommandError) -> None:
        if isinstance(error, app_commands.CommandOnCooldown):
            message = f"Slow down! Try again in {error.retry_after:.0f}s."
        elif isinstance(error, app_commands.CheckFailure):
            message = "You can't use this command here."
        else:
            original = getattr(error, "original", error)
            log.error("Unhandled error in /%s", getattr(interaction.command, "name", "?"),
                      exc_info=original)
            message = "An unexpected error occurred. Please try again later."

        embed = fmt.error_embed(message)
        try:
            if interaction.response.is_done():
                await interaction.followup.send(embed=embed, ephemeral=True)
            else:
                await interaction.response.send_message(embed=embed, ephemeral=True)
        except discord.HTTPException:
            pass


class WeatherBot(commands.Bot):
    def __init__(self, config: Config) -> None:
        intents = discord.Intents.default()  # no privileged intents needed
        super().__init__(command_prefix=commands.when_mentioned, intents=intents,
                         tree_cls=WeatherTree, help_command=None)
        self.config = config
        self.db = Database(config.database_path)
        self.weather = WeatherAPIClient(config.weather_api_key, cache_ttl=config.cache_ttl)

    async def setup_hook(self) -> None:
        for ext in EXTENSIONS:
            await self.load_extension(ext)

        if self.config.guild_id:
            # Guild commands appear instantly: handy while developing
            guild = discord.Object(id=self.config.guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("Synced %d commands to guild %s", len(synced), self.config.guild_id)
        else:
            synced = await self.tree.sync()
            log.info("Synced %d global commands (may take a while to show up)", len(synced))

    async def on_ready(self) -> None:
        log.info("Logged in as %s (id %s) in %d server(s)", self.user,
                 getattr(self.user, "id", "?"), len(self.guilds))
        await self.change_presence(activity=discord.Activity(
            type=discord.ActivityType.watching, name="the sky · /help"))

    async def close(self) -> None:
        await self.weather.close()
        self.db.close()
        await super().close()


def setup_logging(level: str, log_file: str | None) -> None:
    # Windows consoles default to cp1252, which can't print emoji in user/city names
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        handlers=handlers,
    )
    logging.getLogger("discord.http").setLevel(logging.WARNING)
    # The bot never uses voice, so hide the "voice will NOT be supported" warnings
    logging.getLogger("discord.client").addFilter(
        lambda record: "voice will NOT be supported" not in record.getMessage())


def main() -> int:
    try:
        config = Config.from_env()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    setup_logging(config.log_level, config.log_file)
    bot = WeatherBot(config)
    try:
        bot.run(config.discord_token, log_handler=None)
    except discord.LoginFailure:
        log.error("Discord rejected the token. Check DISCORD_TOKEN in your .env file.")
        return 1
    return 0
