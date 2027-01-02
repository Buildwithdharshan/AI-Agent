import { useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import {
  ArrowRight,
  BookOpen,
  CalendarClock,
  CheckCircle2,
  CloudSun,
  FileText,
  Flame,
  ListTodo,
  MessageSquare,
  Sparkles,
  UploadCloud,
} from 'lucide-react';
import { api } from '../lib/api';
import { formatRelativeTime, formatShortDate } from '../lib/format';
import { AIOrb3D } from './AIOrb3D';

const PRIORITY_STYLE = {
  critical: 'bg-red-500/16 text-red-600 dark:text-red-300',
  high: 'bg-rose-500/16 text-rose-600 dark:text-rose-300',
  medium: 'bg-amber-500/16 text-amber-700 dark:text-amber-300',
  low: 'bg-slate-500/15 text-slate-600 dark:text-[#9cb2d3]',
};

export function DashboardView({
  onNavigate,
  onSelectConversation,
  onQuickPrompt,
}) {
  const [summary, setSummary] = useState(null);
  const [weather, setWeather] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const data = await api.getDashboardSummary();
        if (!active) return;
        setSummary(data);
        if (data?.default_city) {
          api.getCurrentWeather(data.default_city).then((w) => {
            if (active) setWeather(w);
          }).catch(() => {});
        }
      } catch {
        // leave empty if unreachable
      } finally {
        if (active) setLoading(false);
      }
    };
    load();
    return () => { active = false; };
  }, []);

  const counts = summary?.task_counts || { pending: 0, in_progress: 0, overdue: 0, completed: 0 };
  const activeTotal = (counts.pending || 0) + (counts.in_progress || 0) + (counts.overdue || 0);

  return (
    <div className="mx-auto max-w-6xl p-4 sm:p-6 lg:p-8 space-y-6">
      {/* Welcome Banner */}
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.35 }}
        className="glass-card-accent relative overflow-hidden rounded-3xl p-6 sm:p-8"
      >
        <div className="flex flex-col md:flex-row items-center justify-between gap-6">
          <div className="space-y-3 text-center md:text-left">
            <div className="glass-pill inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium text-teal-700 dark:text-[#5eead4]">
              <Sparkles className="h-3.5 w-3.5" /> Nexora AI · One AI. Endless Possibilities.
            </div>
            <h1 className="text-3xl sm:text-4xl font-bold tracking-tight text-slate-900 dark:text-white">
              Welcome back! How can I help?
            </h1>
            <p className="max-w-xl text-sm text-slate-600 dark:text-[#b4c5e0]">
              Ask questions, chat with your uploaded documents, organize your daily tasks, and check live weather in one simple workspace.
            </p>
            <div className="flex flex-wrap justify-center md:justify-start gap-2.5 pt-1">
              <button
                onClick={() => onNavigate('chat')}
                className="nexora-btn-primary inline-flex items-center gap-2 rounded-2xl px-4 py-2.5 text-sm"
              >
                <MessageSquare className="h-4 w-4" /> New Chat
              </button>
              <button
                onClick={() => onNavigate('rag_chat')}
                className="glass-btn-secondary inline-flex items-center gap-2 rounded-2xl px-4 py-2.5 text-sm font-medium"
              >
                <BookOpen className="h-4 w-4" /> Chat with Documents
              </button>
              <button
                onClick={() => onNavigate('knowledge')}
                className="glass-btn-secondary inline-flex items-center gap-2 rounded-2xl px-4 py-2.5 text-sm font-medium"
              >
                <UploadCloud className="h-4 w-4" /> Upload Document
              </button>
            </div>
          </div>
          <div className="shrink-0">
            <AIOrb3D size={156} active={false} />
          </div>
        </div>
      </motion.div>

      {/* Summary Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {[
          { label: 'Active Tasks', value: activeTotal, icon: ListTodo, color: 'text-teal-600 dark:text-[#01e5d4]' },
          { label: 'Overdue', value: counts.overdue || 0, icon: CalendarClock, color: 'text-rose-500 dark:text-rose-400' },
          { label: 'Completed', value: counts.completed || 0, icon: CheckCircle2, color: 'text-emerald-500 dark:text-emerald-400' },
          { label: 'My Documents', value: summary?.document_count || 0, icon: FileText, color: 'text-violet-600 dark:text-[#c4b5fd]' },
        ].map(({ label, value, icon: Icon, color }, idx) => (
          <motion.div
            key={label}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: idx * 0.05 }}
            className="glass-card-interactive rounded-2xl p-5"
          >
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-slate-500 dark:text-[#8ea9d0]">{label}</span>
              <Icon className={`h-4 w-4 ${color}`} />
            </div>
            <div className="mt-2.5 text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
              {loading ? '—' : value}
            </div>
          </motion.div>
        ))}
      </div>

      {/* Main Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="glass-card lg:col-span-2 rounded-3xl p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white flex items-center gap-2">
              <ListTodo className="h-4 w-4 text-teal-600 dark:text-[#01e5d4]" /> Today&apos;s Tasks
            </h2>
            <button
              onClick={() => onNavigate('tasks')}
              className="text-xs font-medium text-teal-700 dark:text-[#01e5d4] inline-flex items-center gap-1 hover:underline"
            >
              View All <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
          {summary?.todays_tasks?.length ? (
            <div className="space-y-2">
              {summary.todays_tasks.map((t) => (
                <div
                  key={t.id}
                  className="glass-card-subtle flex items-center justify-between gap-3 rounded-2xl px-4 py-3"
                >
                  <div className="min-w-0">
                    <div className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">{t.title}</div>
                    {t.estimated_minutes && (
                      <div className="text-[11px] text-slate-500 dark:text-[#7f98bc]">About {t.estimated_minutes} min</div>
                    )}
                  </div>
                  <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold uppercase ${PRIORITY_STYLE[t.priority] || PRIORITY_STYLE.medium}`}>
                    {t.priority}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="glass-card-subtle rounded-2xl p-4 text-xs text-slate-500 dark:text-[#8ea9d0]">
              No tasks due today. Try asking in Chat: &ldquo;Add a task to finish my notes tomorrow&rdquo;.
            </p>
          )}

          {summary?.recommended_task && (
            <div className="glass-alert-warning flex items-center gap-3 rounded-2xl px-4 py-3 text-xs">
              <Flame className="h-4 w-4 text-amber-500 shrink-0" />
              <div className="min-w-0 flex-1">
                <span className="font-semibold text-amber-800 dark:text-amber-300">Priority Focus: </span>
                <span className="text-slate-800 dark:text-slate-200">{summary.recommended_task.title}</span>
                {summary.recommended_task.due_date && (
                  <span className="ml-1.5 text-slate-500 dark:text-[#8ea9d0]">({formatShortDate(summary.recommended_task.due_date)})</span>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Weather Overview */}
        <div className="glass-card rounded-3xl p-5 flex flex-col justify-between bg-gradient-to-br from-sky-500/[0.07] via-transparent to-[#8b5cf6]/[0.08]">
          <div>
            <div className="flex items-center justify-between">
              <span className="text-sm font-semibold text-slate-900 dark:text-white flex items-center gap-2">
                <CloudSun className="h-4 w-4 text-sky-400" /> Weather
              </span>
              <button
                onClick={() => onNavigate('weather')}
                className="text-xs font-medium text-sky-600 dark:text-sky-400 hover:underline"
              >
                Forecast
              </button>
            </div>
            {weather ? (
              <div className="mt-4">
                <div className="text-xs text-teal-700 dark:text-[#01e5d4] font-medium">
                  {weather.location.name}, {weather.location.country}
                </div>
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="text-4xl font-bold text-slate-900 dark:text-white">
                    {Math.round(weather.current_temperature_c)}°C
                  </span>
                  <span className="text-sm text-slate-600 dark:text-[#b4c5e0]">{weather.condition}</span>
                </div>
                <div className="mt-3 flex gap-4 text-xs text-slate-600 dark:text-[#9cb2d3]">
                  <span>Humidity: <b>{weather.humidity_percent}%</b></span>
                  <span>Wind: <b>{weather.wind_speed_kmh} km/h</b></span>
                </div>
              </div>
            ) : (
              <p className="mt-4 text-xs text-slate-500 dark:text-[#8ea9d0]">Loading current weather...</p>
            )}
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            <button
              onClick={() => onQuickPrompt("What is today's weather?")}
              className="glass-btn-secondary rounded-xl px-3 py-1.5 text-[11px] font-medium"
            >
              Ask in Chat
            </button>
            <button
              onClick={() => onQuickPrompt('Show my weekly task summary')}
              className="glass-btn-secondary rounded-xl px-3 py-1.5 text-[11px] font-medium"
            >
              Weekly summary
            </button>
          </div>
        </div>
      </div>

      {/* Recent Conversations & Documents */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="glass-card rounded-3xl p-5 space-y-3">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">Recent Conversations</h2>
          <div className="space-y-1.5">
            {[...(summary?.recent_general_chats || []), ...(summary?.recent_rag_chats || [])]
              .sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at))
              .slice(0, 5)
              .map((c) => (
                <button
                  key={c.id}
                  onClick={() => onSelectConversation(c.id, c.chat_type)}
                  className="glass-conv-item flex w-full items-center justify-between gap-3 rounded-xl px-3 py-2.5 text-left"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="truncate text-xs font-medium text-slate-900 dark:text-slate-100">
                        {c.title}
                      </span>
                      <span className={`rounded-md px-1.5 py-0.5 text-[9px] font-semibold ${
                        c.chat_type === 'rag'
                          ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-300'
                          : 'bg-[#01e5d4]/15 text-teal-700 dark:text-[#5eead4]'
                      }`}>
                        {c.chat_type === 'rag' ? 'Document' : 'Chat'}
                      </span>
                    </div>
                    {c.last_message_preview && (
                      <div className="truncate text-[11px] text-slate-500 dark:text-[#7f98bc]">{c.last_message_preview}</div>
                    )}
                  </div>
                  <span className="shrink-0 text-[10px] text-slate-400 dark:text-[#6c83a6]">{formatRelativeTime(c.updated_at)}</span>
                </button>
              ))}
            {!(summary?.recent_general_chats?.length || summary?.recent_rag_chats?.length) && (
              <p className="text-xs text-slate-400 dark:text-[#6c83a6] py-2">No conversations yet.</p>
            )}
          </div>
        </div>

        <div className="glass-card rounded-3xl p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">Uploaded Documents</h2>
            <button
              onClick={() => onNavigate('knowledge')}
              className="text-xs font-medium text-teal-700 dark:text-[#01e5d4] hover:underline"
            >
              Manage
            </button>
          </div>
          <div className="space-y-1.5">
            {(summary?.recent_documents || []).map((d) => (
              <div key={d.id} className="glass-card-subtle flex items-center justify-between gap-2 rounded-xl px-3.5 py-2.5">
                <div className="min-w-0 flex items-center gap-2">
                  <FileText className="h-4 w-4 text-teal-600 dark:text-[#01e5d4] shrink-0" />
                  <span className="truncate text-xs font-medium text-slate-800 dark:text-slate-100">{d.filename}</span>
                </div>
                <span className="shrink-0 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[10px] font-medium text-emerald-600 dark:text-emerald-300">
                  Ready
                </span>
              </div>
            ))}
            {!(summary?.recent_documents?.length) && (
              <p className="text-xs text-slate-400 dark:text-[#6c83a6] py-2">No documents uploaded yet.</p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
