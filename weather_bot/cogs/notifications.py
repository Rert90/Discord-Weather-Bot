"""Phase 4: daily weather notifications (/subscribe, /unsubscribe + background task).

The notification time is interpreted in the time zone of the user's default
city, so "08:00" means 8 in the morning where the user's city is.
"""

from __future__ import annotations

import logging
import re
import time as _time
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import formatting as fmt
from ..database import Subscription
from ..weather_api import WeatherAPIError

if TYPE_CHECKING:
    from ..bot import WeatherBot

log = logging.getLogger(__name__)

DEFAULT_TIME = "08:00"
RETRY_AFTER_SECONDS = 15 * 60
_TIME_RE = re.compile(r"^\s*([01]?\d|2[0-3])[:.]([0-5]\d)\s*$")


def parse_time(text: str | None) -> str | None:
    """'8:05' -> '08:05'. Returns None for invalid input."""
    match = _TIME_RE.match(text or "")
    if not match:
        return None
    return f"{int(match.group(1)):02d}:{match.group(2)}"


def now_in(tz_name: str | None) -> datetime:
    """Current time in ``tz_name`` (falls back to UTC)."""
    if tz_name:
        try:
            return datetime.now(ZoneInfo(tz_name))
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return datetime.now(timezone.utc)


def is_due(sub: Subscription, now_local: datetime) -> bool:
    """A subscription is due once per local day, at or after its notify time.

    Using ">=" (not "==") means a notification is still delivered if the bot
    was offline at the exact minute.
    """
    if not sub.city_query:
        return False
    return (now_local.strftime("%H:%M") >= sub.notify_time
            and sub.last_sent != now_local.date().isoformat())


class NotificationsCog(commands.Cog, name="Notifications"):
    def __init__(self, bot: "WeatherBot") -> None:
        self.bot = bot
        self._retry_at: dict[int, float] = {}  # user_id -> monotonic time

    async def cog_load(self) -> None:
        self.daily_loop.start()

    async def cog_unload(self) -> None:
        self.daily_loop.cancel()

    # -------------------------------------------------------------- commands
    @app_commands.command(name="subscribe",
                          description="Get the weather for your default city every day")
    @app_commands.describe(time="Time of day in your city, HH:MM (24h). Default 08:00")
    async def subscribe(self, interaction: discord.Interaction,
                        time: str | None = None) -> None:
        notify_time = parse_time(time) if time else DEFAULT_TIME
        if notify_time is None:
            await interaction.response.send_message(
                embed=fmt.error_embed("Please use the 24-hour `HH:MM` format, e.g. `07:30`.",
                                      "Invalid time"), ephemeral=True)
            return

        prefs = self.bot.db.get_preferences(interaction.user.id)
        if not prefs.default_city:
            await interaction.response.send_message(
                embed=fmt.error_embed("Daily updates are sent for your default city. "
                                      "Set one first with `/setcity`.", "No default city"),
                ephemeral=True)
            return

        now_local = now_in(prefs.timezone)
        already_passed = now_local.strftime("%H:%M") >= notify_time
        last_sent = now_local.date().isoformat() if already_passed else None
        # The channel is only a fallback for closed DMs, so keep it only for servers
        channel_id = interaction.channel_id if interaction.guild_id else None
        created = self.bot.db.subscribe(interaction.user.id, channel_id,
                                        notify_time, last_sent)
        self._retry_at.pop(interaction.user.id, None)

        when = "tomorrow" if already_passed else "today"
        tz_label = prefs.timezone or "UTC"
        await interaction.response.send_message(
            embed=fmt.success_embed(
                f"{'Subscribed' if created else 'Subscription updated'}! I'll send you the "
                f"weather for **{prefs.default_city}** every day at **{notify_time}** "
                f"({tz_label}). First update: {when}.\n"
                "-# Updates come by DM. If your DMs are closed I'll post them in this channel.",
                "Daily updates on"),
            ephemeral=True)

    @app_commands.command(name="unsubscribe", description="Stop the daily weather updates")
    async def unsubscribe(self, interaction: discord.Interaction) -> None:
        removed = self.bot.db.unsubscribe(interaction.user.id)
        self._retry_at.pop(interaction.user.id, None)
        if removed:
            embed = fmt.success_embed("You won't get daily weather updates anymore.",
                                      "Unsubscribed")
        else:
            embed = fmt.info_embed("You weren't subscribed. Use `/subscribe` to start.",
                                   "🔕 Not subscribed")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ------------------------------------------------------------ background
    @tasks.loop(seconds=60)
    async def daily_loop(self) -> None:
        for sub in self.bot.db.all_subscriptions():
            try:
                await self._maybe_notify(sub)
            except Exception:
                log.exception("Daily notification failed for user %s", sub.user_id)

    @daily_loop.before_loop
    async def _before_loop(self) -> None:
        await self.bot.wait_until_ready()

    async def _maybe_notify(self, sub: Subscription) -> None:
        now_local = now_in(sub.timezone)
        if not is_due(sub, now_local):
            return
        if self._retry_at.get(sub.user_id, 0) > _time.monotonic():
            return

        try:
            data = await self.bot.weather.forecast(sub.city_query, days=1)
        except WeatherAPIError as exc:
            log.warning("Weather fetch for daily update of %s failed: %s",
                        sub.user_id, exc.user_message)
            self._retry_at[sub.user_id] = _time.monotonic() + RETRY_AFTER_SECONDS
            return

        delivered = await self._deliver(sub, fmt.daily_update_embed(data, sub.units))
        # Mark as sent even if delivery failed, so we don't retry every minute
        self.bot.db.mark_sent(sub.user_id, now_local.date().isoformat())
        self._retry_at.pop(sub.user_id, None)
        if delivered:
            self.bot.db.log_command(sub.user_id, "daily-update",
                                    fmt.short_location(data["location"]))
            log.info("Sent daily update to %s", sub.user_id)

    async def _deliver(self, sub: Subscription, embed: discord.Embed) -> bool:
        try:
            user = self.bot.get_user(sub.user_id) or await self.bot.fetch_user(sub.user_id)
            await user.send(embed=embed)
            return True
        except (discord.Forbidden, discord.HTTPException, discord.NotFound) as exc:
            log.info("Could not DM user %s (%s); trying the channel", sub.user_id, exc)

        if sub.channel_id:
            try:
                channel = (self.bot.get_channel(sub.channel_id)
                           or await self.bot.fetch_channel(sub.channel_id))
                if not await self._user_can_see(channel, sub.user_id):
                    # The user left the server or lost access: stop posting there
                    log.info("User %s can no longer see channel %s; removing the fallback",
                             sub.user_id, sub.channel_id)
                    self.bot.db.clear_channel(sub.user_id)
                    return False
                if isinstance(channel, discord.abc.Messageable):
                    await channel.send(
                        content=f"<@{sub.user_id}>", embed=embed,
                        allowed_mentions=discord.AllowedMentions(users=True))
                    return True
            except (discord.Forbidden, discord.HTTPException, discord.NotFound) as exc:
                log.warning("Could not post daily update for %s in channel %s: %s",
                            sub.user_id, sub.channel_id, exc)
        return False

    @staticmethod
    async def _user_can_see(channel, user_id: int) -> bool:
        """True if ``user_id`` is still in the channel's server and can view it."""
        guild = getattr(channel, "guild", None)
        if guild is None:
            return False
        member = guild.get_member(user_id)
        if member is None:
            try:
                member = await guild.fetch_member(user_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                return False
        return channel.permissions_for(member).view_channel


async def setup(bot: "WeatherBot") -> None:
    await bot.add_cog(NotificationsCog(bot))
