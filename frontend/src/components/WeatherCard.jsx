import { useState } from 'react';
import {
  Cloud,
  CloudFog,
  CloudLightning,
  CloudRain,
  CloudSnow,
  Droplets,
  MapPin,
  Search,
  Sun,
  Thermometer,
  Wind,
  AlertCircle,
  Loader2,
} from 'lucide-react';
import { api } from '../lib/api';
import { formatShortDate, getWeatherEmojiKind } from '../lib/format';

function WeatherGlyph({ code, className = 'h-8 w-8' }) {
  const kind = getWeatherEmojiKind(code);
  if (kind === 'sun') return <Sun className={`${className} text-amber-400`} />;
  if (kind === 'rain') return <CloudRain className={`${className} text-sky-400`} />;
  if (kind === 'snow') return <CloudSnow className={`${className} text-cyan-300`} />;
  if (kind === 'storm') return <CloudLightning className={`${className} text-violet-400`} />;
  if (kind === 'fog') return <CloudFog className={`${className} text-slate-400`} />;
  return <Cloud className={`${className} text-slate-500 dark:text-slate-300`} />;
}

export function WeatherCard({ weather, compact = false }) {
  if (!weather) return null;
  const loc = weather.location || {};
  const place = [loc.name, loc.admin1, loc.country].filter(Boolean).join(', ');

  return (
    <div className="glass-card rounded-3xl p-5 sm:p-6 bg-gradient-to-br from-sky-500/[0.08] via-transparent to-[#8b5cf6]/[0.08]">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-1.5 text-xs font-medium text-teal-700 dark:text-[#01e5d4]">
            <MapPin className="h-3.5 w-3.5" />
            {place}
          </div>
          <div className="mt-1.5 flex items-baseline gap-3">
            <span className="text-4xl font-bold tracking-tight text-slate-900 dark:text-white">
              {Math.round(weather.current_temperature_c)}°C
            </span>
            <span className="text-sm font-medium text-slate-600 dark:text-[#b4c5e0]">
              {weather.condition}
            </span>
          </div>
        </div>
        <div className="glass-card-subtle rounded-2xl p-3.5 shadow-[0_10px_28px_-12px_rgba(56,189,248,0.35)]">
          <WeatherGlyph code={weather.weather_code} className="h-10 w-10" />
        </div>
      </div>

      <div className="mt-5 grid grid-cols-3 gap-3">
        <div className="glass-card-subtle rounded-2xl px-3.5 py-3">
          <div className="flex items-center gap-1.5 text-[11px] text-slate-500 dark:text-[#8ea9d0]">
            <Thermometer className="h-3.5 w-3.5" /> Feels like
          </div>
          <div className="mt-1 text-sm font-semibold text-slate-900 dark:text-white">
            {weather.apparent_temperature_c != null ? `${Math.round(weather.apparent_temperature_c)}°C` : '—'}
          </div>
        </div>
        <div className="glass-card-subtle rounded-2xl px-3.5 py-3">
          <div className="flex items-center gap-1.5 text-[11px] text-slate-500 dark:text-[#8ea9d0]">
            <Droplets className="h-3.5 w-3.5" /> Humidity
          </div>
          <div className="mt-1 text-sm font-semibold text-slate-900 dark:text-white">
            {weather.humidity_percent != null ? `${weather.humidity_percent}%` : '—'}
          </div>
        </div>
        <div className="glass-card-subtle rounded-2xl px-3.5 py-3">
          <div className="flex items-center gap-1.5 text-[11px] text-slate-500 dark:text-[#8ea9d0]">
            <Wind className="h-3.5 w-3.5" /> Wind
          </div>
          <div className="mt-1 text-sm font-semibold text-slate-900 dark:text-white">
            {weather.wind_speed_kmh} km/h
          </div>
        </div>
      </div>

      {!compact && weather.daily_forecast?.length > 0 && (
        <div className="glass-separator-top mt-5 pt-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.09em] text-slate-500 dark:text-[#7f98bc] mb-3">
            5-Day Forecast
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
            {weather.daily_forecast.map((day) => (
              <div
                key={day.date}
                className="glass-card-subtle flex flex-col items-center rounded-2xl p-3 text-center transition hover:bg-[var(--surface-glass-hover)]"
              >
                <span className="text-[11px] font-medium text-slate-600 dark:text-[#b4c5e0]">
                  {formatShortDate(day.date)}
                </span>
                <WeatherGlyph code={day.weather_code} className="my-2 h-6 w-6" />
                <span className="text-xs font-semibold text-slate-900 dark:text-white">
                  {day.temp_max_c != null ? `${Math.round(day.temp_max_c)}°` : '—'} /{' '}
                  <span className="font-normal text-slate-500 dark:text-[#7f98bc]">
                    {day.temp_min_c != null ? `${Math.round(day.temp_min_c)}°` : '—'}
                  </span>
                </span>
                {day.precipitation_probability_max != null && (
                  <span className="mt-0.5 text-[10px] text-sky-600 dark:text-sky-400">
                    {day.precipitation_probability_max}% rain
                  </span>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {weather.ambiguous_matches?.length > 0 && (
        <p className="mt-3 text-[11px] text-slate-500 dark:text-[#7f98bc]">
          Other matching locations:{' '}
          {weather.ambiguous_matches
            .map((m) => [m.name, m.admin1, m.country].filter(Boolean).join(', '))
            .join(' · ')}
        </p>
      )}
    </div>
  );
}

export function WeatherView() {
  const [city, setCity] = useState('Chennai');
  const [weather, setWeather] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const handleSearch = async (e, overrideCity) => {
    e?.preventDefault();
    const target = (overrideCity ?? city).trim();
    if (!target) return;
    setLoading(true);
    setError(null);
    try {
      const data = await api.getWeather(target, 5);
      setWeather(data);
    } catch (err) {
      setWeather(null);
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const quickCities = ['Chennai', 'Bengaluru', 'Mumbai', 'London', 'Tokyo'];

  return (
    <div className="mx-auto max-w-4xl p-4 sm:p-6 lg:p-8 space-y-6 animate-fade-in">
      <div>
        <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">Weather</h2>
        <p className="mt-1 text-sm text-slate-500 dark:text-[#9cb2d3]">
          Check current conditions and the 5-day forecast for any city.
        </p>
      </div>

      <form onSubmit={handleSearch} className="flex flex-col sm:flex-row gap-2.5">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400 dark:text-[#6c83a6]" />
          <input
            type="text"
            value={city}
            onChange={(e) => setCity(e.target.value)}
            placeholder="Enter city name (e.g., Chennai, Paris, New York)..."
            className="glass-input w-full rounded-2xl py-3 pl-10 pr-4 text-sm"
          />
        </div>
        <button
          type="submit"
          disabled={loading}
          className="nexora-btn-primary inline-flex items-center justify-center gap-2 rounded-2xl px-6 py-3 text-sm"
        >
          {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
          Lookup
        </button>
      </form>

      <div className="flex flex-wrap gap-2">
        {quickCities.map((c) => (
          <button
            key={c}
            onClick={() => {
              setCity(c);
              handleSearch(null, c);
            }}
            className="glass-pill rounded-full px-3.5 py-1.5 text-xs font-medium text-slate-600 dark:text-[#b4c5e0] hover:text-teal-700 dark:hover:text-[#01e5d4]"
          >
            {c}
          </button>
        ))}
      </div>

      {error && (
        <div className="glass-alert-error flex items-start gap-2.5 rounded-2xl p-4 text-sm text-rose-700 dark:text-rose-200">
          <AlertCircle className="h-5 w-5 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {weather ? (
        <WeatherCard weather={weather} />
      ) : (
        !loading &&
        !error && (
          <div className="glass-card rounded-3xl p-10 text-center text-sm text-slate-500 dark:text-[#8ea9d0]">
            Search for a city above or pick a quick city to check the weather.
          </div>
        )
      )}
    </div>
  );
}
