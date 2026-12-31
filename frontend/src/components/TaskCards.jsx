import { Calendar, CheckCircle2, Circle, Clock, Trash2 } from 'lucide-react';
import { formatShortDate } from '../lib/format';

const PRIORITY_BADGE = {
  critical: 'bg-red-100 text-red-700 dark:bg-red-950/70 dark:text-red-300',
  high: 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300',
  medium: 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  low: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
};

export function TaskCards({ tasks = [], onAction }) {
  if (!tasks || !tasks.length) return null;

  return (
    <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden shadow-sm">
      <div className="divide-y divide-slate-200 dark:divide-slate-800">
        {tasks.map((t) => {
          const done = t.status === 'completed';
          return (
            <div
              key={t.id}
              className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs hover:bg-slate-50 dark:hover:bg-slate-800/40 transition"
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <button
                  onClick={() => onAction?.(`Mark task ${t.id} as ${done ? 'pending' : 'completed'}`)}
                  className={done ? 'text-emerald-500' : 'text-slate-400 hover:text-indigo-500'}
                  title={done ? 'Mark pending' : 'Mark completed'}
                >
                  {done ? <CheckCircle2 className="h-4 w-4" /> : <Circle className="h-4 w-4" />}
                </button>
                <div className="min-w-0">
                  <div className={`truncate font-medium ${done ? 'line-through text-slate-400' : 'text-slate-900 dark:text-slate-100'}`}>
                    {t.title}
                  </div>
                  <div className="flex flex-wrap items-center gap-2 text-[10px] text-slate-500 dark:text-slate-400 mt-0.5">
                    <span className="font-mono opacity-75">#{String(t.id).slice(0, 8)}</span>
                    <span className="capitalize">{String(t.status).replace('_', ' ')}</span>
                    {t.due_date && (
                      <span className="inline-flex items-center gap-0.5">
                        <Calendar className="h-3 w-3" /> {formatShortDate(t.due_date)}
                      </span>
                    )}
                  </div>
                </div>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${PRIORITY_BADGE[t.priority] || PRIORITY_BADGE.medium}`}>
                  {t.priority}
                </span>
                {t.status !== 'in_progress' && !done && onAction && (
                  <button
                    onClick={() => onAction(`Move task ${t.id} to in progress`)}
                    className="rounded-lg p-1 text-slate-400 hover:bg-cyan-100 hover:text-cyan-700 dark:hover:bg-cyan-950/60"
                    title="Mark in progress"
                  >
                    <Clock className="h-3.5 w-3.5" />
                  </button>
                )}
                {onAction && (
                  <button
                    onClick={() => onAction(`Delete task ${t.id}`)}
                    className="rounded-lg p-1 text-slate-400 hover:bg-rose-100 hover:text-rose-600 dark:hover:bg-rose-950/60"
                    title="Delete task"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
