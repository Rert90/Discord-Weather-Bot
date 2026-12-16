"""Runs the slash command handlers end to end with a fake Discord interaction
and a fake weather client (no Discord connection, no internet)."""

import asyncio
import copy
from datetime import datetime, timezone
from types import SimpleNamespace

import discord
import pytest

from weather_bot.bot import WeatherBot
from weather_bot.cogs import notifications as notif
from weather_bot.config import Config
from weather_bot.database import Subscription
from weather_bot.weather_api import CityNotFoundError

EXPECTED_COMMANDS = {"weather", "forecast", "air", "alerts", "time", "setcity", "setunits",
                     "settings", "history", "clearhistory", "help", "subscribe", "unsubscribe"}


class FakeWeather:
    def __init__(self, current, forecast, location):
        self._current, self._forecast, self._location = current, forecast, location
        self.queries = []

    def _check(self, q):
        self.queries.append(q)
        if q.lower() == "atlantis":
            raise CityNotFoundError("I couldn't find that city.")

    async def current(self, q):
        self._check(q)
        return copy.deepcopy(self._current)

    async def forecast(self, q, days=3):
        self._check(q)
        return copy.deepcopy(self._forecast)

    async def alerts(self, q):
        self._check(q)
        return copy.deepcopy(self._location), [self._forecast["alerts"]["alert"][0]]

    async def timezone(self, q):
        self._check(q)
        return copy.deepcopy(self._location)

    async def search(self, q):
        return [{"id": 2801268, "name": "London", "region": "City of London, Greater London",
                 "country": "United Kingdom"}]

    async def close(self):
        pass


class FakeResponse:
    def __init__(self, log):
        self._log, self._done = log, False

    def is_done(self):
        return self._done

    async def send_message(self, **kwargs):
        self._done = True
        self._log.append(("send_message", kwargs))

    async def defer(self, **kwargs):
        self._done = True
        self._log.append(("defer", kwargs))


class FakeFollowup:
    def __init__(self, log):
        self._log = log

    async def send(self, **kwargs):
        self._log.append(("followup", kwargs))


def interaction(bot, user_id=42):
    log = []
    return SimpleNamespace(client=bot, user=SimpleNamespace(id=user_id), channel_id=777,
                           guild_id=555, command=None, response=FakeResponse(log),
                           followup=FakeFollowup(log), log=log)


def last_embed(inter) -> discord.Embed:
    return inter.log[-1][1]["embed"]


@pytest.fixture
def run_bot(current_data, forecast_data, location, tmp_path):
    def runner(test):
        async def main():
            config = Config(discord_token="x", weather_api_key="y",
                            database_path=str(tmp_path / "test.db"), log_file=None)
            bot = WeatherBot(config)
            bot.weather = FakeWeather(current_data, forecast_data, location)
            for ext in ("weather_bot.cogs.weather", "weather_bot.cogs.preferences",
                        "weather_bot.cogs.notifications"):
                await bot.load_extension(ext)
            try:
                await test(bot)
            finally:
                bot.get_cog("Notifications").daily_loop.cancel()
                bot.db.close()

        asyncio.run(main())

    return runner


def cmd(bot, cog_name, name):
    cog = bot.get_cog(cog_name)
    return lambda inter, **kw: getattr(cog, name).callback(cog, inter, **kw)


def test_all_commands_registered(run_bot):
    async def test(bot):
        assert {c.name for c in bot.tree.get_commands()} == EXPECTED_COMMANDS

    run_bot(test)


def test_weather_with_explicit_city_logs_history(run_bot):
    async def test(bot):
        inter = interaction(bot)
        await cmd(bot, "Weather", "weather")(inter, city="London")
        assert inter.log[0][0] == "defer"
        assert "London" in last_embed(inter).title
        history = bot.db.get_history(42)
        assert history[0].command == "weather"
        assert history[0].city == "London, United Kingdom"

    run_bot(test)


def test_no_city_and_no_default(run_bot):
    async def test(bot):
        inter = interaction(bot)
        await cmd(bot, "Weather", "forecast")(inter, city=None)
        kind, kwargs = inter.log[0]
        assert kind == "send_message" and kwargs["ephemeral"] is True
        assert "/setcity" in kwargs["embed"].description
        assert bot.weather.queries == []

    run_bot(test)


def test_default_city_and_units_flow(run_bot):
    async def test(bot):
        inter = interaction(bot)
        await cmd(bot, "Preferences", "setcity")(inter, city="london")
        assert "Default city saved" in last_embed(inter).title
        prefs = bot.db.get_preferences(42)
        assert prefs.default_city == "London, United Kingdom"
        assert prefs.city_query == "51.52,-0.11"
        assert prefs.timezone == "Europe/London"

        inter = interaction(bot)
        unit = SimpleNamespace(name="Imperial (°F, mph, in)", value="imperial")
        await cmd(bot, "Preferences", "setunits")(inter, unit=unit)
        assert bot.db.get_preferences(42).units == "imperial"

        inter = interaction(bot)
        await cmd(bot, "Weather", "weather")(inter, city=None)  # uses the default city
        assert bot.weather.queries[-1] == "51.52,-0.11"
        assert "°F" in last_embed(inter).description

    run_bot(test)


def test_unknown_city_is_friendly_and_logged(run_bot):
    async def test(bot):
        for name in ("weather", "forecast", "air", "alerts", "time"):
            inter = interaction(bot)
            await cmd(bot, "Weather", name)(inter, city="Atlantis")
            assert "couldn't find" in last_embed(inter).description
        history = bot.db.get_history(42, 10)
        assert len(history) == 5 and not any(h.success for h in history)

        inter = interaction(bot)
        await cmd(bot, "Preferences", "setcity")(inter, city="Atlantis")
        assert bot.db.get_preferences(42).default_city is None

    run_bot(test)


def test_air_alerts_time(run_bot):
    async def test(bot):
        inter = interaction(bot)
        await cmd(bot, "Weather", "air")(inter, city="London")
        assert "Air quality" in last_embed(inter).title
        await cmd(bot, "Weather", "alerts")(inter := interaction(bot), city="London")
        assert "1 weather alert" in last_embed(inter).title
        await cmd(bot, "Weather", "time")(inter := interaction(bot), city="London")
        assert "Local time" in last_embed(inter).title

    run_bot(test)


def test_history_command(run_bot):
    async def test(bot):
        await cmd(bot, "Weather", "weather")(interaction(bot), city="London")
        await cmd(bot, "Weather", "air")(interaction(bot), city="London")
        inter = interaction(bot)
        await cmd(bot, "Preferences", "history")(inter, count=10)
        embed = last_embed(inter)
        assert "`/air`" in embed.description and "`/weather`" in embed.description
        assert inter.log[-1][1]["ephemeral"] is True

    run_bot(test)


def test_subscribe_requires_default_city_and_valid_time(run_bot):
    async def test(bot):
        sub, unsub = cmd(bot, "Notifications", "subscribe"), cmd(bot, "Notifications", "unsubscribe")

        await sub(inter := interaction(bot), time=None)
        assert "No default city" in last_embed(inter).title

        await cmd(bot, "Preferences", "setcity")(interaction(bot), city="London")
        await sub(inter := interaction(bot), time="25:99")
        assert "Invalid time" in last_embed(inter).title

        await sub(inter := interaction(bot), time="7:05")
        assert "Daily updates on" in last_embed(inter).title
        stored = bot.db.get_subscription(42)
        assert stored.notify_time == "07:05" and stored.channel_id == 777

        await unsub(inter := interaction(bot))
        assert "Unsubscribed" in last_embed(inter).title
        assert bot.db.get_subscription(42) is None

    run_bot(test)


def test_daily_notification_sent_once(run_bot):
    async def test(bot):
        sent = []

        class FakeUser:
            async def send(self, **kwargs):
                sent.append(kwargs)

        bot.get_user = lambda user_id: FakeUser()
        bot.db.set_default_city(42, "London, United Kingdom", "Europe/London", "51.52,-0.11")
        bot.db.subscribe(42, 777, "00:00")  # due right away

        cog = bot.get_cog("Notifications")
        await cog._maybe_notify(bot.db.get_subscription(42))
        await cog._maybe_notify(bot.db.get_subscription(42))  # same day -> skipped
        assert len(sent) == 1
        assert "Today in" in sent[0]["embed"].title
        assert bot.db.get_subscription(42).last_sent is not None
        assert bot.db.get_history(42)[0].command == "daily-update"

    run_bot(test)


class ClosedDMs:
    async def send(self, **kwargs):
        raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"),
                                "Cannot send messages to this user")


class FakeGuild:
    def __init__(self, members):
        self.members = members  # user_id -> can view the channel

    def get_member(self, user_id):
        return user_id if user_id in self.members else None

    async def fetch_member(self, user_id):
        raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Unknown Member")


def make_channel(guild, posted):
    class Channel(discord.abc.Messageable):
        async def _get_channel(self):
            return self

        def permissions_for(self, member):
            return SimpleNamespace(view_channel=guild.members[member])

        async def send(self, **kwargs):
            posted.append(kwargs)

    channel = Channel()
    channel.guild = guild
    return channel


def _setup_closed_dms(bot, members, posted):
    bot.get_user = lambda user_id: ClosedDMs()
    bot.get_channel = lambda channel_id: make_channel(FakeGuild(members), posted)
    bot.db.set_default_city(42, "London, United Kingdom", "Europe/London")
    bot.db.subscribe(42, 777, "00:00")


def test_daily_notification_falls_back_to_channel(run_bot):
    async def test(bot):
        posted = []
        _setup_closed_dms(bot, {42: True}, posted)
        await bot.get_cog("Notifications")._maybe_notify(bot.db.get_subscription(42))
        assert len(posted) == 1 and posted[0]["content"] == "<@42>"

    run_bot(test)


def test_no_channel_post_after_user_left_or_lost_access(run_bot):
    async def test(bot):
        for members in ({}, {42: False}):  # left the server / can't see the channel
            posted = []
            _setup_closed_dms(bot, members, posted)
            await bot.get_cog("Notifications")._maybe_notify(bot.db.get_subscription(42))
            assert posted == []
            assert bot.db.get_subscription(42).channel_id is None  # fallback removed

    run_bot(test)


def test_subscribe_from_dm_stores_no_channel(run_bot):
    async def test(bot):
        await cmd(bot, "Preferences", "setcity")(interaction(bot), city="London")
        inter = interaction(bot)
        inter.guild_id = None
        await cmd(bot, "Notifications", "subscribe")(inter, time="09:00")
        assert bot.db.get_subscription(42).channel_id is None

    run_bot(test)


# ----------------------------------------------------------- pure helpers
def test_parse_time():
    assert notif.parse_time("8:05") == "08:05"
    assert notif.parse_time(" 23.59 ") == "23:59"
    for bad in ("24:00", "12:60", "noon", "", None, "1205"):
        assert notif.parse_time(bad) is None


def make_sub(notify_time="08:00", last_sent=None, city="London, United Kingdom"):
    return Subscription(1, None, notify_time, last_sent, city, None, "Europe/London", "metric")


def test_is_due():
    morning = datetime(2025, 12, 11, 8, 30, tzinfo=timezone.utc)
    assert notif.is_due(make_sub("08:00"), morning)
    assert notif.is_due(make_sub("08:30"), morning)
    assert not notif.is_due(make_sub("09:00"), morning)
    assert not notif.is_due(make_sub("08:00", last_sent="2025-12-11"), morning)
    assert notif.is_due(make_sub("08:00", last_sent="2025-12-10"), morning)
    assert not notif.is_due(make_sub(city=None), morning)


def test_now_in_handles_bad_zone():
    assert notif.now_in("Europe/Bucharest").tzinfo is not None
    assert notif.now_in("Not/AZone").utcoffset().total_seconds() == 0
