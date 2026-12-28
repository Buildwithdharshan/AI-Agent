from __future__ import annotations

from pydantic import BaseModel, Field


class WeatherLocation(BaseModel):
    name: str
    country: str | None = None
    admin1: str | None = None
    latitude: float
    longitude: float
    timezone: str | None = None


class ForecastDay(BaseModel):
    date: str
    weather_code: int
    condition: str
    temp_max_c: float | None = None
    temp_min_c: float | None = None
    precipitation_probability_max: int | None = None
    wind_speed_max_kmh: float | None = None


class WeatherResponse(BaseModel):
    location: WeatherLocation
    current_temperature_c: float
    apparent_temperature_c: float | None = None
    humidity_percent: int | None = None
    wind_speed_kmh: float
    weather_code: int
    condition: str
    observed_at: str | None = None
    daily_forecast: list[ForecastDay] = Field(default_factory=list)
    ambiguous_matches: list[WeatherLocation] = Field(default_factory=list)
    source: str = "Open-Meteo"
