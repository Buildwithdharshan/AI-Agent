from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.exceptions import AppError, ServiceUnavailableError
from app.schemas.weather import ForecastDay, WeatherLocation, WeatherResponse

logger = logging.getLogger(__name__)

# WMO Weather interpretation codes used by Open-Meteo
WMO_WEATHER_CODES: dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Foggy",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def describe_wmo_code(code: int | None) -> str:
    if code is None:
        return "Unknown"
    return WMO_WEATHER_CODES.get(int(code), f"Weather code {code}")


class WeatherService:
    """Weather lookup powered by Open-Meteo Geocoding and Forecast APIs (no API key required)."""

    def __init__(self) -> None:
        self.settings = get_settings()

    async def geocode_city(self, city: str, count: int = 5) -> list[WeatherLocation]:
        city_clean = city.strip()
        if len(city_clean) < 2:
            raise AppError("Please provide a valid city name.", status_code=422, code="invalid_city")

        params = {"name": city_clean, "count": count, "language": "en", "format": "json"}
        try:
            async with httpx.AsyncClient(timeout=self.settings.weather_timeout_seconds) as client:
                response = await client.get(self.settings.open_meteo_geocoding_url, params=params)
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as exc:
            raise ServiceUnavailableError(
                f"Unable to reach Open-Meteo Geocoding API: {exc}",
                code="weather_api_unavailable",
            ) from exc

        results = payload.get("results") or []
        return [
            WeatherLocation(
                name=item["name"],
                country=item.get("country"),
                admin1=item.get("admin1"),
                latitude=item["latitude"],
                longitude=item["longitude"],
                timezone=item.get("timezone"),
            )
            for item in results
            if "name" in item and "latitude" in item and "longitude" in item
        ]

    async def get_weather(self, city: str, forecast_days: int = 5) -> WeatherResponse:
        forecast_days = max(1, min(int(forecast_days), 7))
        locations = await self.geocode_city(city, count=5)
        if not locations:
            raise AppError(
                f"City '{city.strip()}' could not be found. Please check the spelling or include the country name.",
                status_code=404,
                code="city_not_found",
            )

        selected = locations[0]
        # Track distinct alternate locations so UI/assistant can mention ambiguity
        ambiguous = [
            loc
            for loc in locations[1:]
            if loc.name.lower() == selected.name.lower()
            and (loc.country != selected.country or loc.admin1 != selected.admin1)
        ][:3]

        params: dict[str, Any] = {
            "latitude": selected.latitude,
            "longitude": selected.longitude,
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_speed_10m_max",
            "forecast_days": forecast_days,
            "timezone": "auto",
        }
        try:
            async with httpx.AsyncClient(timeout=self.settings.weather_timeout_seconds) as client:
                response = await client.get(self.settings.open_meteo_forecast_url, params=params)
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as exc:
            raise ServiceUnavailableError(
                f"Unable to reach Open-Meteo Forecast API: {exc}",
                code="weather_api_unavailable",
            ) from exc

        current = payload.get("current") or {}
        daily = payload.get("daily") or {}
        daily_dates = daily.get("time") or []

        forecast: list[ForecastDay] = []
        for idx, day_str in enumerate(daily_dates):
            w_code = int((daily.get("weather_code") or [0])[idx] or 0)
            forecast.append(
                ForecastDay(
                    date=day_str,
                    weather_code=w_code,
                    condition=describe_wmo_code(w_code),
                    temp_max_c=_safe_index(daily.get("temperature_2m_max"), idx),
                    temp_min_c=_safe_index(daily.get("temperature_2m_min"), idx),
                    precipitation_probability_max=_safe_index(
                        daily.get("precipitation_probability_max"), idx
                    ),
                    wind_speed_max_kmh=_safe_index(daily.get("wind_speed_10m_max"), idx),
                )
            )

        current_code = int(current.get("weather_code") or 0)
        return WeatherResponse(
            location=selected,
            current_temperature_c=float(current.get("temperature_2m", 0.0)),
            apparent_temperature_c=current.get("apparent_temperature"),
            humidity_percent=current.get("relative_humidity_2m"),
            wind_speed_kmh=float(current.get("wind_speed_10m", 0.0)),
            weather_code=current_code,
            condition=describe_wmo_code(current_code),
            observed_at=current.get("time"),
            daily_forecast=forecast,
            ambiguous_matches=ambiguous,
        )


def _safe_index(items: list[Any] | None, idx: int) -> Any:
    if not items or idx >= len(items):
        return None
    return items[idx]


weather_service = WeatherService()
