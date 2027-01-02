import { Calendar, CheckCircle2, Circle, Clock, Trash2 } from 'lucide-react';
import { formatShortDate } from '../lib/format';

const PRIORITY_BADGE = {
  critical: 'bg-red-500/16 text-red-700 dark:text-red-300',
  high: 'bg-rose-500/16 text-rose-700 dark:text-rose-300',
  medium: 'bg-amber-500/16 text-amber-700 dark:text-amber-300',
  low: 'bg-slate-500/15 text-slate-600 dark:text-slate-300',
};

export function TaskCards({ tasks = [], onAction }) {
  if (!tasks || !tasks.length) return null;

  return (
    <div className="glass-card rounded-2xl overflow-hidden">
      <div className="glass-divide-y">
        {tasks.map((t) => {
          const done = t.status === 'completed';
          return (
            <div
              key={t.id}
              className="flex items-center justify-between gap-3 px-4 py-3 text-xs hover:bg-[var(--surface-glass-hover)] transition"
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <button
                  onClick={() => onAction?.(`Mark task ${t.id} as ${done ? 'pending' : 'completed'}`)}
                  className={done ? 'text-emerald-400' : 'text-slate-400 hover:text-[#01e5d4] transition'}
                  title={done ? 'Mark pending' : 'Mark completed'}
                >
                  {done ? <CheckCircle2 className="h-4 w-4" /> : <Circle className="h-4 w-4" />}
                </button>
                <div className="min-w-0">
                  <div className={`truncate font-medium ${done ? 'line-through text-slate-400 dark:text-[#6c83a6]' : 'text-slate-900 dark:text-slate-100'}`}>
                    {t.title}
                  </div>
                  <div className="flex flex-wrap items-center gap-2 text-[10px] text-slate-500 dark:text-[#7f98bc] mt-0.5">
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
                <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold uppercase ${PRIORITY_BADGE[t.priority] || PRIORITY_BADGE.medium}`}>
                  {t.priority}
                </span>
                {t.status !== 'in_progress' && !done && onAction && (
                  <button
                    onClick={() => onAction(`Move task ${t.id} to in progress`)}
                    className="glass-icon-btn rounded-lg p-1.5 hover:text-teal-600 dark:hover:text-[#01e5d4]"
                    title="Mark in progress"
                  >
                    <Clock className="h-3.5 w-3.5" />
                  </button>
                )}
                {onAction && (
                  <button
                    onClick={() => onAction(`Delete task ${t.id}`)}
                    className="glass-icon-btn rounded-lg p-1.5 hover:text-rose-600 dark:hover:text-rose-400"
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
