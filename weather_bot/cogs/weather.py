"""Phase 1 & 3: /weather, /forecast, /air, /alerts, /time."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import formatting as fmt
from ..common import city_autocomplete, run_city_query

if TYPE_CHECKING:
    from ..bot import WeatherBot

CITY_DESCRIPTION = "City name (leave empty to use your default city)"


class WeatherCog(commands.Cog, name="Weather"):
    def __init__(self, bot: "WeatherBot") -> None:
        self.bot = bot

    @app_commands.command(name="weather", description="Show the current weather in a city")
    @app_commands.describe(city=CITY_DESCRIPTION)
    @app_commands.autocomplete(city=city_autocomplete)
    async def weather(self, interaction: discord.Interaction, city: str | None = None) -> None:
        await run_city_query(
            interaction, command="weather", city=city,
            fetch=self.bot.weather.current,
            location_of=lambda data: data["location"],
            build=lambda data, prefs: fmt.weather_embed(data, prefs.units),
        )

    @app_commands.command(name="forecast", description="Show the forecast for the next 3 days")
    @app_commands.describe(city=CITY_DESCRIPTION)
    @app_commands.autocomplete(city=city_autocomplete)
    async def forecast(self, interaction: discord.Interaction, city: str | None = None) -> None:
        await run_city_query(
            interaction, command="forecast", city=city,
            fetch=lambda q: self.bot.weather.forecast(q, days=3),
            location_of=lambda data: data["location"],
            build=lambda data, prefs: fmt.forecast_embed(data, prefs.units),
        )

    @app_commands.command(name="air", description="Show the air quality index in a city")
    @app_commands.describe(city=CITY_DESCRIPTION)
    @app_commands.autocomplete(city=city_autocomplete)
    async def air(self, interaction: discord.Interaction, city: str | None = None) -> None:
        await run_city_query(
            interaction, command="air", city=city,
            fetch=self.bot.weather.current,
            location_of=lambda data: data["location"],
            build=lambda data, prefs: fmt.air_quality_embed(data),
        )

    @app_commands.command(name="alerts", description="Show severe weather alerts for a city")
    @app_commands.describe(city=CITY_DESCRIPTION)
    @app_commands.autocomplete(city=city_autocomplete)
    async def alerts(self, interaction: discord.Interaction, city: str | None = None) -> None:
        async def fetch(query: str) -> dict:
            location, alerts = await self.bot.weather.alerts(query)
            return {"location": location, "alerts": alerts}

        await run_city_query(
            interaction, command="alerts", city=city, fetch=fetch,
            location_of=lambda data: data["location"],
            build=lambda data, prefs: fmt.alerts_embed(data["location"], data["alerts"]),
        )

    @app_commands.command(name="time", description="Show the current local time in a city")
    @app_commands.describe(city=CITY_DESCRIPTION)
    @app_commands.autocomplete(city=city_autocomplete)
    async def time(self, interaction: discord.Interaction, city: str | None = None) -> None:
        await run_city_query(
            interaction, command="time", city=city,
            fetch=self.bot.weather.timezone,
            location_of=lambda location: location,
            build=lambda location, prefs: fmt.time_embed(location),
        )


async def setup(bot: "WeatherBot") -> None:
    await bot.add_cog(WeatherCog(bot))
