from unittest.mock import AsyncMock, patch

import pytest

from app.schemas.weather import WeatherLocation
from app.services.weather_service import WeatherService, describe_wmo_code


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
