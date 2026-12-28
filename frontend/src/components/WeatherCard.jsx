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
  if (kind === 'sun') return <Sun className={`${className} text-amber-500`} />;
  if (kind === 'rain') return <CloudRain className={`${className} text-sky-500`} />;
  if (kind === 'snow') return <CloudSnow className={`${className} text-cyan-400`} />;
  if (kind === 'storm') return <CloudLightning className={`${className} text-violet-500`} />;
  if (kind === 'fog') return <CloudFog className={`${className} text-slate-400`} />;
  return <Cloud className={`${className} text-slate-500 dark:text-slate-300`} />;
}

export function WeatherCard({ weather, compact = false }) {
  if (!weather) return null;
  const loc = weather.location || {};
  const place = [loc.name, loc.admin1, loc.country].filter(Boolean).join(', ');

  return (
    <div className="rounded-2xl border border-sky-200/80 dark:border-sky-900/60 bg-gradient-to-br from-sky-50 via-white to-indigo-50/70 dark:from-slate-900 dark:via-slate-900 dark:to-sky-950/30 p-4 sm:p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-1.5 text-xs font-medium text-sky-700 dark:text-sky-400">
            <MapPin className="h-3.5 w-3.5" />
            {place}
          </div>
          <div className="mt-1 flex items-baseline gap-2.5">
            <span className="text-3xl sm:text-4xl font-bold tracking-tight text-slate-900 dark:text-white">
              {Math.round(weather.current_temperature_c)}°C
            </span>
            <span className="text-sm font-medium text-slate-600 dark:text-slate-300">
              {weather.condition}
            </span>
          </div>
        </div>
        <div className="rounded-2xl bg-white/80 dark:bg-slate-800/70 p-3 shadow-sm">
          <WeatherGlyph code={weather.weather_code} className="h-9 w-9" />
        </div>
      </div>

      <div className="mt-4 grid grid-cols-3 gap-2.5">
        <div className="rounded-xl bg-white/75 dark:bg-slate-800/60 px-3 py-2">
          <div className="flex items-center gap-1 text-[11px] text-slate-500 dark:text-slate-400">
            <Thermometer className="h-3.5 w-3.5" /> Feels like
          </div>
          <div className="mt-0.5 text-sm font-semibold text-slate-800 dark:text-slate-100">
            {weather.apparent_temperature_c != null ? `${Math.round(weather.apparent_temperature_c)}°C` : '—'}
          </div>
        </div>
        <div className="rounded-xl bg-white/75 dark:bg-slate-800/60 px-3 py-2">
          <div className="flex items-center gap-1 text-[11px] text-slate-500 dark:text-slate-400">
            <Droplets className="h-3.5 w-3.5" /> Humidity
          </div>
          <div className="mt-0.5 text-sm font-semibold text-slate-800 dark:text-slate-100">
            {weather.humidity_percent != null ? `${weather.humidity_percent}%` : '—'}
          </div>
        </div>
        <div className="rounded-xl bg-white/75 dark:bg-slate-800/60 px-3 py-2">
          <div className="flex items-center gap-1 text-[11px] text-slate-500 dark:text-slate-400">
            <Wind className="h-3.5 w-3.5" /> Wind
          </div>
          <div className="mt-0.5 text-sm font-semibold text-slate-800 dark:text-slate-100">
            {weather.wind_speed_kmh} km/h
          </div>
        </div>
      </div>

      {!compact && weather.daily_forecast?.length > 0 && (
        <div className="mt-4 pt-3 border-t border-sky-200/70 dark:border-slate-800">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-2">
            5-Day Forecast
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
            {weather.daily_forecast.map((day) => (
              <div
                key={day.date}
                className="flex flex-col items-center rounded-xl bg-white/70 dark:bg-slate-800/50 p-2.5 text-center"
              >
                <span className="text-[11px] font-medium text-slate-600 dark:text-slate-300">
                  {formatShortDate(day.date)}
                </span>
                <WeatherGlyph code={day.weather_code} className="my-1.5 h-6 w-6" />
                <span className="text-xs font-semibold text-slate-900 dark:text-slate-100">
                  {day.temp_max_c != null ? `${Math.round(day.temp_max_c)}°` : '—'} /{' '}
                  <span className="font-normal text-slate-500">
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
        <p className="mt-3 text-[11px] text-slate-500 dark:text-slate-400">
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
    <div className="mx-auto max-w-4xl p-4 sm:p-6 space-y-6 animate-fade-in">
      <div>
        <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">Weather</h2>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Check current conditions and the 5-day forecast for any city.
        </p>
      </div>

      <form onSubmit={handleSearch} className="flex flex-col sm:flex-row gap-2.5">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
          <input
            type="text"
            value={city}
            onChange={(e) => setCity(e.target.value)}
            placeholder="Enter city name (e.g., Chennai, Paris, New York)..."
            className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 py-2.5 pl-10 pr-4 text-sm text-slate-900 dark:text-slate-100 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
          />
        </div>
        <button
          type="submit"
          disabled={loading}
          className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-60 transition"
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
            className="rounded-full border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-1 text-xs font-medium text-slate-600 dark:text-slate-300 hover:border-indigo-400 hover:text-indigo-600 dark:hover:text-indigo-400 transition"
          >
            {c}
          </button>
        ))}
      </div>

      {error && (
        <div className="flex items-start gap-2.5 rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 p-4 text-sm text-rose-700 dark:text-rose-300">
          <AlertCircle className="h-5 w-5 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {weather ? (
        <WeatherCard weather={weather} />
      ) : (
        !loading &&
        !error && (
          <div className="rounded-2xl border border-dashed border-slate-300 dark:border-slate-700 p-10 text-center text-sm text-slate-500 dark:text-slate-400">
            Search for a city above or pick a quick city to check the weather.
          </div>
        )
      )}
    </div>
  );
}
