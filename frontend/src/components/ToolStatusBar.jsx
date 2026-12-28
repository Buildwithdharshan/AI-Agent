import { Calculator, CheckCircle2, Clock, CloudSun, FileSearch, FileText, History, ListTodo, Loader2, XCircle } from 'lucide-react';

const TOOL_META = {
  weather_lookup: { label: 'Weather', icon: CloudSun },
  calculator: { label: 'Quick Math', icon: Calculator },
  task_management: { label: 'My Tasks', icon: ListTodo },
  datetime_info: { label: 'Date & Time', icon: Clock },
  document_retrieval: { label: 'Finding Information', icon: FileSearch },
  chat_history: { label: 'Chat History', icon: History },
  document_management: { label: 'My Documents', icon: FileText },
};

export function ToolStatusBar({ tools = [] }) {
  if (!tools.length) return null;

  return (
    <div className="flex flex-wrap gap-2">
      {tools.map((tool, idx) => {
        const meta = TOOL_META[tool.tool_name] || { label: 'Assistant Task', icon: Clock };
        const Icon = meta.icon;
        const isRunning = tool.state === 'running';
        const isOk = tool.state === 'done' || tool.success === true;

        return (
          <div
            key={`${tool.tool_name}-${idx}`}
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition ${
              isRunning
                ? 'border-indigo-300 bg-indigo-50 text-indigo-700 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300'
                : isOk
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/50 dark:text-emerald-300'
                  : 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-300'
            }`}
          >
            {isRunning ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : isOk ? (
              <CheckCircle2 className="h-3.5 w-3.5" />
            ) : (
              <XCircle className="h-3.5 w-3.5" />
            )}
            <Icon className="h-3.5 w-3.5 opacity-80" />
            <span>{meta.label}</span>
          </div>
        );
      })}
    </div>
  );
}
