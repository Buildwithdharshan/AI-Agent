import { useEffect, useState } from 'react';
import {
  Bell,
  BookOpen,
  Calculator,
  CalendarClock,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  CloudSun,
  Copy,
  ExternalLink,
  FileText,
  KeyRound,
  ListTodo,
  MessageSquare,
  Moon,
  RefreshCw,
  Send,
  Shield,
  Sun,
  User,
} from 'lucide-react';
import { api } from '../lib/api';
import { LLMTestingView } from './LLMTestingView';
import { MemorySettingsSection } from './MemorySettingsSection';

const CAPABILITIES = [
  { title: 'Unified Chat', desc: 'Ask everyday questions, run tools, and query documents in one chat.', icon: MessageSquare },
  { title: 'Versioned Documents', desc: 'Keep V1, V2, V3 and compare changes without losing history.', icon: BookOpen },
  { title: 'Smart Tasks', desc: 'Create, update, prioritize, and complete tasks in natural language.', icon: ListTodo },
  { title: 'Live Weather', desc: 'Check live conditions and weekly forecasts for any city.', icon: CloudSun },
  { title: 'Quick Math', desc: 'Solve everyday calculations accurately.', icon: Calculator },
  { title: 'Date & Time', desc: 'Check the current date, day, and time anytime.', icon: CalendarClock },
];

export function SettingsView({
  health,
  onRefreshHealth,
  theme,
  onToggleTheme,
  useRag,
  onToggleRag,
  documentCount = 0,
  onOpenDocuments,
  onOpenProfile,
  onOpenOrgAdmin,
  isAdmin = false,
}) {
  const [refreshing, setRefreshing] = useState(false);
  const [showDiagnostics, setShowDiagnostics] = useState(false);
  const [publicSettings, setPublicSettings] = useState(null);
  const [securityEvents, setSecurityEvents] = useState([]);
  const [tgStatus, setTgStatus] = useState(null);
  const [tgLink, setTgLink] = useState(null);
  const [tgBusy, setTgBusy] = useState(false);
  const [tgError, setTgError] = useState('');
  const [tgCopied, setTgCopied] = useState(false);

  useEffect(() => {
    let active = true;
    api
      .getTelegramStatus()
      .then((data) => {
        if (active) setTgStatus(data);
      })
      .catch(() => {
        if (active) setTgStatus(null);
      });
    return () => {
      active = false;
    };
  }, []);

  const handleGenerateTelegramCode = async () => {
    setTgBusy(true);
    setTgError('');
    try {
      const res = await api.createTelegramLinkToken();
      setTgLink(res);
      setTgCopied(false);
    } catch (err) {
      setTgError(err.message || 'Could not generate a Telegram link code.');
    } finally {
      setTgBusy(false);
    }
  };

  const handleCopyTelegramCmd = () => {
    if (!tgLink?.command) return;
    navigator.clipboard?.writeText(tgLink.command);
    setTgCopied(true);
    setTimeout(() => setTgCopied(false), 1800);
  };
  const [notificationsEnabled, setNotificationsEnabled] = useState(() => {
    try {
      return localStorage.getItem('assistant_reminders') !== 'false';
    } catch {
      return true;
    }
  });

  const toggleReminders = () => {
    setNotificationsEnabled((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('assistant_reminders', String(next));
      } catch {
        // ignore
      }
      return next;
    });
  };

  const handleToggleDiagnostics = async () => {
    const next = !showDiagnostics;
    setShowDiagnostics(next);
    if (next) {
      try {
        const [s, ev] = await Promise.all([api.getSettings(), api.listSecurityEvents(20)]);
        setPublicSettings(s);
        setSecurityEvents(ev || []);
      } catch {
        // ignore
      }
    }
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await onRefreshHealth?.();
      if (showDiagnostics) {
        const [s, ev] = await Promise.all([api.getSettings(), api.listSecurityEvents(20)]);
        setPublicSettings(s);
        setSecurityEvents(ev || []);
      }
    } finally {
      setRefreshing(false);
    }
  };

  const ready = Boolean(
    health?.database?.connected &&
    health?.ollama?.reachable &&
    health?.ollama?.model_available
  );

  return (
    <div className="mx-auto max-w-4xl p-4 sm:p-6 lg:p-8 space-y-6 animate-fade-in">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">Nexora AI Settings</h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-[#9cb2d3]">
            Customize your appearance, global document search, and workspace preferences.
          </p>
        </div>
        <button
          onClick={handleRefresh}
          disabled={refreshing}
          className="glass-btn-secondary inline-flex items-center gap-2 rounded-2xl px-4 py-2.5 text-xs font-medium"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {/* Assistant Status */}
      <div className={`${ready ? 'glass-card-accent' : 'glass-alert-warning'} flex items-center justify-between rounded-3xl p-5`}>
        <div className="flex items-center gap-3.5">
          <div className={`rounded-2xl p-3 ${ready ? 'bg-emerald-500/18 text-emerald-600 dark:text-emerald-300' : 'bg-amber-500/20 text-amber-600 dark:text-amber-300'}`}>
            <CheckCircle2 className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-semibold text-slate-900 dark:text-white">
              {ready ? 'Nexora AI is ready' : 'Nexora AI is starting up'}
            </div>
            <div className="text-xs text-slate-500 dark:text-[#9cb2d3]">
              {ready
                ? 'Everything is working normally and ready to help.'
                : 'Some features may take a moment to reconnect. Click Refresh to check again.'}
            </div>
          </div>
        </div>
      </div>

      {/* Appearance & Preferences */}
      <div className="glass-card glass-divide-y rounded-3xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 p-5">
          <div className="flex items-center gap-3.5">
            <div className="rounded-2xl bg-[#01e5d4]/14 p-2.5 text-teal-700 dark:text-[#01e5d4]">
              {theme === 'dark' ? <Moon className="h-4 w-4" /> : <Sun className="h-4 w-4" />}
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">Appearance</div>
              <div className="text-xs text-slate-500 dark:text-[#8ea9d0]">
                Switch between light and dark theme.
              </div>
            </div>
          </div>
          <button
            onClick={onToggleTheme}
            className="glass-btn-secondary rounded-xl px-4 py-2 text-xs font-medium"
          >
            {theme === 'dark' ? 'Switch to Light' : 'Switch to Dark'}
          </button>
        </div>

        <div className="flex items-center justify-between gap-4 p-5">
          <div className="flex items-center gap-3.5">
            <div className="rounded-2xl bg-[#01e5d4]/14 p-2.5 text-teal-700 dark:text-[#01e5d4]">
              <MessageSquare className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">Automatic Document Search</div>
              <div className="text-xs text-slate-500 dark:text-[#8ea9d0]">
                Look up your uploaded documents automatically when helpful.
              </div>
            </div>
          </div>
          <button
            onClick={() => onToggleRag?.(!useRag)}
            className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-all duration-200 ${
              useRag
                ? 'bg-gradient-to-r from-[#01e5d4] to-[#8b5cf6] shadow-nexora-cyan'
                : 'bg-slate-300/80 dark:bg-white/[0.12]'
            }`}
            role="switch"
            aria-checked={Boolean(useRag)}
            aria-label="Toggle automatic document search"
          >
            <span
              className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${
                useRag ? 'translate-x-6' : 'translate-x-1'
              }`}
            />
          </button>
        </div>

        <div className="flex items-center justify-between gap-4 p-5">
          <div className="flex items-center gap-3.5">
            <div className="rounded-2xl bg-[#8b5cf6]/16 p-2.5 text-violet-700 dark:text-[#c4b5fd]">
              <Bell className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">Task Reminders</div>
              <div className="text-xs text-slate-500 dark:text-[#8ea9d0]">
                Track upcoming and overdue tasks in your workspace.
              </div>
            </div>
          </div>
          <button
            onClick={toggleReminders}
            className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-all duration-200 ${
              notificationsEnabled
                ? 'bg-gradient-to-r from-[#01e5d4] to-[#8b5cf6] shadow-nexora-cyan'
                : 'bg-slate-300/80 dark:bg-white/[0.12]'
            }`}
            role="switch"
            aria-checked={notificationsEnabled}
            aria-label="Toggle task reminders"
          >
            <span
              className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${
                notificationsEnabled ? 'translate-x-6' : 'translate-x-1'
              }`}
            />
          </button>
        </div>

        <div className="flex items-center justify-between gap-4 p-5">
          <div className="flex items-center gap-3.5">
            <div className="rounded-2xl bg-[#5886c1]/18 p-2.5 text-blue-700 dark:text-[#93c5fd]">
              <FileText className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">Document Library</div>
              <div className="text-xs text-slate-500 dark:text-[#8ea9d0]">
                You have {documentCount} saved document{documentCount === 1 ? '' : 's'}.
              </div>
            </div>
          </div>
          <button
            onClick={onOpenDocuments}
            className="glass-btn-secondary rounded-xl px-4 py-2 text-xs font-medium"
          >
            Manage Documents
          </button>
        </div>

        <div className="flex items-center justify-between gap-4 p-5">
          <div className="flex items-center gap-3.5">
            <div className="rounded-2xl bg-[#01e5d4]/14 p-2.5 text-teal-700 dark:text-[#01e5d4]">
              <User className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">Member Profile & Password</div>
              <div className="text-xs text-slate-500 dark:text-[#8ea9d0]">
                Edit your display name, profile info, or securely change your password. Registered email is read-only.
              </div>
            </div>
          </div>
          <button
            onClick={onOpenProfile}
            className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-medium"
          >
            <KeyRound className="h-3.5 w-3.5" />
            Manage Profile
          </button>
        </div>

        {isAdmin && onOpenOrgAdmin && (
          <div className="flex items-center justify-between gap-4 p-5">
            <div className="flex items-center gap-3.5">
              <div className="rounded-2xl bg-[#8b5cf6]/16 p-2.5 text-violet-700 dark:text-[#c4b5fd]">
                <Shield className="h-4 w-4" />
              </div>
              <div>
                <div className="text-sm font-semibold text-slate-900 dark:text-white">Organization Profile & Members</div>
                <div className="text-xs text-slate-500 dark:text-[#8ea9d0]">
                  Edit organization details, manage member roles, and safely remove or restore members.
                </div>
              </div>
            </div>
            <button
              onClick={onOpenOrgAdmin}
              className="glass-btn-secondary rounded-xl px-4 py-2 text-xs font-medium"
            >
              Open Org Settings
            </button>
          </div>
        )}
      </div>

      {/* Persistent Conversational Memory Management */}
      <MemorySettingsSection />

      {/* Telegram Bot Integration */}
      <div className="glass-card rounded-3xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3.5">
            <div className="rounded-2xl bg-[#01e5d4]/14 p-2.5 text-teal-700 dark:text-[#01e5d4]">
              <Send className="h-4 w-4" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold text-slate-900 dark:text-white">
                  Telegram Bot (@{tgStatus?.bot_username || 'NexoraOneaibot'})
                </span>
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                    tgStatus?.enabled && tgStatus?.configured && tgStatus?.bridge_configured
                      ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                      : tgStatus?.enabled
                        ? 'bg-amber-500/16 text-amber-800 dark:text-amber-300'
                        : 'bg-slate-500/15 text-slate-600 dark:text-[#9cb2d3]'
                  }`}
                >
                  <span className="h-1.5 w-1.5 rounded-full bg-current" />
                  {tgStatus?.enabled && tgStatus?.configured && tgStatus?.bridge_configured
                    ? 'Ready'
                    : tgStatus?.enabled
                      ? 'Setup Needed'
                      : 'Disabled'}
                </span>
              </div>
              <div className="text-xs text-slate-500 dark:text-[#8ea9d0]">
                Chat with NexoraAI and your permitted documents directly from Telegram using a one-time link code.
              </div>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {tgStatus?.bot_url && (
              <a
                href={tgStatus.bot_url}
                target="_blank"
                rel="noopener noreferrer"
                className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-medium"
              >
                Open Bot <ExternalLink className="h-3.5 w-3.5" />
              </a>
            )}
            <button
              type="button"
              onClick={handleGenerateTelegramCode}
              disabled={tgBusy}
              className="nexora-btn-primary rounded-xl px-4 py-2 text-xs"
            >
              {tgBusy ? 'Generating...' : 'Link My Telegram'}
            </button>
          </div>
        </div>

        {tgError && (
          <div className="glass-alert-error rounded-2xl px-4 py-2.5 text-xs text-rose-700 dark:text-rose-200">
            {tgError}
          </div>
        )}

        {tgLink && (
          <div className="glass-card-subtle rounded-2xl p-4 space-y-2 text-xs">
            <div className="text-slate-600 dark:text-[#b4c5e0]">
              Send this one-time command to <span className="font-semibold text-teal-700 dark:text-[#01e5d4]">@{tgLink.bot_username}</span> (expires in ~10 min):
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <code className="rounded-xl bg-[#040d27]/80 px-3.5 py-2 font-mono text-xs font-semibold text-[#5eead4] select-all">
                {tgLink.command}
              </code>
              <button
                type="button"
                onClick={handleCopyTelegramCmd}
                className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium"
              >
                {tgCopied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                {tgCopied ? 'Copied' : 'Copy'}
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Assistant Capabilities */}
      <div className="glass-card rounded-3xl p-6">
        <h3 className="text-sm font-semibold text-slate-900 dark:text-white mb-4">Nexora AI Capabilities</h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {CAPABILITIES.map(({ title, desc, icon: Icon }) => (
            <div
              key={title}
              className="glass-card-subtle rounded-2xl p-4 transition hover:bg-[var(--surface-glass-hover)]"
            >
              <div className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[#01e5d4]/14 text-teal-700 dark:text-[#01e5d4]">
                <Icon className="h-4 w-4" />
              </div>
              <div className="mt-3 text-xs font-semibold text-slate-900 dark:text-white">{title}</div>
              <p className="mt-1 text-[11px] leading-relaxed text-slate-500 dark:text-[#8ea9d0]">{desc}</p>
            </div>
          ))}
        </div>
      </div>

      {/* Optional Developer Diagnostics */}
      <div className="glass-card rounded-3xl overflow-hidden">
        <button
          onClick={handleToggleDiagnostics}
          className="flex w-full items-center justify-between px-5 py-4 text-xs font-semibold text-slate-600 dark:text-[#b4c5e0] hover:bg-[var(--surface-glass-hover)] transition"
        >
          <span className="inline-flex items-center gap-2.5">
            <Shield className="h-4 w-4 text-teal-600 dark:text-[#01e5d4]" />
            Developer Diagnostics (Optional)
          </span>
          {showDiagnostics ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
        </button>

        {showDiagnostics && (
          <div className="glass-separator-top p-5 space-y-5 text-xs">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="glass-card-subtle rounded-2xl p-3.5">
                <div className="text-[10px] text-slate-400 dark:text-[#6c83a6] uppercase tracking-wider">LLM Model</div>
                <div className="mt-1 font-mono font-semibold text-slate-900 dark:text-white truncate">{health?.ollama?.configured_model || '—'}</div>
              </div>
              <div className="glass-card-subtle rounded-2xl p-3.5">
                <div className="text-[10px] text-slate-400 dark:text-[#6c83a6] uppercase tracking-wider">Database</div>
                <div className="mt-1 font-mono font-semibold text-slate-900 dark:text-white">
                  {health?.database?.dialect || '—'} {health?.database?.connected ? 'OK' : 'DOWN'}
                </div>
              </div>
              <div className="glass-card-subtle rounded-2xl p-3.5">
                <div className="text-[10px] text-slate-400 dark:text-[#6c83a6] uppercase tracking-wider">pgvector</div>
                <div className="mt-1 font-mono font-semibold text-slate-900 dark:text-white">
                  {health?.database?.pgvector_installed ? 'Installed' : 'Fallback'}
                </div>
              </div>
              <div className="glass-card-subtle rounded-2xl p-3.5">
                <div className="text-[10px] text-slate-400 dark:text-[#6c83a6] uppercase tracking-wider">OCR Ready</div>
                <div className="mt-1 font-mono font-semibold text-slate-900 dark:text-white">
                  {publicSettings?.features?.ocr?.ocr_ready ? 'Yes' : 'No'}
                </div>
              </div>
            </div>

            <div>
              <div className="text-[10px] font-semibold uppercase tracking-[0.09em] text-slate-500 dark:text-[#7f98bc] mb-2">
                Recent Security Guard Events ({securityEvents.length})
              </div>
              {securityEvents.length === 0 ? (
                <p className="text-slate-400 dark:text-[#6c83a6]">No security events recorded.</p>
              ) : (
                <div className="glass-card-subtle glass-divide-y rounded-2xl max-h-48 overflow-y-auto">
                  {securityEvents.map((ev) => (
                    <div key={ev.id} className="flex items-center justify-between gap-2 px-4 py-2.5 text-[11px]">
                      <span className="font-mono font-medium text-slate-900 dark:text-slate-100">{ev.event_type}</span>
                      <span className="text-slate-500 dark:text-[#7f98bc]">{ev.source} · {ev.action_taken}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="glass-separator-top pt-5">
              <LLMTestingView />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
