"""Builds the Discord embeds shown by the bot. Pure functions: no I/O."""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord

from .database import HistoryEntry, Subscription, UserPreferences

FOOTER = "Powered by WeatherAPI.com"

COLOR_INFO = discord.Color.blurple()
COLOR_OK = discord.Color.green()
COLOR_ERROR = discord.Color.red()
COLOR_WARN = discord.Color.orange()

UNITS = {
    "metric": {
        "temp": "temp_c", "feels": "feelslike_c", "t": "°C",
        "wind": "wind_kph", "gust": "gust_kph", "speed": "km/h",
        "precip": "precip_mm", "len": "mm",
        "vis": "vis_km", "dist": "km",
        "pressure": "pressure_mb", "press": "hPa",
        "max": "maxtemp_c", "min": "mintemp_c",
        "maxwind": "maxwind_kph", "totalprecip": "totalprecip_mm",
    },
    "imperial": {
        "temp": "temp_f", "feels": "feelslike_f", "t": "°F",
        "wind": "wind_mph", "gust": "gust_mph", "speed": "mph",
        "precip": "precip_in", "len": "in",
        "vis": "vis_miles", "dist": "mi",
        "pressure": "pressure_in", "press": "inHg",
        "max": "maxtemp_f", "min": "mintemp_f",
        "maxwind": "maxwind_mph", "totalprecip": "totalprecip_in",
    },
}

# US EPA index (1-6) used by WeatherAPI
AQI_LEVELS = {
    1: ("Good", "🟢", discord.Color.green(),
        "Air quality is satisfactory. Enjoy your outdoor activities!"),
    2: ("Moderate", "🟡", discord.Color.gold(),
        "Acceptable. Unusually sensitive people should limit prolonged outdoor exertion."),
    3: ("Unhealthy for sensitive groups", "🟠", discord.Color.orange(),
        "Children, older adults and people with heart or lung disease should reduce "
        "prolonged outdoor exertion."),
    4: ("Unhealthy", "🔴", discord.Color.red(),
        "Everyone may begin to feel effects. Limit time spent outdoors."),
    5: ("Very unhealthy", "🟣", discord.Color.purple(),
        "Health alert: avoid outdoor exertion; sensitive groups should stay indoors."),
    6: ("Hazardous", "🟤", discord.Color.dark_red(),
        "Health warning of emergency conditions. Everyone should stay indoors."),
}

POLLUTANTS = (
    ("pm2_5", "PM2.5"), ("pm10", "PM10"), ("o3", "O₃"),
    ("no2", "NO₂"), ("so2", "SO₂"), ("co", "CO"),
)

_THUNDER = {1087, 1273, 1276, 1279, 1282}
_SNOW = {1066, 1114, 1117, 1210, 1213, 1216, 1219, 1222, 1225, 1255, 1258}
_SLEET = {1069, 1072, 1168, 1171, 1204, 1207, 1237, 1249, 1252, 1261, 1264}
_RAIN = {1063, 1150, 1153, 1180, 1183, 1186, 1189, 1192, 1195, 1198, 1201,
         1240, 1243, 1246}
_FOG = {1030, 1135, 1147}


# ----------------------------------------------------------------- helpers
def units_of(units: str | None) -> dict:
    return UNITS.get(units or "metric", UNITS["metric"])


def condition_emoji(code: int | None, is_day: int = 1) -> str:
    if code == 1000:
        return "☀️" if is_day else "🌙"
    if code == 1003:
        return "⛅" if is_day else "☁️"
    if code in (1006, 1009):
        return "☁️"
    if code in _THUNDER:
        return "⛈️"
    if code in _SNOW:
        return "🌨️"
    if code in _SLEET:
        return "🌧️"
    if code in _RAIN:
        return "🌦️" if is_day and code in (1063, 1180, 1183, 1240) else "🌧️"
    if code in _FOG:
        return "🌫️"
    return "🌡️"


def temperature_color(temp_c: float | None) -> discord.Color:
    if temp_c is None:
        return COLOR_INFO
    if temp_c < 0:
        return discord.Color.from_rgb(80, 150, 255)
    if temp_c < 10:
        return discord.Color.from_rgb(120, 200, 255)
    if temp_c < 20:
        return discord.Color.from_rgb(90, 200, 120)
    if temp_c < 30:
        return discord.Color.from_rgb(255, 170, 50)
    return discord.Color.from_rgb(235, 70, 50)


def location_name(loc: dict) -> str:
    parts = [loc.get("name")]
    region = loc.get("region")
    if region and region != loc.get("name"):
        parts.append(region)
    if loc.get("country"):
        parts.append(loc["country"])
    return ", ".join(p for p in parts if p)


def short_location(loc: dict) -> str:
    """Name + country: used as the stored default city and in history."""
    return ", ".join(p for p in (loc.get("name"), loc.get("country")) if p)


def icon_url(condition: dict | None) -> str | None:
    icon = (condition or {}).get("icon")
    if not icon:
        return None
    return "https:" + icon if icon.startswith("//") else icon


def fmt_num(value, digits: int = 0) -> str:
    if value is None:
        return "—"
    try:
        value = float(value)
    except (TypeError, ValueError):
        return str(value)
    text = f"{value:.{digits}f}"
    return "0" if text in ("-0", "-0.0") else text


def truncate(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def aqi_level(air_quality: dict | None) -> int | None:
    if not air_quality:
        return None
    try:
        level = int(air_quality.get("us-epa-index"))
    except (TypeError, ValueError):
        return None
    return level if level in AQI_LEVELS else None


def day_label(day: date, today: date) -> str:
    delta = (day - today).days
    pretty = day.strftime("%a, %d %b")
    if delta == 0:
        return f"Today · {pretty}"
    if delta == 1:
        return f"Tomorrow · {pretty}"
    return pretty


def local_now(tz_name: str | None) -> datetime | None:
    if not tz_name:
        return None
    try:
        return datetime.now(ZoneInfo(tz_name))
    except (ZoneInfoNotFoundError, ValueError):
        return None


def utc_offset_text(dt: datetime) -> str:
    offset = dt.utcoffset()
    if offset is None:
        return "UTC"
    minutes = int(offset.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    hours, mins = divmod(abs(minutes), 60)
    return f"UTC{sign}{hours:02d}:{mins:02d}"


def _base(title: str, color: discord.Color, description: str | None = None) -> discord.Embed:
    embed = discord.Embed(title=title, description=description, color=color,
                          timestamp=datetime.now(timezone.utc))
    embed.set_footer(text=FOOTER)
    return embed


# ------------------------------------------------------------ simple embeds
def error_embed(message: str, title: str = "Something went wrong") -> discord.Embed:
    return discord.Embed(title=f"❌ {title}", description=message, color=COLOR_ERROR)


def success_embed(message: str, title: str = "Done") -> discord.Embed:
    return discord.Embed(title=f"✅ {title}", description=message, color=COLOR_OK)


def info_embed(message: str, title: str) -> discord.Embed:
    return discord.Embed(title=title, description=message, color=COLOR_INFO)


# ------------------------------------------------------------------ weather
def weather_embed(data: dict, units: str = "metric") -> discord.Embed:
    loc, cur = data["location"], data["current"]
    u = units_of(units)
    cond = cur.get("condition") or {}
    emoji = condition_emoji(cond.get("code"), cur.get("is_day", 1))

    embed = _base(
        f"{emoji} Weather in {location_name(loc)}",
        temperature_color(cur.get("temp_c")),
        f"**{cond.get('text', 'Unknown')}** — {fmt_num(cur.get(u['temp']))}{u['t']}, "
        f"feels like {fmt_num(cur.get(u['feels']))}{u['t']}",
    )
    if icon := icon_url(cond):
        embed.set_thumbnail(url=icon)

    wind = f"{fmt_num(cur.get(u['wind']))} {u['speed']} {cur.get('wind_dir', '')}".strip()
    if cur.get(u["gust"]):
        wind += f"\n(gusts {fmt_num(cur.get(u['gust']))} {u['speed']})"

    embed.add_field(name="🌡️ Temperature", value=f"{fmt_num(cur.get(u['temp']), 1)}{u['t']}")
    embed.add_field(name="🤗 Feels like", value=f"{fmt_num(cur.get(u['feels']), 1)}{u['t']}")
    embed.add_field(name="💧 Humidity", value=f"{fmt_num(cur.get('humidity'))}%")
    embed.add_field(name="💨 Wind", value=wind)
    embed.add_field(name="🧭 Pressure",
                    value=f"{fmt_num(cur.get(u['pressure']), 0 if units == 'metric' else 2)} "
                          f"{u['press']}")
    embed.add_field(name="☁️ Clouds", value=f"{fmt_num(cur.get('cloud'))}%")
    embed.add_field(name="👁️ Visibility", value=f"{fmt_num(cur.get(u['vis']))} {u['dist']}")
    embed.add_field(name="🔆 UV index", value=fmt_num(cur.get("uv"), 1))
    embed.add_field(name="☔ Precipitation",
                    value=f"{fmt_num(cur.get(u['precip']), 1 if units == 'metric' else 2)} "
                          f"{u['len']}")

    if (level := aqi_level(cur.get("air_quality"))) is not None:
        label, dot, _, _ = AQI_LEVELS[level]
        embed.add_field(name="🏭 Air quality", value=f"{dot} {label} ({level}/6)", inline=False)

    embed.set_footer(text=f"Local time {loc.get('localtime', '?')} · "
                          f"Updated {cur.get('last_updated', '?')} · {FOOTER}")
    return embed


def forecast_embed(data: dict, units: str = "metric") -> discord.Embed:
    loc = data["location"]
    u = units_of(units)
    days = (data.get("forecast") or {}).get("forecastday") or []

    try:
        today = date.fromisoformat(loc.get("localtime", "")[:10])
    except ValueError:
        today = date.today()

    first_temp = days[0]["day"].get("avgtemp_c") if days else None
    embed = _base(f"📅 {len(days)}-day forecast for {location_name(loc)}",
                  temperature_color(first_temp))
    if days and (icon := icon_url(days[0]["day"].get("condition"))):
        embed.set_thumbnail(url=icon)

    for fday in days:
        d = fday.get("day") or {}
        astro = fday.get("astro") or {}
        cond = d.get("condition") or {}
        try:
            label = day_label(date.fromisoformat(fday["date"]), today)
        except (KeyError, ValueError):
            label = fday.get("date", "?")

        lines = [
            f"{condition_emoji(cond.get('code'))} **{cond.get('text', 'Unknown')}**",
            f"🌡️ {fmt_num(d.get(u['max']))}{u['t']} / {fmt_num(d.get(u['min']))}{u['t']}",
            f"🌧️ Rain {fmt_num(d.get('daily_chance_of_rain'))}% · "
            f"☔ {fmt_num(d.get(u['totalprecip']), 1)} {u['len']}",
            f"💨 up to {fmt_num(d.get(u['maxwind']))} {u['speed']} · "
            f"💧 {fmt_num(d.get('avghumidity'))}%",
        ]
        if d.get("daily_chance_of_snow"):
            lines.append(f"❄️ Snow {fmt_num(d.get('daily_chance_of_snow'))}%")
        if astro.get("sunrise") or astro.get("sunset"):
            lines.append(f"🌅 {astro.get('sunrise', '—')} · 🌇 {astro.get('sunset', '—')}")
        embed.add_field(name=label, value="\n".join(lines), inline=True)

    alerts = (data.get("alerts") or {}).get("alert") or []
    if alerts:
        embed.add_field(name="⚠️ Weather alerts",
                        value="There are active alerts here — use `/alerts` for details.",
                        inline=False)
    if not days:
        embed.description = "No forecast data is available for this location."
    return embed


# --------------------------------------------------------------- air quality
def air_quality_embed(data: dict) -> discord.Embed:
    loc, cur = data["location"], data["current"]
    aq = cur.get("air_quality") or {}
    level = aqi_level(aq)

    if level is None:
        embed = _base(f"🏭 Air quality in {location_name(loc)}", COLOR_WARN,
                      "Air quality data is not available for this location right now.")
        return embed

    label, dot, color, advice = AQI_LEVELS[level]
    embed = _base(f"🏭 Air quality in {location_name(loc)}", color,
                  f"{dot} **{label}** — US EPA index **{level}/6**\n\n{advice}")

    defra = aq.get("gb-defra-index")
    if defra is not None:
        embed.add_field(name="🇬🇧 UK DEFRA index", value=f"{defra}/10", inline=False)

    for key, name in POLLUTANTS:
        if aq.get(key) is not None:
            embed.add_field(name=name, value=f"{fmt_num(aq[key], 1)} µg/m³")

    embed.set_footer(text=f"Local time {loc.get('localtime', '?')} · {FOOTER}")
    return embed


# -------------------------------------------------------------------- alerts
def _fmt_alert_time(value: str | None) -> str:
    if not value:
        return "?"
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if dt.tzinfo is None:
        return dt.strftime("%d %b %H:%M")
    return f"<t:{int(dt.timestamp())}:f>"


def alerts_embed(location: dict, alerts: list[dict], max_alerts: int = 5) -> discord.Embed:
    name = location_name(location)
    if not alerts:
        return _base(
            f"✅ No weather alerts for {name}", COLOR_OK,
            "There are no active severe weather alerts for this location.\n"
            "-# Alert coverage depends on national weather services "
            "(best in the USA, UK and Europe).",
        )

    embed = _base(f"⚠️ {len(alerts)} weather alert{'s' if len(alerts) != 1 else ''} "
                  f"for {name}", COLOR_ERROR)
    for alert in alerts[:max_alerts]:
        event = alert.get("event") or alert.get("headline") or "Weather alert"
        severity = alert.get("severity")
        title = truncate(f"⚠️ {event}" + (f" ({severity})" if severity else ""), 256)

        parts = []
        headline = alert.get("headline")
        if headline and headline != event:
            parts.append(f"**{headline}**")
        parts.append(f"🕒 {_fmt_alert_time(alert.get('effective'))} → "
                     f"{_fmt_alert_time(alert.get('expires'))}")
        if alert.get("areas"):
            parts.append(f"📍 {truncate(alert['areas'], 150)}")
        if alert.get("desc"):
            parts.append(alert["desc"])
        if alert.get("instruction"):
            parts.append(f"👉 {alert['instruction']}")
        embed.add_field(name=title, value=truncate("\n".join(parts), 1024), inline=False)

    if len(alerts) > max_alerts:
        embed.description = f"Showing the first {max_alerts} of {len(alerts)} alerts."
    return embed


# ---------------------------------------------------------------------- time
def time_embed(location: dict) -> discord.Embed:
    name = location_name(location)
    tz_name = location.get("tz_id")
    now = local_now(tz_name)

    if now is not None:
        time_text = now.strftime("%H:%M:%S")
        date_text = now.strftime("%A, %d %B %Y")
        offset = utc_offset_text(now)
        hour = now.hour
    else:  # fall back to the time reported by the API
        raw = location.get("localtime", "")
        try:
            parsed = datetime.strptime(raw, "%Y-%m-%d %H:%M")
            time_text, date_text, hour = parsed.strftime("%H:%M"), parsed.strftime("%A, %d %B %Y"), parsed.hour
        except ValueError:
            time_text, date_text, hour = raw or "unknown", "", 12
        offset = "unknown"

    clock = "🌙" if hour < 6 or hour >= 21 else "🌅" if hour < 9 else "☀️" if hour < 18 else "🌇"
    embed = _base(f"🕒 Local time in {name}", COLOR_INFO, f"# {clock} {time_text}\n{date_text}")
    embed.add_field(name="🌐 Time zone", value=tz_name or "unknown")
    embed.add_field(name="⏱️ UTC offset", value=offset)
    if location.get("lat") is not None and location.get("lon") is not None:
        embed.add_field(name="📍 Coordinates",
                        value=f"{fmt_num(location['lat'], 2)}, {fmt_num(location['lon'], 2)}")
    return embed


# ------------------------------------------------------- preferences/history
def settings_embed(prefs: UserPreferences, subscription: Subscription | None) -> discord.Embed:
    embed = _base("⚙️ Your settings", COLOR_INFO)
    embed.add_field(name="🏙️ Default city",
                    value=prefs.default_city or "*not set* — use `/setcity`", inline=False)
    embed.add_field(name="📏 Units",
                    value="Metric (°C, km/h)" if prefs.units == "metric"
                    else "Imperial (°F, mph)")
    if subscription:
        embed.add_field(name="🔔 Daily updates",
                        value=f"On, every day at **{subscription.notify_time}** "
                              f"({prefs.timezone or 'UTC'})")
    else:
        embed.add_field(name="🔔 Daily updates", value="Off — use `/subscribe`")
    return embed


def history_embed(entries: list[HistoryEntry], total: int,
                  top: list[tuple[str, int]]) -> discord.Embed:
    if not entries:
        return info_embed("You haven't queried anything yet. Try `/weather`!", "📜 Your history")

    lines = []
    for e in entries:
        stamp = int(e.queried_at.timestamp())
        status = "✅" if e.success else "⚠️"
        city = f" — {e.city}" if e.city else ""
        lines.append(f"{status} <t:{stamp}:f> · `/{e.command}`{city}")

    embed = _base("📜 Your query history", COLOR_INFO, truncate("\n".join(lines), 4000))
    if top:
        embed.add_field(name="⭐ Most queried",
                        value="\n".join(f"**{city}** — {n}×" for city, n in top))
    embed.set_footer(text=f"Showing {len(entries)} of {total} queries · {FOOTER}")
    return embed


# --------------------------------------------------------------- daily update
def daily_update_embed(data: dict, units: str = "metric") -> discord.Embed:
    loc, cur = data["location"], data["current"]
    u = units_of(units)
    days = (data.get("forecast") or {}).get("forecastday") or []
    d = days[0]["day"] if days else {}
    astro = days[0].get("astro", {}) if days else {}
    cond = d.get("condition") or cur.get("condition") or {}

    embed = _base(
        f"🌤️ Good morning! Today in {location_name(loc)}",
        temperature_color(d.get("avgtemp_c", cur.get("temp_c"))),
        f"{condition_emoji(cond.get('code'))} **{cond.get('text', 'Unknown')}**",
    )
    if icon := icon_url(cond):
        embed.set_thumbnail(url=icon)
    embed.add_field(name="🌡️ Now", value=f"{fmt_num(cur.get(u['temp']))}{u['t']}")
    if d:
        embed.add_field(name="📈 High / Low",
                        value=f"{fmt_num(d.get(u['max']))}{u['t']} / "
                              f"{fmt_num(d.get(u['min']))}{u['t']}")
        embed.add_field(name="🌧️ Chance of rain", value=f"{fmt_num(d.get('daily_chance_of_rain'))}%")
        embed.add_field(name="💨 Max wind", value=f"{fmt_num(d.get(u['maxwind']))} {u['speed']}")
    if astro:
        embed.add_field(name="🌅 Sunrise / 🌇 Sunset",
                        value=f"{astro.get('sunrise', '—')} / {astro.get('sunset', '—')}")
    if (level := aqi_level(cur.get("air_quality"))) is not None:
        label, dot, _, _ = AQI_LEVELS[level]
        embed.add_field(name="🏭 Air quality", value=f"{dot} {label}")

    alerts = (data.get("alerts") or {}).get("alert") or []
    if alerts:
        events = sorted({a.get("event") or a.get("headline") or "Alert" for a in alerts})
        embed.add_field(name="⚠️ Active alerts", value=truncate(", ".join(events), 1000)
                        + "\nUse `/alerts` for details.", inline=False)
    embed.set_footer(text=f"Daily update · /unsubscribe to stop · {FOOTER}")
    return embed


# ---------------------------------------------------------------------- help
HELP_COMMANDS = (
    ("Weather", (
        ("/weather [city]", "Current weather"),
        ("/forecast [city]", "Forecast for the next 3 days"),
        ("/air [city]", "Air quality index and pollutants"),
        ("/alerts [city]", "Severe weather alerts"),
        ("/time [city]", "Current local time"),
    )),
    ("Preferences", (
        ("/setcity <city>", "Set your default city"),
        ("/setunits <metric|imperial>", "Set your preferred units"),
        ("/settings", "Show your current settings"),
    )),
    ("History & notifications", (
        ("/history [count]", "Your recent queries"),
        ("/clearhistory", "Delete your query history"),
        ("/subscribe [time]", "Daily weather for your default city (DM)"),
        ("/unsubscribe", "Stop the daily updates"),
    )),
)


def help_embed() -> discord.Embed:
    embed = _base("🌦️ Weather Bot — commands", COLOR_INFO,
                  "City is optional everywhere: if you leave it out I'll use your default "
                  "city from `/setcity`.")
    for section, commands in HELP_COMMANDS:
        embed.add_field(name=section,
                        value="\n".join(f"`{cmd}` — {desc}" for cmd, desc in commands),
                        inline=False)
    return embed
