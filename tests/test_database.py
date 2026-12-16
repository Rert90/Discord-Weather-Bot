from datetime import datetime, timedelta, timezone

import pytest

from weather_bot.database import Database


def test_defaults_for_unknown_user(db):
    prefs = db.get_preferences(1)
    assert prefs.default_city is None
    assert prefs.units == "metric"
    assert prefs.city_query is None


def test_set_city_and_units(db):
    db.set_default_city(1, "London, United Kingdom", "Europe/London", "51.52,-0.11")
    db.set_units(1, "IMPERIAL")
    prefs = db.get_preferences(1)
    assert prefs.default_city == "London, United Kingdom"
    assert prefs.timezone == "Europe/London"
    assert prefs.city_query == "51.52,-0.11"
    assert prefs.units == "imperial"
    # other users are not affected
    assert db.get_preferences(2).default_city is None


def test_city_query_falls_back_to_name(db):
    db.set_default_city(1, "Iasi, Romania")
    assert db.get_preferences(1).city_query == "Iasi, Romania"


def test_invalid_values_rejected(db):
    with pytest.raises(ValueError):
        db.set_units(1, "kelvin")
    with pytest.raises(ValueError):
        db.set_default_city(1, "   ")


def test_history_order_limit_and_stats(db):
    base = datetime(2025, 12, 1, 12, 0, tzinfo=timezone.utc)
    cities = ["London", "Paris", "London", "Iasi", "London", "Paris"]
    for i, city in enumerate(cities):
        db.log_command(1, "weather", city, when=base + timedelta(minutes=i))
    db.log_command(1, "weather", "Atlantis", success=False, when=base + timedelta(hours=1))
    db.log_command(2, "weather", "Tokyo", when=base)

    history = db.get_history(1, limit=3)
    assert [h.city for h in history] == ["Atlantis", "Paris", "London"]
    assert history[0].success is False
    assert history[0].queried_at.tzinfo is not None
    assert db.count_history(1) == 7
    assert db.top_cities(1, 2) == [("London", 3), ("Paris", 2)]  # failures ignored

    assert db.clear_history(1) == 7
    assert db.get_history(1) == []
    assert db.count_history(2) == 1


def test_subscriptions(db):
    db.set_default_city(5, "Iasi, Romania", "Europe/Bucharest", "47.17,27.6")
    assert db.subscribe(5, 999, "07:30") is True
    assert db.subscribe(5, 1000, "08:15") is False  # update, not a duplicate

    sub = db.get_subscription(5)
    assert (sub.channel_id, sub.notify_time, sub.last_sent) == (1000, "08:15", None)
    assert sub.default_city == "Iasi, Romania"
    assert sub.timezone == "Europe/Bucharest"
    assert sub.city_query == "47.17,27.6"

    db.mark_sent(5, "2025-12-11")
    assert db.get_subscription(5).last_sent == "2025-12-11"
    assert len(db.all_subscriptions()) == 1

    assert db.unsubscribe(5) is True
    assert db.unsubscribe(5) is False
    assert db.get_subscription(5) is None


def test_data_persists_on_disk(tmp_path):
    path = str(tmp_path / "bot.db")
    first = Database(path)
    first.set_default_city(1, "Berlin, Germany")
    first.log_command(1, "forecast", "Berlin, Germany")
    first.close()

    second = Database(path)
    assert second.get_preferences(1).default_city == "Berlin, Germany"
    assert second.count_history(1) == 1
    second.close()
