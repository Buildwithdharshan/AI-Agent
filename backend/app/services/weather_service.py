from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.exceptions import AppError, ServiceUnavailableError
from app.schemas.weather import ForecastDay, WeatherLocation, WeatherResponse

logger = logging.getLogger(__name__)

# In-memory TTL caches so repeated lookups avoid redundant network latency
_GEOCODE_CACHE_TTL_SECONDS = 24 * 60 * 60  # 24 hours
_WEATHER_CACHE_TTL_SECONDS = 5 * 60  # 5 minutes

_REQUEST_HEADERS = {"User-Agent": "AgenticAIAssistant/1.0 (Open-Meteo client)"}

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


_MET_NO_FORECAST_URL = "https://api.met.no/weatherapi/locationforecast/2.0/compact"


def _met_symbol_to_wmo_and_label(symbol_code: str | None) -> tuple[int, str]:
    """Map MET Norway symbol_code (e.g. 'partlycloudy_day') to approximate WMO code & readable label."""
    s = (symbol_code or "").lower()
    if "thunder" in s:
        return 95, "Thunderstorm"
    if "heavyrain" in s:
        return 65, "Heavy rain"
    if "lightrain" in s or "drizzle" in s:
        return 51, "Light rain"
    if "rainshowers" in s:
        return 80, "Rain showers"
    if "rain" in s:
        return 63, "Moderate rain"
    if "snow" in s or "sleet" in s:
        return 73, "Snow"
    if "fog" in s:
        return 45, "Foggy"
    if "partlycloudy" in s:
        return 2, "Partly cloudy"
    if "fair" in s:
        return 1, "Mainly clear"
    if "cloudy" in s:
        return 3, "Overcast"
    if "clearsky" in s:
        return 0, "Clear sky"
    return 0, "Clear"


def _parse_met_no_payload(
    selected: WeatherLocation,
    payload: dict[str, Any],
    forecast_days: int,
    ambiguous: list[WeatherLocation],
) -> WeatherResponse:
    """Parse MET Norway compact timeseries response into our standard WeatherResponse schema."""
    timeseries = (payload.get("properties") or {}).get("timeseries") or []
    if not timeseries:
        raise ServiceUnavailableError(
            "I couldn't reach the weather service right now. Please try again in a moment.",
            code="weather_fallback_empty",
        )

    now_entry = timeseries[0]
    now_data = now_entry.get("data") or {}
    instant = (now_data.get("instant") or {}).get("details") or {}
    next_1h = now_data.get("next_1_hours") or now_data.get("next_6_hours") or {}
    symbol = (next_1h.get("summary") or {}).get("symbol_code")
    w_code, condition = _met_symbol_to_wmo_and_label(symbol)

    temp_c = float(instant.get("air_temperature", 0.0))
    humidity = instant.get("relative_humidity")
    wind_ms = float(instant.get("wind_speed", 0.0))
    wind_kmh = round(wind_ms * 3.6, 1)

    # Aggregate daily min/max/wind/symbol from timeseries
    by_day: dict[str, list[dict[str, Any]]] = {}
    for entry in timeseries:
        ts = entry.get("time") or ""
        if len(ts) >= 10:
            by_day.setdefault(ts[:10], []).append(entry)

    daily_forecast: list[ForecastDay] = []
    for day_str in sorted(by_day.keys())[:forecast_days]:
        entries = by_day[day_str]
        temps = [
            float((e.get("data") or {}).get("instant", {}).get("details", {}).get("air_temperature"))
            for e in entries
            if (e.get("data") or {}).get("instant", {}).get("details", {}).get("air_temperature") is not None
        ]
        winds = [
            float((e.get("data") or {}).get("instant", {}).get("details", {}).get("wind_speed")) * 3.6
            for e in entries
            if (e.get("data") or {}).get("instant", {}).get("details", {}).get("wind_speed") is not None
        ]
        # Prefer midday symbol when available
        sym_entry = entries[len(entries) // 2].get("data") or {}
        sym_code = (
            (sym_entry.get("next_6_hours") or sym_entry.get("next_1_hours") or {})
            .get("summary", {})
            .get("symbol_code")
        )
        d_code, d_cond = _met_symbol_to_wmo_and_label(sym_code)
        daily_forecast.append(
            ForecastDay(
                date=day_str,
                weather_code=d_code,
                condition=d_cond,
                temp_max_c=round(max(temps), 1) if temps else None,
                temp_min_c=round(min(temps), 1) if temps else None,
                precipitation_probability_max=None,
                wind_speed_max_kmh=round(max(winds), 1) if winds else None,
            )
        )

    return WeatherResponse(
        location=selected,
        current_temperature_c=round(temp_c, 1),
        apparent_temperature_c=None,
        humidity_percent=round(float(humidity)) if humidity is not None else None,
        wind_speed_kmh=wind_kmh,
        weather_code=w_code,
        condition=condition,
        observed_at=now_entry.get("time"),
        daily_forecast=daily_forecast,
        ambiguous_matches=ambiguous,
        source="MET Norway (fallback)",
    )


class WeatherService:
    """Weather lookup powered by Open-Meteo Geocoding and Forecast APIs (no API key required)."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self._geocode_cache: dict[str, tuple[float, list[WeatherLocation]]] = {}
        self._weather_cache: dict[tuple[str, int], tuple[float, WeatherResponse]] = {}

    async def _get_json_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        params: dict[str, Any],
        label: str,
        attempts: int = 2,
    ) -> dict[str, Any]:
        last_exc: Exception | None = None
        last_reason = "network_error"
        for attempt in range(1, attempts + 1):
            try:
                response = await client.get(url, params=params, headers=_REQUEST_HEADERS)
                response.raise_for_status()
                return response.json()
            except httpx.TimeoutException as exc:
                last_exc = exc
                last_reason = "timeout"
                logger.warning(
                    "Weather %s attempt %d/%d timed out (%s) for %s",
                    label, attempt, attempts, type(exc).__name__, url,
                )
                if attempt < attempts:
                    await asyncio.sleep(0.5)
            except httpx.ConnectError as exc:
                last_exc = exc
                last_reason = "connect_error"
                logger.warning(
                    "Weather %s attempt %d/%d connection failed (%s: %s) for %s",
                    label, attempt, attempts, type(exc).__name__, exc, url,
                )
                if attempt < attempts:
                    await asyncio.sleep(0.5)
            except httpx.HTTPStatusError as exc:
                last_exc = exc
                status_code = exc.response.status_code
                last_reason = f"http_{status_code}"
                logger.error(
                    "Weather %s HTTP %d error for %s: %s",
                    label, status_code, url, exc.response.text[:250],
                )
                if status_code == 429:
                    raise ServiceUnavailableError(
                        "The weather service is busy right now (rate limit reached). Please try again in a minute.",
                        code=f"weather_{label}_rate_limited",
                    ) from exc
                break
            except (httpx.RemoteProtocolError, httpx.HTTPError, ValueError) as exc:
                last_exc = exc
                last_reason = type(exc).__name__
                logger.error("Weather %s error (%s: %s) for %s", label, type(exc).__name__, exc, url)
                break

        logger.error(
            "Weather %s failed after retries (reason=%s, exc=%s: %r)",
            label, last_reason, type(last_exc).__name__ if last_exc else "None", last_exc,
        )
        raise ServiceUnavailableError(
            "I couldn't reach the weather service right now. Please check your internet connection or try again in a moment.",
            code=f"weather_{label}_{last_reason}",
        ) from last_exc

    async def geocode_city(
        self,
        city: str,
        count: int = 5,
        client: httpx.AsyncClient | None = None,
    ) -> list[WeatherLocation]:
        city_clean = city.strip()
        if len(city_clean) < 2:
            raise AppError("Please provide a valid city name.", status_code=422, code="invalid_city")

        cache_key = city_clean.lower()
        cached = self._geocode_cache.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < _GEOCODE_CACHE_TTL_SECONDS:
            return cached[1][:count]

        params = {"name": city_clean, "count": max(count, 5), "language": "en", "format": "json"}
        if client is not None:
            payload = await self._get_json_with_retry(
                client, self.settings.open_meteo_geocoding_url, params, label="geocoding"
            )
        else:
            timeout = httpx.Timeout(self.settings.weather_timeout_seconds, connect=10.0)
            async with httpx.AsyncClient(timeout=timeout) as own_client:
                payload = await self._get_json_with_retry(
                    own_client, self.settings.open_meteo_geocoding_url, params, label="geocoding"
                )

        results = payload.get("results") or []
        locations = [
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
        if locations:
            self._geocode_cache[cache_key] = (time.monotonic(), locations)
        return locations[:count]

    async def get_weather(self, city: str, forecast_days: int = 5) -> WeatherResponse:
        forecast_days = max(1, min(int(forecast_days), 7))
        city_clean = city.strip()
        cache_key = (city_clean.lower(), forecast_days)

        cached = self._weather_cache.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < _WEATHER_CACHE_TTL_SECONDS:
            return cached[1]

        timeout = httpx.Timeout(self.settings.weather_timeout_seconds, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            locations = await self.geocode_city(city_clean, count=5, client=client)
            if not locations:
                raise AppError(
                    f"City '{city_clean}' could not be found. Please check the spelling or include the country name.",
                    status_code=404,
                    code="city_not_found",
                )

            selected = locations[0]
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
                payload = await self._get_json_with_retry(
                    client, self.settings.open_meteo_forecast_url, params, label="forecast"
                )
            except ServiceUnavailableError as primary_exc:
                logger.warning(
                    "Open-Meteo forecast failed (%s); attempting live MET Norway fallback for %s",
                    primary_exc.code,
                    selected.name,
                )
                try:
                    met_params = {
                        "lat": round(selected.latitude, 4),
                        "lon": round(selected.longitude, 4),
                    }
                    met_payload = await self._get_json_with_retry(
                        client, _MET_NO_FORECAST_URL, met_params, label="met_no_fallback", attempts=1
                    )
                    fallback_res = _parse_met_no_payload(selected, met_payload, forecast_days, ambiguous)
                    self._weather_cache[cache_key] = (time.monotonic(), fallback_res)
                    return fallback_res
                except Exception as fb_exc:
                    logger.error("MET Norway fallback also failed for %s: %s", selected.name, fb_exc)
                    raise primary_exc from fb_exc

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
        result = WeatherResponse(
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
        self._weather_cache[cache_key] = (time.monotonic(), result)
        return result


def _safe_index(items: list[Any] | None, idx: int) -> Any:
    if not items or idx >= len(items):
        return None
    return items[idx]


weather_service = WeatherService()
