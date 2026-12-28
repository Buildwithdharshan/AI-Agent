import { useState } from 'react';
import {
  Bell,
  BookOpen,
  Calculator,
  CalendarClock,
  CheckCircle2,
  CloudSun,
  FileText,
  ListTodo,
  MessageSquare,
  Moon,
  RefreshCw,
  Sun,
} from 'lucide-react';

const CAPABILITIES = [
  { title: 'General Chat', desc: 'Ask everyday questions and get clear, helpful answers.', icon: MessageSquare },
  { title: 'Document Reading', desc: 'Upload files and ask questions with page references.', icon: BookOpen },
  { title: 'My Tasks', desc: 'Organize priorities, due dates, and daily summaries.', icon: ListTodo },
  { title: 'Weather Updates', desc: 'Check live conditions and weekly forecasts for any city.', icon: CloudSun },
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
}) {
  const [refreshing, setRefreshing] = useState(false);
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

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await onRefreshHealth?.();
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
    <div className="mx-auto max-w-4xl p-4 sm:p-6 space-y-6 animate-fade-in">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">Settings</h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Customize your appearance, chat preferences, and documents.
          </p>
        </div>
        <button
          onClick={handleRefresh}
          disabled={refreshing}
          className="inline-flex items-center gap-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3.5 py-2 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800 transition"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {/* Assistant Status */}
      <div className="flex items-center justify-between rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5">
        <div className="flex items-center gap-3">
          <div className={`rounded-xl p-2.5 ${ready ? 'bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-400' : 'bg-amber-50 text-amber-600 dark:bg-amber-950/60 dark:text-amber-400'}`}>
            <CheckCircle2 className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-semibold text-slate-900 dark:text-white">
              {ready ? 'Assistant is ready' : 'Assistant is starting up'}
            </div>
            <div className="text-xs text-slate-500 dark:text-slate-400">
              {ready
                ? 'Everything is working normally and ready to help.'
                : 'Some features may take a moment to reconnect. Click Refresh to check again.'}
            </div>
          </div>
        </div>
      </div>

      {/* Appearance & Preferences */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 divide-y divide-slate-200 dark:divide-slate-800">
        {/* Theme */}
        <div className="flex items-center justify-between gap-4 p-5">
          <div className="flex items-center gap-3">
            <div className="rounded-xl bg-slate-100 dark:bg-slate-800 p-2 text-indigo-600 dark:text-indigo-400">
              {theme === 'dark' ? <Moon className="h-4 w-4" /> : <Sun className="h-4 w-4" />}
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">Appearance</div>
              <div className="text-xs text-slate-500 dark:text-slate-400">
                Switch between light and dark theme.
              </div>
            </div>
          </div>
          <button
            onClick={onToggleTheme}
            className="rounded-xl border border-slate-200 dark:border-slate-700 px-3.5 py-2 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition"
          >
            {theme === 'dark' ? 'Switch to Light' : 'Switch to Dark'}
          </button>
        </div>

        {/* Chat Preferences */}
        <div className="flex items-center justify-between gap-4 p-5">
          <div className="flex items-center gap-3">
            <div className="rounded-xl bg-slate-100 dark:bg-slate-800 p-2 text-indigo-600 dark:text-indigo-400">
              <MessageSquare className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">Chat Preferences</div>
              <div className="text-xs text-slate-500 dark:text-slate-400">
                Automatically look up your uploaded documents when helpful.
              </div>
            </div>
          </div>
          <button
            onClick={() => onToggleRag?.(!useRag)}
            className={`relative inline-flex h-6 w-11 items-center rounded-full transition ${
              useRag ? 'bg-indigo-600' : 'bg-slate-300 dark:bg-slate-700'
            }`}
            role="switch"
            aria-checked={Boolean(useRag)}
          >
            <span
              className={`inline-block h-4 w-4 transform rounded-full bg-white transition ${
                useRag ? 'translate-x-6' : 'translate-x-1'
              }`}
            />
          </button>
        </div>

        {/* Notification Preferences */}
        <div className="flex items-center justify-between gap-4 p-5">
          <div className="flex items-center gap-3">
            <div className="rounded-xl bg-slate-100 dark:bg-slate-800 p-2 text-indigo-600 dark:text-indigo-400">
              <Bell className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">Task Reminders</div>
              <div className="text-xs text-slate-500 dark:text-slate-400">
                Highlight upcoming and overdue tasks on your Home screen.
              </div>
            </div>
          </div>
          <button
            onClick={toggleReminders}
            className={`relative inline-flex h-6 w-11 items-center rounded-full transition ${
              notificationsEnabled ? 'bg-indigo-600' : 'bg-slate-300 dark:bg-slate-700'
            }`}
            role="switch"
            aria-checked={notificationsEnabled}
          >
            <span
              className={`inline-block h-4 w-4 transform rounded-full bg-white transition ${
                notificationsEnabled ? 'translate-x-6' : 'translate-x-1'
              }`}
            />
          </button>
        </div>

        {/* Document Management */}
        <div className="flex items-center justify-between gap-4 p-5">
          <div className="flex items-center gap-3">
            <div className="rounded-xl bg-slate-100 dark:bg-slate-800 p-2 text-indigo-600 dark:text-indigo-400">
              <FileText className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">Document Management</div>
              <div className="text-xs text-slate-500 dark:text-slate-400">
                You have {documentCount} saved document{documentCount === 1 ? '' : 's'}.
              </div>
            </div>
          </div>
          <button
            onClick={onOpenDocuments}
            className="rounded-xl border border-slate-200 dark:border-slate-700 px-3.5 py-2 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition"
          >
            Manage Documents
          </button>
        </div>
      </div>

      {/* Assistant Capabilities */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5">
        <h3 className="text-sm font-semibold text-slate-900 dark:text-white mb-4">Assistant Capabilities</h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {CAPABILITIES.map(({ title, desc, icon: Icon }) => (
            <div
              key={title}
              className="rounded-xl border border-slate-200/70 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/60 p-3.5"
            >
              <Icon className="h-4 w-4 text-indigo-500" />
              <div className="mt-2 text-xs font-semibold text-slate-800 dark:text-slate-100">{title}</div>
              <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">{desc}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
