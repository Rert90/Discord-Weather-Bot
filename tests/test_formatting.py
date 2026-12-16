from datetime import datetime, timezone

import discord

from weather_bot import formatting as fmt
from weather_bot.database import HistoryEntry, Subscription, UserPreferences


def fields(embed: discord.Embed) -> dict:
    return {f.name: f.value for f in embed.fields}


def assert_within_discord_limits(embed: discord.Embed) -> None:
    assert len(embed) <= 6000
    assert len(embed.title or "") <= 256
    assert len(embed.description or "") <= 4096
    assert len(embed.fields) <= 25
    for f in embed.fields:
        assert 0 < len(f.name) <= 256
        assert 0 < len(f.value) <= 1024


def test_weather_embed_metric(current_data):
    embed = fmt.weather_embed(current_data, "metric")
    assert embed.title.endswith("London, City of London, Greater London, United Kingdom")
    f = fields(embed)
    assert f["🌡️ Temperature"] == "8.3°C"
    assert f["💨 Wind"].startswith("19 km/h SW")
    assert f["💧 Humidity"] == "87%"
    assert "Good" in f["🏭 Air quality"]
    assert embed.thumbnail.url.startswith("https://cdn.weatherapi.com")
    assert_within_discord_limits(embed)


def test_weather_embed_imperial(current_data):
    f = fields(fmt.weather_embed(current_data, "imperial"))
    assert f["🌡️ Temperature"] == "46.9°F"
    assert "mph" in f["💨 Wind"]
    assert f["👁️ Visibility"] == "6 mi"


def test_forecast_embed(forecast_data):
    embed = fmt.forecast_embed(forecast_data, "metric")
    names = [f.name for f in embed.fields]
    assert names[0].startswith("Today")
    assert names[1].startswith("Tomorrow")
    assert "⚠️ Weather alerts" in names
    assert "9°C / 4°C" in embed.fields[0].value
    assert "-2°C" in embed.fields[2].value
    assert_within_discord_limits(embed)


def test_air_quality_embed(current_data):
    embed = fmt.air_quality_embed(current_data)
    assert "Good" in embed.description
    assert fields(embed)["PM2.5"] == "7.8 µg/m³"

    current_data["current"]["air_quality"]["us-epa-index"] = 4
    assert "Unhealthy" in fmt.air_quality_embed(current_data).description

    del current_data["current"]["air_quality"]
    assert "not available" in fmt.air_quality_embed(current_data).description


def test_alerts_embed(location, alert):
    empty = fmt.alerts_embed(location, [])
    assert empty.title.startswith("✅")

    alert["desc"] = "x" * 5000  # very long text must be truncated
    many = fmt.alerts_embed(location, [dict(alert, event=f"Alert {i}") for i in range(8)])
    assert "8 weather alerts" in many.title
    assert len(many.fields) == 5
    assert "first 5 of 8" in many.description
    assert "<t:" in many.fields[0].value  # Discord timestamp
    assert_within_discord_limits(many)


def test_time_embed(location):
    embed = fmt.time_embed(location)
    f = fields(embed)
    assert f["🌐 Time zone"] == "Europe/London"
    assert f["⏱️ UTC offset"] in ("UTC+00:00", "UTC+01:00")

    location["tz_id"] = "Not/AZone"  # falls back to the API's localtime
    assert "11:00" in fmt.time_embed(location).description


def test_history_and_settings_embeds():
    entries = [HistoryEntry("weather", "London, United Kingdom", True,
                            datetime(2025, 12, 11, 10, tzinfo=timezone.utc)),
               HistoryEntry("air", "Atlantis", False,
                            datetime(2025, 12, 10, 10, tzinfo=timezone.utc))]
    embed = fmt.history_embed(entries, 12, [("London, United Kingdom", 7)])
    assert "`/weather` — London" in embed.description
    assert "⚠️" in embed.description
    assert "2 of 12" in embed.footer.text
    assert "haven't queried" in fmt.history_embed([], 0, []).description

    prefs = UserPreferences(1, "Iasi, Romania", None, "Europe/Bucharest", "imperial")
    sub = Subscription(1, None, "07:30", None, "Iasi, Romania", None, "Europe/Bucharest",
                       "imperial")
    f = fields(fmt.settings_embed(prefs, sub))
    assert f["🏙️ Default city"] == "Iasi, Romania"
    assert "Imperial" in f["📏 Units"]
    assert "07:30" in f["🔔 Daily updates"]


def test_daily_update_embed(forecast_data):
    embed = fmt.daily_update_embed(forecast_data, "metric")
    f = fields(embed)
    assert f["📈 High / Low"] == "9°C / 4°C"
    assert "Yellow wind warning" in f["⚠️ Active alerts"]
    assert_within_discord_limits(embed)


def test_helpers():
    assert fmt.condition_emoji(1000, 1) == "☀️"
    assert fmt.condition_emoji(1000, 0) == "🌙"
    assert fmt.condition_emoji(1087) == "⛈️"
    assert fmt.condition_emoji(1213) == "🌨️"
    assert fmt.fmt_num(None) == "—"
    assert fmt.fmt_num(-0.2) == "0"
    assert fmt.truncate("abcdef", 4) == "abc…"
    assert fmt.short_location({"name": "Iasi", "region": "Iasi", "country": "Romania"}) \
        == "Iasi, Romania"
    assert fmt.location_name({"name": "Iasi", "region": "Iasi", "country": "Romania"}) \
        == "Iasi, Romania"
    assert_within_discord_limits(fmt.help_embed())
