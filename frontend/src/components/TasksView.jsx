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
  critical: 'bg-red-500/16 text-red-700 dark:text-red-300',
  high: 'bg-rose-500/16 text-rose-700 dark:text-rose-300',
  medium: 'bg-amber-500/16 text-amber-700 dark:text-amber-300',
  low: 'bg-slate-500/15 text-slate-600 dark:text-[#9cb2d3]',
};

const STATUS_BADGE = {
  pending: 'bg-[#5886c1]/16 text-blue-700 dark:text-[#93c5fd]',
  in_progress: 'bg-[#01e5d4]/16 text-teal-800 dark:text-[#5eead4]',
  overdue: 'bg-rose-500/16 text-rose-700 dark:text-rose-300',
  completed: 'bg-emerald-500/16 text-emerald-700 dark:text-emerald-300',
  cancelled: 'bg-slate-500/16 text-slate-600 dark:text-slate-400',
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
    <div className="mx-auto max-w-4xl p-4 sm:p-6 lg:p-8 space-y-6 animate-fade-in">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">My Tasks</h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-[#9cb2d3]">
            Keep track of everything you need to do. You can also add or update tasks right in Chat.
          </p>
        </div>
        <div className="flex flex-wrap gap-2 text-xs font-medium">
          <div className="glass-card rounded-xl px-3.5 py-2">
            Pending: <span className="font-bold text-blue-600 dark:text-[#93c5fd]">{counts.pending}</span>
          </div>
          <div className="glass-card rounded-xl px-3.5 py-2">
            In Progress: <span className="font-bold text-teal-700 dark:text-[#01e5d4]">{counts.in_progress}</span>
          </div>
          <div className="glass-card rounded-xl px-3.5 py-2">
            Overdue: <span className="font-bold text-rose-600 dark:text-rose-400">{counts.overdue}</span>
          </div>
          <div className="glass-card rounded-xl px-3.5 py-2">
            Done: <span className="font-bold text-emerald-600 dark:text-emerald-400">{counts.completed}</span>
          </div>
        </div>
      </div>

      {/* Create Task Form */}
      <form
        onSubmit={handleCreate}
        className="glass-card rounded-3xl p-4 sm:p-5 space-y-3"
      >
        <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="New task title..."
            className="glass-input sm:col-span-6 rounded-xl px-3.5 py-2.5 text-sm"
          />
          <select
            value={priority}
            onChange={(e) => setPriority(e.target.value)}
            aria-label="Task priority"
            className="glass-input sm:col-span-2 rounded-xl px-3 py-2.5 text-sm cursor-pointer"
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
            aria-label="Task due date"
            className="glass-input sm:col-span-2 rounded-xl px-3 py-2.5 text-sm"
          />
          <button
            type="submit"
            disabled={submitting || !title.trim()}
            className="nexora-btn-primary sm:col-span-2 inline-flex items-center justify-center gap-1.5 rounded-xl px-4 py-2.5 text-sm"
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
            className="glass-input sm:col-span-9 rounded-xl px-3.5 py-2 text-xs"
          />
          <input
            type="number"
            min="1"
            max="10080"
            value={estimatedMinutes}
            onChange={(e) => setEstimatedMinutes(e.target.value)}
            placeholder="Est. mins"
            className="glass-input sm:col-span-3 rounded-xl px-3.5 py-2 text-xs"
          />
        </div>
      </form>

      {/* Filters */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="glass-card flex flex-wrap gap-1 rounded-2xl p-1.5">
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
              className={`rounded-xl px-3 py-1.5 text-xs font-medium transition ${
                statusFilter === st
                  ? 'glass-conv-item-active text-teal-800 dark:text-[#01e5d4]'
                  : 'text-slate-600 dark:text-[#9cb2d3] hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400 dark:text-[#6c83a6]" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search tasks..."
              aria-label="Search tasks"
              className="glass-input rounded-xl py-2 pl-9 pr-3 text-xs"
            />
          </div>
          <select
            value={priorityFilter}
            onChange={(e) => setPriorityFilter(e.target.value)}
            aria-label="Filter by priority"
            className="glass-input rounded-xl px-3 py-2 text-xs font-medium cursor-pointer"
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
        <div className="glass-alert-error flex items-start gap-2.5 rounded-2xl p-3.5 text-sm text-rose-700 dark:text-rose-200">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Task List */}
      <div className="glass-card rounded-3xl overflow-hidden">
        {loading ? (
          <div className="flex items-center justify-center p-10 text-sm text-slate-400 dark:text-[#8ea9d0] gap-2">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading tasks...
          </div>
        ) : visibleTasks.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500 dark:text-[#8ea9d0]">
            No tasks match your current filters.
          </div>
        ) : (
          <div className="glass-divide-y">
            {visibleTasks.map((task) => {
              const done = task.status === 'completed';
              return (
                <div
                  key={task.id}
                  className="flex items-start gap-3.5 px-5 py-4 hover:bg-[var(--surface-glass-hover)] transition"
                >
                  <button
                    onClick={() => handleToggleComplete(task)}
                    className={`mt-0.5 shrink-0 transition ${
                      done ? 'text-emerald-400' : 'text-slate-400 hover:text-[#01e5d4]'
                    }`}
                    title={done ? 'Mark pending' : 'Mark completed'}
                  >
                    {done ? <CheckCircle2 className="h-5 w-5" /> : <Circle className="h-5 w-5" />}
                  </button>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`text-sm font-medium ${
                          done ? 'line-through text-slate-400 dark:text-[#6c83a6]' : 'text-slate-900 dark:text-slate-100'
                        }`}
                      >
                        {task.title}
                      </span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold uppercase ${
                          PRIORITY_BADGE[task.priority] || PRIORITY_BADGE.medium
                        }`}
                      >
                        {task.priority}
                      </span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold uppercase ${
                          STATUS_BADGE[task.status] || STATUS_BADGE.pending
                        }`}
                      >
                        {String(task.status).replace('_', ' ')}
                      </span>
                      {task.estimated_minutes && (
                        <span className="text-[11px] text-slate-500 dark:text-[#7f98bc]">
                          ~{task.estimated_minutes}m
                        </span>
                      )}
                      {task.due_date && (
                        <span className="inline-flex items-center gap-1 text-[11px] text-slate-500 dark:text-[#7f98bc]">
                          <Calendar className="h-3 w-3" />
                          {formatShortDate(task.due_date)}
                        </span>
                      )}
                    </div>
                    {task.description && (
                      <p className="mt-1 text-xs text-slate-500 dark:text-[#8ea9d0]">{task.description}</p>
                    )}
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      onClick={() => setEditTarget({ ...task, due_date: task.due_date || '' })}
                      className="glass-icon-btn rounded-xl p-1.5 hover:text-teal-700 dark:hover:text-[#01e5d4]"
                      title="Edit task"
                      aria-label="Edit task"
                    >
                      <Pencil className="h-4 w-4" />
                    </button>
                    <button
                      onClick={() => setDeleteTarget(task)}
                      className="glass-icon-btn rounded-xl p-1.5 hover:text-rose-600 dark:hover:text-rose-400"
                      title="Delete task"
                      aria-label="Delete task"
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
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#02081a]/70 backdrop-blur-md p-4 animate-fade-in">
          <form
            onSubmit={handleSaveEdit}
            className="glass-modal w-full max-w-md rounded-3xl p-6 space-y-3.5 animate-scale-in"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-slate-900 dark:text-white">Edit Task</h3>
              <button
                type="button"
                onClick={() => setEditTarget(null)}
                className="glass-icon-btn rounded-xl p-1.5"
                aria-label="Close modal"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <input
              type="text"
              value={editTarget.title}
              onChange={(e) => setEditTarget((prev) => ({ ...prev, title: e.target.value }))}
              placeholder="Task title"
              className="glass-input w-full rounded-xl px-3.5 py-2.5 text-sm"
            />
            <textarea
              rows={2}
              value={editTarget.description || ''}
              onChange={(e) => setEditTarget((prev) => ({ ...prev, description: e.target.value }))}
              placeholder="Description (optional)"
              className="glass-input w-full rounded-xl px-3.5 py-2 text-xs"
            />
            <div className="grid grid-cols-3 gap-2.5">
              <select
                value={editTarget.priority}
                onChange={(e) => setEditTarget((prev) => ({ ...prev, priority: e.target.value }))}
                aria-label="Priority"
                className="glass-input rounded-xl px-2.5 py-2 text-xs cursor-pointer"
              >
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
                <option value="critical">Critical</option>
              </select>
              <select
                value={editTarget.status}
                onChange={(e) => setEditTarget((prev) => ({ ...prev, status: e.target.value }))}
                aria-label="Status"
                className="glass-input rounded-xl px-2.5 py-2 text-xs cursor-pointer"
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
                aria-label="Due date"
                className="glass-input rounded-xl px-2.5 py-2 text-xs"
              />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setEditTarget(null)} className="glass-btn-secondary rounded-xl px-4 py-2 text-xs font-medium">
                Cancel
              </button>
              <button type="submit" disabled={editSaving || !editTarget.title.trim()} className="nexora-btn-primary rounded-xl px-5 py-2 text-xs">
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
