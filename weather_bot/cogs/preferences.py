"""Phase 2 & 4: /setcity, /setunits, /settings, /history, /clearhistory, /help."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import formatting as fmt
from ..common import city_autocomplete
from ..weather_api import WeatherAPIError

if TYPE_CHECKING:
    from ..bot import WeatherBot


class ConfirmClearView(discord.ui.View):
    """Yes/No buttons for /clearhistory."""

    def __init__(self, bot: "WeatherBot", user_id: int) -> None:
        super().__init__(timeout=60)
        self.bot = bot
        self.user_id = user_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    @discord.ui.button(label="Delete my history", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        deleted = self.bot.db.clear_history(self.user_id)
        self.stop()
        await interaction.response.edit_message(
            embed=fmt.success_embed(f"Deleted {deleted} entr{'y' if deleted == 1 else 'ies'} "
                                    "from your history.", "History cleared"),
            view=None)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.edit_message(
            embed=fmt.info_embed("Your history was kept.", "Cancelled"), view=None)


class PreferencesCog(commands.Cog, name="Preferences"):
    def __init__(self, bot: "WeatherBot") -> None:
        self.bot = bot

    @app_commands.command(name="setcity", description="Set your default city")
    @app_commands.describe(city="The city to use when you don't type one")
    @app_commands.autocomplete(city=city_autocomplete)
    async def setcity(self, interaction: discord.Interaction, city: str) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            location = await self.bot.weather.timezone(city)
        except WeatherAPIError as exc:
            self.bot.db.log_command(interaction.user.id, "setcity", city, success=False)
            await interaction.followup.send(embed=fmt.error_embed(exc.user_message), ephemeral=True)
            return

        name = fmt.short_location(location)
        query = None
        if location.get("lat") is not None and location.get("lon") is not None:
            query = f"{location['lat']},{location['lon']}"
        self.bot.db.set_default_city(interaction.user.id, name, location.get("tz_id"), query)
        self.bot.db.log_command(interaction.user.id, "setcity", name)

        extra = ""
        if self.bot.db.get_subscription(interaction.user.id):
            extra = "\nYour daily updates will now be for this city."
        await interaction.followup.send(
            embed=fmt.success_embed(
                f"Your default city is now **{fmt.location_name(location)}**.\n"
                f"You can now use `/weather`, `/forecast`, etc. without a city.{extra}",
                "Default city saved"),
            ephemeral=True)

    @app_commands.command(name="setunits", description="Set your preferred units")
    @app_commands.describe(unit="metric (°C, km/h) or imperial (°F, mph)")
    @app_commands.choices(unit=[
        app_commands.Choice(name="Metric (°C, km/h, mm)", value="metric"),
        app_commands.Choice(name="Imperial (°F, mph, in)", value="imperial"),
    ])
    async def setunits(self, interaction: discord.Interaction,
                       unit: app_commands.Choice[str]) -> None:
        self.bot.db.set_units(interaction.user.id, unit.value)
        await interaction.response.send_message(
            embed=fmt.success_embed(f"I'll show the weather in **{unit.name}** from now on.",
                                    "Units saved"),
            ephemeral=True)

    @app_commands.command(name="settings", description="Show your current settings")
    async def settings(self, interaction: discord.Interaction) -> None:
        prefs = self.bot.db.get_preferences(interaction.user.id)
        sub = self.bot.db.get_subscription(interaction.user.id)
        await interaction.response.send_message(embed=fmt.settings_embed(prefs, sub),
                                                ephemeral=True)

    @app_commands.command(name="history", description="Show your recent weather queries")
    @app_commands.describe(count="How many entries to show (1-25, default 10)")
    async def history(self, interaction: discord.Interaction,
                      count: app_commands.Range[int, 1, 25] = 10) -> None:
        user_id = interaction.user.id
        entries = self.bot.db.get_history(user_id, count)
        embed = fmt.history_embed(entries, self.bot.db.count_history(user_id),
                                  self.bot.db.top_cities(user_id))
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="clearhistory", description="Delete your query history")
    async def clearhistory(self, interaction: discord.Interaction) -> None:
        total = self.bot.db.count_history(interaction.user.id)
        if total == 0:
            await interaction.response.send_message(
                embed=fmt.info_embed("Your history is already empty.", "📜 History"),
                ephemeral=True)
            return
        await interaction.response.send_message(
            embed=fmt.info_embed(f"Delete all **{total}** entries from your history? "
                                 "This can't be undone.", "🗑️ Clear history"),
            view=ConfirmClearView(self.bot, interaction.user.id), ephemeral=True)

    @app_commands.command(name="help", description="List the bot's commands")
    async def help(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(embed=fmt.help_embed(), ephemeral=True)


async def setup(bot: "WeatherBot") -> None:
    await bot.add_cog(PreferencesCog(bot))
