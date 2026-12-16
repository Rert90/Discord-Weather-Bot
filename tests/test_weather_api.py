"""Tests the API client against a local fake WeatherAPI server (no internet needed)."""

import asyncio

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from weather_bot.weather_api import (
    CityNotFoundError,
    WeatherAPIClient,
    WeatherAPIError,
    WeatherServiceUnavailable,
)

KEY = "test-key"


def make_app(current, forecast, location, calls):
    async def handler(request: web.Request) -> web.Response:
        endpoint = request.match_info["endpoint"]
        calls.append((endpoint, dict(request.query)))
        q = request.query.get("q", "")
        if request.query.get("key") != KEY:
            return web.json_response({"error": {"code": 2006, "message": "API key is invalid."}},
                                     status=401)
        if q == "boom":
            return web.Response(status=503, text="Service Unavailable")
        if q == "quota":
            return web.json_response({"error": {"code": 2007, "message": "quota"}}, status=403)
        if q.lower() == "atlantis":
            return web.json_response(
                {"error": {"code": 1006, "message": "No matching location found."}}, status=400)
        if endpoint == "current.json":
            return web.json_response(current)
        if endpoint == "forecast.json":
            days = int(request.query["days"])
            data = dict(forecast)
            data["forecast"] = {"forecastday": forecast["forecast"]["forecastday"][:days]}
            return web.json_response(data)
        if endpoint == "timezone.json":
            return web.json_response({"location": location})
        if endpoint == "search.json":
            return web.json_response([{"id": 2801268, "name": "London",
                                       "region": "City of London, Greater London",
                                       "country": "United Kingdom"}])
        return web.json_response({"error": {"code": 1005, "message": "bad url"}}, status=400)

    app = web.Application()
    app.router.add_get("/v1/{endpoint}", handler)
    return app


@pytest.fixture
def run_with_client(current_data, forecast_data, location):
    def runner(test, key=KEY, cache_ttl=300):
        calls = []

        async def main():
            server = TestServer(make_app(current_data, forecast_data, location, calls))
            await server.start_server()
            client = WeatherAPIClient(key, base_url=str(server.make_url("/v1")),
                                      cache_ttl=cache_ttl)
            try:
                await test(client, calls)
            finally:
                await client.close()
                await server.close()

        asyncio.run(main())
        return calls

    return runner


def test_current_forecast_timezone(run_with_client):
    async def test(client, calls):
        cur = await client.current("London")
        assert cur["current"]["temp_c"] == 8.3
        fc = await client.forecast("London", days=10)  # clamped to 3
        assert len(fc["forecast"]["forecastday"]) == 3
        loc = await client.timezone("London")
        assert loc["tz_id"] == "Europe/London"

        forecast_call = next(q for e, q in calls if e == "forecast.json")
        assert forecast_call["days"] == "3"
        assert forecast_call["alerts"] == "yes" and forecast_call["aqi"] == "yes"
        assert forecast_call["key"] == KEY

    run_with_client(test)


def test_alerts_are_deduplicated(run_with_client):
    async def test(client, calls):
        loc, alerts = await client.alerts("London")
        assert loc["name"] == "London"
        assert len(alerts) == 1  # the fixture contains the same alert twice

    run_with_client(test)


def test_unknown_city(run_with_client):
    async def test(client, calls):
        with pytest.raises(CityNotFoundError) as info:
            await client.current("Atlantis")
        assert "couldn't find" in info.value.user_message

    run_with_client(test)


def test_empty_city_is_rejected_without_request(run_with_client):
    async def test(client, calls):
        with pytest.raises(CityNotFoundError):
            await client.current("   ")
        assert calls == []

    run_with_client(test)


def test_non_city_queries_are_rejected_without_request(run_with_client):
    async def test(client, calls):
        for query in ("auto:ip", "AUTO:IP", "8.8.8.8", "2001:4860:4860::8888", "[::1]",
                      "008.008.008.008", "8.8.8.8:80", "[::1]:443", "fe80::1%eth0",
                      "134744072", "10.0.0.0/8"):
            with pytest.raises(CityNotFoundError):
                await client.current(query)
        assert calls == []
        await client.current("id:2801268")  # autocomplete values still work
        await client.current("51.52,-0.11")  # stored default city coordinates too
        await client.current("Ada")  # a real city made only of hex letters
        assert len(calls) == 3

    run_with_client(test)


def test_invalid_key_and_quota(run_with_client):
    async def bad_key(client, calls):
        with pytest.raises(WeatherAPIError) as info:
            await client.current("London")
        assert not isinstance(info.value, CityNotFoundError)
        assert "API key is invalid" in info.value.user_message

    run_with_client(bad_key, key="wrong")

    async def quota(client, calls):
        with pytest.raises(WeatherAPIError, match="quota"):
            await client.current("quota")

    run_with_client(quota)


def test_server_error(run_with_client):
    async def test(client, calls):
        with pytest.raises(WeatherServiceUnavailable):
            await client.current("boom")

    run_with_client(test)


def test_network_error():
    async def main():
        # nothing listens on port 9 (discard) on localhost
        client = WeatherAPIClient(KEY, base_url="http://127.0.0.1:9/v1", timeout=3)
        try:
            with pytest.raises(WeatherServiceUnavailable):
                await client.current("London")
        finally:
            await client.close()

    asyncio.run(main())


def test_cache(run_with_client):
    async def test(client, calls):
        await client.current("London")
        await client.current("london")  # same query, different case
        assert len(calls) == 1
        client.clear_cache()
        await client.current("London")
        assert len(calls) == 2

    run_with_client(test)

    async def no_cache(client, calls):
        await client.current("London")
        await client.current("London")
        assert len(calls) == 2

    run_with_client(no_cache, cache_ttl=0)


def test_errors_are_not_cached(run_with_client):
    async def test(client, calls):
        for _ in range(2):
            with pytest.raises(CityNotFoundError):
                await client.current("Atlantis")
        assert len(calls) == 2

    run_with_client(test)


def test_search(run_with_client):
    async def test(client, calls):
        assert await client.search("L") == []  # too short, no request
        results = await client.search("Lond")
        assert results[0]["id"] == 2801268
        assert await client.search("Atlantis") == []  # errors -> empty list

    run_with_client(test)
