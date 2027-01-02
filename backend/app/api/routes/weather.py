from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.api.deps import TenantContext, get_optional_tenant_context
from app.core.config import get_settings
from app.schemas.weather import WeatherResponse
from app.services.weather_service import weather_service

router = APIRouter(prefix="/weather", tags=["Weather"])


@router.get("", response_model=WeatherResponse)
async def lookup_weather(
    city: str = Query(..., min_length=2, max_length=120, description="City name, e.g. Chennai"),
    days: int = Query(default=5, ge=1, le=7, description="Forecast days (1-7)"),
    _ctx: TenantContext | None = Depends(get_optional_tenant_context),
) -> WeatherResponse:
    return await weather_service.get_weather(city=city, forecast_days=days)


@router.get("/current")
async def get_current_weather(
    city: str | None = Query(default=None, max_length=120),
    _ctx: TenantContext | None = Depends(get_optional_tenant_context),
) -> dict[str, Any]:
    target = (city or get_settings().default_city).strip()
    w = await weather_service.get_weather(city=target, forecast_days=1)
    return {
        "kind": "current",
        "location": w.location.model_dump(),
        "current_temperature_c": w.current_temperature_c,
        "apparent_temperature_c": w.apparent_temperature_c,
        "humidity_percent": w.humidity_percent,
        "wind_speed_kmh": w.wind_speed_kmh,
        "weather_code": w.weather_code,
        "condition": w.condition,
        "observed_at": w.observed_at,
        "ambiguous_matches": [m.model_dump() for m in w.ambiguous_matches],
        "source": w.source,
    }


@router.get("/forecast")
async def get_weather_forecast(
    city: str | None = Query(default=None, max_length=120),
    days: int = Query(default=7, ge=1, le=7),
    _ctx: TenantContext | None = Depends(get_optional_tenant_context),
) -> dict[str, Any]:
    target = (city or get_settings().default_city).strip()
    w = await weather_service.get_weather(city=target, forecast_days=days)
    return {
        "kind": "forecast",
        "location": w.location.model_dump(),
        "days": days,
        "daily_forecast": [d.model_dump() for d in w.daily_forecast],
        "source": w.source,
    }
