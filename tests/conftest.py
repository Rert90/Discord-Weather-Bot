"""Shared fixtures: sample WeatherAPI payloads (shape taken from the API docs)."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from weather_bot.database import Database  # noqa: E402

LOCATION = {
    "name": "London", "region": "City of London, Greater London",
    "country": "United Kingdom", "lat": 51.52, "lon": -0.11,
    "tz_id": "Europe/London", "localtime_epoch": 1765450800,
    "localtime": "2025-12-11 11:00",
}

CURRENT = {
    "last_updated": "2025-12-11 10:45", "temp_c": 8.3, "temp_f": 46.9, "is_day": 1,
    "condition": {"text": "Light rain", "icon": "//cdn.weatherapi.com/weather/64x64/day/296.png",
                  "code": 1183},
    "wind_mph": 11.9, "wind_kph": 19.1, "wind_degree": 230, "wind_dir": "SW",
    "pressure_mb": 1012.0, "pressure_in": 29.88, "precip_mm": 0.4, "precip_in": 0.02,
    "humidity": 87, "cloud": 75, "feelslike_c": 5.4, "feelslike_f": 41.7,
    "vis_km": 10.0, "vis_miles": 6.0, "uv": 0.6, "gust_mph": 17.4, "gust_kph": 28.0,
    "air_quality": {"co": 230.3, "no2": 21.5, "o3": 45.1, "so2": 3.2,
                    "pm2_5": 7.8, "pm10": 11.2, "us-epa-index": 1, "gb-defra-index": 1},
}


def _day(date: str, code: int, text: str, max_c: float, min_c: float) -> dict:
    return {
        "date": date,
        "day": {
            "maxtemp_c": max_c, "maxtemp_f": max_c * 9 / 5 + 32,
            "mintemp_c": min_c, "mintemp_f": min_c * 9 / 5 + 32,
            "avgtemp_c": (max_c + min_c) / 2, "maxwind_kph": 24.5, "maxwind_mph": 15.2,
            "totalprecip_mm": 3.1, "totalprecip_in": 0.12, "avghumidity": 85,
            "daily_chance_of_rain": 80, "daily_chance_of_snow": 0, "uv": 1.0,
            "condition": {"text": text, "code": code,
                          "icon": "//cdn.weatherapi.com/weather/64x64/day/176.png"},
        },
        "astro": {"sunrise": "07:58 AM", "sunset": "03:51 PM"},
    }


ALERT = {
    "headline": "Met Office yellow wind warning", "msgtype": "Alert",
    "severity": "Moderate", "urgency": "Expected", "areas": "London & South East England",
    "category": "Met", "certainty": "Likely", "event": "Yellow wind warning",
    "note": "", "effective": "2025-12-11T09:00:00+00:00",
    "expires": "2025-12-11T21:00:00+00:00",
    "desc": "Strong winds may cause some travel disruption. " * 5,
    "instruction": "Secure loose objects.",
}


@pytest.fixture
def current_data() -> dict:
    return {"location": copy.deepcopy(LOCATION), "current": copy.deepcopy(CURRENT)}


@pytest.fixture
def forecast_data() -> dict:
    return {
        "location": copy.deepcopy(LOCATION),
        "current": copy.deepcopy(CURRENT),
        "forecast": {"forecastday": [
            _day("2025-12-11", 1183, "Light rain", 9.1, 4.2),
            _day("2025-12-12", 1003, "Partly cloudy", 7.0, 2.5),
            _day("2025-12-13", 1213, "Light snow", 1.5, -2.0),
        ]},
        "alerts": {"alert": [copy.deepcopy(ALERT), copy.deepcopy(ALERT)]},
    }


@pytest.fixture
def location() -> dict:
    return copy.deepcopy(LOCATION)


@pytest.fixture
def alert() -> dict:
    return copy.deepcopy(ALERT)


@pytest.fixture
def db():
    database = Database(":memory:")
    yield database
    database.close()
