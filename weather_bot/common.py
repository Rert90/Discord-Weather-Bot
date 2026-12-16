"""Helpers shared by the cogs: city resolution, autocomplete and the query runner."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Awaitable, Callable

import discord
from discord import app_commands

from . import formatting as fmt
from .database import UserPreferences
from .weather_api import WeatherAPIError

if TYPE_CHECKING:
    from .bot import WeatherBot

log = logging.getLogger(__name__)

NO_CITY_MESSAGE = (
    "Please give me a city, e.g. `/weather city:London`, "
    "or set a default one with `/setcity`."
)


def resolve_city(city: str | None, prefs: UserPreferences) -> str | None:
    """The explicit city if given, otherwise the user's default city (or None)."""
    if city and city.strip():
        return city.strip()
    return prefs.city_query


async def city_autocomplete(interaction: discord.Interaction,
                            current: str) -> list[app_commands.Choice[str]]:
    """Suggests cities while the user types (WeatherAPI search endpoint)."""
    bot: WeatherBot = interaction.client  # type: ignore[assignment]
    choices: list[app_commands.Choice[str]] = []
    try:
        if len(current.strip()) < 2:
            # Nothing typed yet: offer the default city and the most queried ones
            prefs = bot.db.get_preferences(interaction.user.id)
            seen = set()
            if prefs.default_city:
                choices.append(app_commands.Choice(
                    name=f"🏠 {prefs.default_city}"[:100], value=prefs.default_city[:100]))
                seen.add(prefs.default_city.lower())
            for city, _ in bot.db.top_cities(interaction.user.id, limit=5):
                if city.lower() not in seen:
                    choices.append(app_commands.Choice(name=f"🕘 {city}"[:100], value=city[:100]))
                    seen.add(city.lower())
            return choices[:25]

        for item in await bot.weather.search(current):
            label = fmt.location_name(item)[:100]
            # "id:<n>" is an exact WeatherAPI location reference
            value = f"id:{item['id']}" if item.get("id") else label
            choices.append(app_commands.Choice(name=label, value=value[:100]))
    except Exception:  # autocomplete must never blow up
        log.exception("City autocomplete failed")
    return choices[:25]


async def run_city_query(
    interaction: discord.Interaction,
    *,
    command: str,
    city: str | None,
    fetch: Callable[[str], Awaitable[dict]],
    location_of: Callable[[dict], dict],
    build: Callable[[dict, UserPreferences], discord.Embed],
) -> None:
    """Common flow for every city-based command.

    1. resolve the city (explicit or default), 2. call the API, 3. log the query
    in the history table, 4. reply with an embed or a friendly error.
    """
    bot: WeatherBot = interaction.client  # type: ignore[assignment]
    user_id = interaction.user.id
    prefs = bot.db.get_preferences(user_id)
    query = resolve_city(city, prefs)

    if not query:
        await interaction.response.send_message(
            embed=fmt.error_embed(NO_CITY_MESSAGE, "No city given"), ephemeral=True)
        return

    await interaction.response.defer(thinking=True)
    shown_query = (city or prefs.default_city or query).strip()
    try:
        data = await fetch(query)
    except WeatherAPIError as exc:
        bot.db.log_command(user_id, command, shown_query, success=False)
        await interaction.followup.send(embed=fmt.error_embed(exc.user_message))
        return

    bot.db.log_command(user_id, command, fmt.short_location(location_of(data)))
    await interaction.followup.send(embed=build(data, prefs))
