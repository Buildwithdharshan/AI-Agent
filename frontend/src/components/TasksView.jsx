import { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  Calendar,
  CheckCircle2,
  Circle,
  Loader2,
  Pencil,
  Plus,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import { api } from '../lib/api';
import { formatShortDate } from '../lib/format';
import { ConfirmDialog } from './ConfirmDialog';

const PRIORITY_BADGE = {
  critical: 'bg-red-100 text-red-700 dark:bg-red-950/70 dark:text-red-300',
  high: 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300',
  medium: 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  low: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
};

const STATUS_BADGE = {
  pending: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300',
  in_progress: 'bg-cyan-100 text-cyan-700 dark:bg-cyan-950/60 dark:text-cyan-300',
  overdue: 'bg-red-100 text-red-700 dark:bg-red-950/70 dark:text-red-300',
  completed: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300',
  cancelled: 'bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-400',
};

export function TasksView() {
  const [tasks, setTasks] = useState([]);
  const [counts, setCounts] = useState({ pending: 0, in_progress: 0, overdue: 0, completed: 0 });
  const [statusFilter, setStatusFilter] = useState('all');
  const [priorityFilter, setPriorityFilter] = useState('all');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [priority, setPriority] = useState('medium');
  const [dueDate, setDueDate] = useState('');
  const [estimatedMinutes, setEstimatedMinutes] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const [deleteTarget, setDeleteTarget] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [editTarget, setEditTarget] = useState(null);
  const [editSaving, setEditSaving] = useState(false);

  const fetchTasks = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listTasks(statusFilter, priorityFilter);
      setTasks(res.tasks || []);
      setCounts({
        pending: res.pending_count || 0,
        in_progress: res.in_progress_count || 0,
        overdue: res.overdue_count || 0,
        completed: res.completed_count || 0,
      });
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [statusFilter, priorityFilter]);

  useEffect(() => {
    fetchTasks();
  }, [fetchTasks]);

  const handleCreate = async (e) => {
    e.preventDefault();
    if (!title.trim()) return;
    setSubmitting(true);
    setError(null);
    try {
      await api.createTask({
        title: title.trim(),
        description: description.trim() || null,
        priority,
        due_date: dueDate || null,
        estimated_minutes: estimatedMinutes ? Number(estimatedMinutes) : null,
      });
      setTitle('');
      setDescription('');
      setPriority('medium');
      setDueDate('');
      setEstimatedMinutes('');
      fetchTasks();
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  const handleToggleComplete = async (task) => {
    try {
      if (task.status === 'completed') {
        await api.updateTask(task.id, { status: 'pending' });
      } else {
        await api.completeTask(task.id);
      }
      fetchTasks();
    } catch (err) {
      setError(err.message);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    try {
      await api.deleteTask(deleteTarget.id);
      setDeleteTarget(null);
      fetchTasks();
    } catch (err) {
      setError(err.message);
      setDeleteTarget(null);
    }
  };

  const handleSaveEdit = async (e) => {
    e.preventDefault();
    if (!editTarget || !editTarget.title.trim()) return;
    setEditSaving(true);
    setError(null);
    try {
      await api.updateTask(editTarget.id, {
        title: editTarget.title.trim(),
        description: editTarget.description?.trim() || null,
        priority: editTarget.priority,
        status: editTarget.status,
        due_date: editTarget.due_date || null,
      });
      setEditTarget(null);
      fetchTasks();
    } catch (err) {
      setError(err.message);
    } finally {
      setEditSaving(false);
    }
  };

  const visibleTasks = searchQuery.trim()
    ? tasks.filter((t) => {
        const q = searchQuery.trim().toLowerCase();
        return (
          t.title.toLowerCase().includes(q) ||
          (t.description || '').toLowerCase().includes(q) ||
          t.id.toLowerCase().includes(q)
        );
      })
    : tasks;

  return (
    <div className="mx-auto max-w-4xl p-4 sm:p-6 space-y-6 animate-fade-in">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">My Tasks</h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Keep track of everything you need to do. You can also add or update tasks right in Chat.
          </p>
        </div>
        <div className="flex flex-wrap gap-2 text-xs font-medium">
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-3 py-1.5">
            Pending: <span className="font-bold text-indigo-600 dark:text-indigo-400">{counts.pending}</span>
          </div>
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-3 py-1.5">
            In Progress: <span className="font-bold text-cyan-600 dark:text-cyan-400">{counts.in_progress}</span>
          </div>
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-3 py-1.5">
            Overdue: <span className="font-bold text-red-600 dark:text-red-400">{counts.overdue}</span>
          </div>
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-3 py-1.5">
            Done: <span className="font-bold text-emerald-600 dark:text-emerald-400">{counts.completed}</span>
          </div>
        </div>
      </div>

      {/* Create Task Form */}
      <form
        onSubmit={handleCreate}
        className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 sm:p-5 space-y-3"
      >
        <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="New task title..."
            className="sm:col-span-6 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-3.5 py-2 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
          />
          <select
            value={priority}
            onChange={(e) => setPriority(e.target.value)}
            className="sm:col-span-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-3 py-2 text-sm outline-none focus:border-indigo-500"
          >
            <option value="low">Low</option>
            <option value="medium">Medium</option>
            <option value="high">High</option>
            <option value="critical">Critical</option>
          </select>
          <input
            type="date"
            value={dueDate}
            onChange={(e) => setDueDate(e.target.value)}
            className="sm:col-span-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-3 py-2 text-sm outline-none focus:border-indigo-500"
          />
          <button
            type="submit"
            disabled={submitting || !title.trim()}
            className="sm:col-span-2 inline-flex items-center justify-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50 transition"
          >
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
            Add
          </button>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
          <input
            type="text"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Optional description..."
            className="sm:col-span-9 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-3.5 py-2 text-xs outline-none focus:border-indigo-500"
          />
          <input
            type="number"
            min="1"
            max="10080"
            value={estimatedMinutes}
            onChange={(e) => setEstimatedMinutes(e.target.value)}
            placeholder="Est. mins"
            className="sm:col-span-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-3.5 py-2 text-xs outline-none focus:border-indigo-500"
          />
        </div>
      </form>

      {/* Filters */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-1">
          {[
            ['all', 'All'],
            ['pending', 'Pending'],
            ['in_progress', 'In Progress'],
            ['overdue', 'Overdue'],
            ['completed', 'Completed'],
            ['cancelled', 'Cancelled'],
          ].map(([st, label]) => (
            <button
              key={st}
              onClick={() => setStatusFilter(st)}
              className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                statusFilter === st
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search tasks..."
              className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 py-1.5 pl-8 pr-3 text-xs outline-none focus:border-indigo-500"
            />
          </div>
          <select
            value={priorityFilter}
            onChange={(e) => setPriorityFilter(e.target.value)}
            className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-3 py-1.5 text-xs font-medium outline-none"
          >
            <option value="all">All priorities</option>
            <option value="critical">Critical priority</option>
            <option value="high">High priority</option>
            <option value="medium">Medium priority</option>
            <option value="low">Low priority</option>
          </select>
        </div>
      </div>

      {error && (
        <div className="flex items-start gap-2.5 rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 p-3.5 text-sm text-rose-700 dark:text-rose-300">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Task List */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
        {loading ? (
          <div className="flex items-center justify-center p-10 text-sm text-slate-400 gap-2">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading tasks...
          </div>
        ) : visibleTasks.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500 dark:text-slate-400">
            No tasks match your current filters.
          </div>
        ) : (
          <div className="divide-y divide-slate-200 dark:divide-slate-800">
            {visibleTasks.map((task) => {
              const done = task.status === 'completed';
              return (
                <div
                  key={task.id}
                  className="flex items-start gap-3 px-4 sm:px-5 py-3.5 hover:bg-slate-50 dark:hover:bg-slate-800/40 transition"
                >
                  <button
                    onClick={() => handleToggleComplete(task)}
                    className={`mt-0.5 shrink-0 transition ${
                      done ? 'text-emerald-500' : 'text-slate-400 hover:text-indigo-500'
                    }`}
                    title={done ? 'Mark pending' : 'Mark completed'}
                  >
                    {done ? <CheckCircle2 className="h-5 w-5" /> : <Circle className="h-5 w-5" />}
                  </button>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`text-sm font-medium ${
                          done ? 'line-through text-slate-400' : 'text-slate-900 dark:text-slate-100'
                        }`}
                      >
                        {task.title}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                          PRIORITY_BADGE[task.priority] || PRIORITY_BADGE.medium
                        }`}
                      >
                        {task.priority}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                          STATUS_BADGE[task.status] || STATUS_BADGE.pending
                        }`}
                      >
                        {String(task.status).replace('_', ' ')}
                      </span>
                      {task.estimated_minutes && (
                        <span className="text-[11px] text-slate-500 dark:text-slate-400">
                          ~{task.estimated_minutes}m
                        </span>
                      )}
                      {task.due_date && (
                        <span className="inline-flex items-center gap-1 text-[11px] text-slate-500 dark:text-slate-400">
                          <Calendar className="h-3 w-3" />
                          {formatShortDate(task.due_date)}
                        </span>
                      )}
                    </div>
                    {task.description && (
                      <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{task.description}</p>
                    )}
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      onClick={() => setEditTarget({ ...task, due_date: task.due_date || '' })}
                      className="rounded-lg p-1.5 text-slate-400 hover:bg-indigo-100 hover:text-indigo-600 dark:hover:bg-indigo-950/60 dark:hover:text-indigo-400 transition"
                      title="Edit task"
                    >
                      <Pencil className="h-4 w-4" />
                    </button>
                    <button
                      onClick={() => setDeleteTarget(task)}
                      className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-100 hover:text-rose-600 dark:hover:bg-rose-950/60 dark:hover:text-rose-400 transition"
                      title="Delete task"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {editTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-sm p-4 animate-fade-in">
          <form
            onSubmit={handleSaveEdit}
            className="w-full max-w-md rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 shadow-2xl space-y-3"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-slate-900 dark:text-white">Edit Task</h3>
              <button type="button" onClick={() => setEditTarget(null)} className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800">
                <X className="h-4 w-4" />
              </button>
            </div>
            <input
              type="text"
              value={editTarget.title}
              onChange={(e) => setEditTarget((prev) => ({ ...prev, title: e.target.value }))}
              placeholder="Task title"
              className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-3 py-2 text-sm outline-none focus:border-indigo-500"
            />
            <textarea
              rows={2}
              value={editTarget.description || ''}
              onChange={(e) => setEditTarget((prev) => ({ ...prev, description: e.target.value }))}
              placeholder="Description (optional)"
              className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-3 py-2 text-xs outline-none focus:border-indigo-500"
            />
            <div className="grid grid-cols-3 gap-2">
              <select
                value={editTarget.priority}
                onChange={(e) => setEditTarget((prev) => ({ ...prev, priority: e.target.value }))}
                className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2 py-2 text-xs outline-none"
              >
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
                <option value="critical">Critical</option>
              </select>
              <select
                value={editTarget.status}
                onChange={(e) => setEditTarget((prev) => ({ ...prev, status: e.target.value }))}
                className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2 py-2 text-xs outline-none"
              >
                <option value="pending">Pending</option>
                <option value="in_progress">In Progress</option>
                <option value="completed">Completed</option>
                <option value="cancelled">Cancelled</option>
              </select>
              <input
                type="date"
                value={editTarget.due_date || ''}
                onChange={(e) => setEditTarget((prev) => ({ ...prev, due_date: e.target.value }))}
                className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2 py-2 text-xs outline-none"
              />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setEditTarget(null)} className="rounded-xl border border-slate-200 dark:border-slate-700 px-3.5 py-1.5 text-xs font-medium">
                Cancel
              </button>
              <button type="submit" disabled={editSaving || !editTarget.title.trim()} className="rounded-xl bg-indigo-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50">
                {editSaving ? 'Saving...' : 'Save Changes'}
              </button>
            </div>
          </form>
        </div>
      )}

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete task?"
        message={`Are you sure you want to permanently delete '${deleteTarget?.title}'?`}
        confirmLabel="Delete Task"
        onConfirm={handleConfirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
