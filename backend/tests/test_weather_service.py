from unittest.mock import AsyncMock, patch

import pytest

from app.schemas.weather import WeatherLocation
from app.services.weather_service import (
    WeatherService,
    _parse_met_no_payload,
    describe_wmo_code,
)
from app.schemas.weather import WeatherLocation


def test_met_no_fallback_parser():
    loc = WeatherLocation(name="Bengaluru", country="India", latitude=12.97, longitude=77.59)
    sample = {
        "properties": {
            "timeseries": [
                {
                    "time": "2026-12-30T10:00:00Z",
                    "data": {
                        "instant": {"details": {"air_temperature": 27.4, "relative_humidity": 48.0, "wind_speed": 3.5}},
                        "next_1_hours": {"summary": {"symbol_code": "partlycloudy_day"}},
                    },
                },
                {
                    "time": "2026-12-30T16:00:00Z",
                    "data": {
                        "instant": {"details": {"air_temperature": 23.0, "relative_humidity": 60.0, "wind_speed": 2.0}},
                        "next_6_hours": {"summary": {"symbol_code": "clearsky_night"}},
                    },
                },
            ]
        }
    }
    parsed = _parse_met_no_payload(loc, sample, forecast_days=5, ambiguous=[])
    assert parsed.location.name == "Bengaluru"
    assert parsed.current_temperature_c == 27.4
    assert parsed.humidity_percent == 48
    assert parsed.wind_speed_kmh == 12.6
    assert parsed.condition == "Partly cloudy"
    assert parsed.source == "MET Norway (fallback)"
    assert len(parsed.daily_forecast) == 1


def test_wmo_code_descriptions():
    assert describe_wmo_code(0) == "Clear sky"
    assert "Thunderstorm" in describe_wmo_code(95)


@pytest.mark.asyncio
async def test_weather_service_handles_invalid_city():
    svc = WeatherService()
    with patch.object(svc, "geocode_city", new=AsyncMock(return_value=[])):
        with pytest.raises(Exception) as exc_info:
            await svc.get_weather("InvalidCityXYZ123")
        assert "not be found" in str(exc_info.value)


@pytest.mark.asyncio
async def test_weather_service_detects_ambiguous_cities():
    svc = WeatherService()
    fake_locations = [
        WeatherLocation(name="Springfield", country="United States", admin1="Illinois", latitude=39.8, longitude=-89.6),
        WeatherLocation(name="Springfield", country="United States", admin1="Missouri", latitude=37.2, longitude=-93.3),
    ]
    fake_forecast = {
        "current": {
            "temperature_2m": 24.5,
            "apparent_temperature": 25.0,
            "relative_humidity_2m": 60,
            "weather_code": 2,
            "wind_speed_10m": 12.0,
            "time": "2026-12-27T12:00",
        },
        "daily": {
            "time": ["2026-12-27"],
            "weather_code": [2],
            "temperature_2m_max": [27.0],
            "temperature_2m_min": [18.0],
            "precipitation_probability_max": [20],
            "wind_speed_10m_max": [18.0],
        },
    }

    class DummyResp:
        def raise_for_status(self):
            return None

        def json(self):
            return fake_forecast

    class DummyClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, *args, **kwargs):
            return DummyResp()

    with patch.object(svc, "geocode_city", new=AsyncMock(return_value=fake_locations)):
        with patch("app.services.weather_service.httpx.AsyncClient", return_value=DummyClient()):
            res = await svc.get_weather("Springfield", forecast_days=1)
            assert res.current_temperature_c == 24.5
            assert res.condition == "Partly cloudy"
            assert len(res.ambiguous_matches) == 1
