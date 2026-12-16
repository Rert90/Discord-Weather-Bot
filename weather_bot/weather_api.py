"""Async client for the WeatherAPI.com REST API (https://www.weatherapi.com/docs/).

One free API key covers everything the bot needs: current weather, a 3-day
forecast, air quality, severe weather alerts, local time and city autocomplete.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

import aiohttp

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.weatherapi.com/v1"
MAX_FORECAST_DAYS = 3  # free plan limit, and what the project asks for
_IP_LIKE_RE = re.compile(r"[0-9a-f.:\[\]%/]+")

# WeatherAPI error codes -> message shown to the user
_ERROR_MESSAGES = {
    1002: "The weather service API key is missing. Please contact the bot owner.",
    1003: "Please provide a city name.",
    1006: "I couldn't find that city. Check the spelling or try adding the country "
          "(e.g. `Paris, France`).",
    2006: "The weather service API key is invalid. Please contact the bot owner.",
    2007: "The weather service quota was exceeded. Please try again later.",
    2008: "The weather service API key has been disabled. Please contact the bot owner.",
    2009: "This weather feature is not available on the bot's API plan.",
}


class WeatherAPIError(Exception):
    """Base error. ``user_message`` is safe to show in Discord."""

    def __init__(self, user_message: str, *, code: int | None = None,
                 status: int | None = None) -> None:
        super().__init__(user_message)
        self.user_message = user_message
        self.code = code
        self.status = status


class CityNotFoundError(WeatherAPIError):
    """The query didn't match any location."""


class WeatherServiceUnavailable(WeatherAPIError):
    """Network problems, timeouts or 5xx responses."""


class WeatherAPIClient:
    def __init__(self, api_key: str, *, base_url: str = DEFAULT_BASE_URL,
                 session: aiohttp.ClientSession | None = None,
                 cache_ttl: float = 300, timeout: float = 10) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.cache_ttl = cache_ttl
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session = session
        self._owns_session = session is None
        self._cache: dict[tuple, tuple[float, Any]] = {}

    # ------------------------------------------------------------- lifecycle
    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
            self._owns_session = True
        return self._session

    async def close(self) -> None:
        if self._owns_session and self._session is not None and not self._session.closed:
            await self._session.close()

    async def __aenter__(self) -> "WeatherAPIClient":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    # ---------------------------------------------------------------- public
    async def current(self, city: str) -> dict:
        """Current conditions (includes air quality)."""
        return await self._request("current.json", {"q": _clean(city), "aqi": "yes"})

    async def forecast(self, city: str, days: int = MAX_FORECAST_DAYS) -> dict:
        """Forecast for ``days`` days (includes current conditions, AQI and alerts)."""
        days = max(1, min(int(days), MAX_FORECAST_DAYS))
        return await self._request(
            "forecast.json",
            {"q": _clean(city), "days": str(days), "aqi": "yes", "alerts": "yes"},
        )

    async def alerts(self, city: str) -> tuple[dict, list[dict]]:
        """Returns ``(location, alerts)``."""
        data = await self.forecast(city, days=1)
        alerts = (data.get("alerts") or {}).get("alert") or []
        return data["location"], _dedupe_alerts(alerts)

    async def timezone(self, city: str) -> dict:
        """Location info: name, country, tz_id, localtime, localtime_epoch..."""
        data = await self._request("timezone.json", {"q": _clean(city)})
        return data["location"]

    async def search(self, query: str, timeout: float = 2.5) -> list[dict]:
        """City autocomplete. Never raises: returns [] on any problem."""
        query = query.strip()
        if len(query) < 2:
            return []
        try:
            data = await asyncio.wait_for(
                self._request("search.json", {"q": query}), timeout=timeout
            )
        except (WeatherAPIError, asyncio.TimeoutError):
            return []
        return data if isinstance(data, list) else []

    def clear_cache(self) -> None:
        self._cache.clear()

    # --------------------------------------------------------------- private
    async def _request(self, endpoint: str, params: dict[str, str]) -> Any:
        key = (endpoint, tuple(sorted((k, v.lower()) for k, v in params.items())))
        cached = self._cache.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]

        session = await self._get_session()
        url = f"{self.base_url}/{endpoint}"
        try:
            async with session.get(url, params={"key": self.api_key, **params},
                                   timeout=self._timeout, allow_redirects=False) as resp:
                try:
                    data = await resp.json(content_type=None)
                except (aiohttp.ContentTypeError, ValueError):
                    data = None
                status = resp.status
        except asyncio.TimeoutError as exc:
            raise WeatherServiceUnavailable(
                "The weather service took too long to respond. Please try again."
            ) from exc
        except aiohttp.ClientError as exc:
            # Only the exception type: some aiohttp errors embed the full URL,
            # which contains the API key.
            log.warning("Network error calling %s: %s", endpoint, type(exc).__name__)
            raise WeatherServiceUnavailable(
                "I couldn't reach the weather service. Please try again in a moment."
            ) from exc

        if status != 200 or data is None or (isinstance(data, dict) and "error" in data):
            raise _to_error(status, data, endpoint)

        if self.cache_ttl > 0:
            self._cache[key] = (time.monotonic() + self.cache_ttl, data)
            if len(self._cache) > 512:  # keep memory bounded
                self._purge_cache()
        return data

    def _purge_cache(self) -> None:
        now = time.monotonic()
        for k in [k for k, (exp, _) in self._cache.items() if exp <= now]:
            del self._cache[k]
        while len(self._cache) > 512:
            self._cache.pop(next(iter(self._cache)))


def _clean(city: str) -> str:
    city = (city or "").strip()
    if not city:
        raise CityNotFoundError(_ERROR_MESSAGES[1003], code=1003)
    if len(city) > 100:
        raise CityNotFoundError("That city name is too long.", code=1006)
    if _is_forbidden_query(city):
        raise CityNotFoundError("Please type a city name.", code=1006)
    return city


def _is_forbidden_query(query: str) -> bool:
    """Blocks WeatherAPI lookups that aren't about a city.

    ``auto:ip`` would geolocate the machine running the bot (revealing where it
    is hosted) and bare IP addresses turn the bot into an IP geolocation tool.
    """
    lowered = query.lower()
    if lowered.startswith("auto:"):
        return True
    # Anything that *looks* like an IP (v4, v6, with port, zero-padded, bracketed...)
    # is rejected by shape, so we don't depend on Python's IP parser agreeing
    # with WeatherAPI's. City names always contain letters outside a-f, and
    # "lat,lon" coordinates contain a comma, so neither matches.
    candidate = lowered.split("%", 1)[0]  # drop an IPv6 zone id like "%eth0"
    return bool(_IP_LIKE_RE.fullmatch(candidate)) and bool(re.search(r"[\d:]", candidate))


def _to_error(status: int, data: Any, endpoint: str) -> WeatherAPIError:
    err = data.get("error") if isinstance(data, dict) else None
    code = err.get("code") if isinstance(err, dict) else None
    api_msg = err.get("message") if isinstance(err, dict) else None
    log.info("WeatherAPI %s -> HTTP %s, code=%s, message=%s", endpoint, status, code, api_msg)

    if code in (1003, 1006):
        return CityNotFoundError(_ERROR_MESSAGES[code], code=code, status=status)
    if code in _ERROR_MESSAGES:
        return WeatherAPIError(_ERROR_MESSAGES[code], code=code, status=status)
    if status >= 500 or code == 9999:
        return WeatherServiceUnavailable(
            "The weather service is having problems right now. Please try again later.",
            code=code, status=status,
        )
    if status == 400:
        return CityNotFoundError(_ERROR_MESSAGES[1006], code=code, status=status)
    return WeatherAPIError(
        "Something went wrong while fetching the weather. Please try again later.",
        code=code, status=status,
    )


def _dedupe_alerts(alerts: list[dict]) -> list[dict]:
    """WeatherAPI often repeats the same alert (e.g. once per language/area)."""
    seen: set[tuple] = set()
    unique = []
    for alert in alerts:
        key = (alert.get("event") or alert.get("headline"), alert.get("effective"),
               alert.get("expires"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(alert)
    return unique
