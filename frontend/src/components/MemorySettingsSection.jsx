import { useCallback, useEffect, useState } from 'react';
import { Brain, Check, Pencil, Plus, Trash2, X } from 'lucide-react';
import { api } from '../lib/api';

const MEMORY_TYPE_LABELS = {
  identity: 'Identity',
  profession: 'Profession',
  technical_background: 'Technical Background',
  learning_goal: 'Learning Goal',
  project: 'Project',
  communication_preference: 'Communication Preference',
  technical_preference: 'Technical Preference',
  instruction: 'Instruction',
  correction: 'Correction',
  explicit: 'Saved Note',
};

const MEMORY_TYPE_OPTIONS = Object.entries(MEMORY_TYPE_LABELS);

export function MemorySettingsSection() {
  const [memories, setMemories] = useState([]);
  const [byType, setByType] = useState({});
  const [filterType, setFilterType] = useState('all');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');

  const [editingId, setEditingId] = useState(null);
  const [editValue, setEditValue] = useState('');
  const [showAdd, setShowAdd] = useState(false);
  const [newType, setNewType] = useState('explicit');
  const [newKey, setNewKey] = useState('');
  const [newValue, setNewValue] = useState('');
  const [confirmClear, setConfirmClear] = useState(false);
  const [busy, setBusy] = useState(false);

  const loadMemories = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const data = await api.listMemories(filterType === 'all' ? null : filterType);
      setMemories(data?.memories || []);
      setByType(data?.by_type || {});
    } catch (err) {
      setError(err.message || 'Could not load saved memories.');
    } finally {
      setLoading(false);
    }
  }, [filterType]);

  useEffect(() => {
    loadMemories();
  }, [loadMemories]);

  const handleAdd = async (e) => {
    e.preventDefault();
    if (!newKey.trim() || !newValue.trim()) return;
    setBusy(true);
    setError('');
    setStatus('');
    try {
      await api.createMemory({
        memory_type: newType,
        memory_key: newKey.trim(),
        memory_value: newValue.trim(),
      });
      setNewKey('');
      setNewValue('');
      setShowAdd(false);
      setStatus('Memory saved.');
      await loadMemories();
    } catch (err) {
      setError(err.message || 'Could not save memory.');
    } finally {
      setBusy(false);
    }
  };

  const handleSaveEdit = async (mem) => {
    if (!editValue.trim()) return;
    setBusy(true);
    setError('');
    setStatus('');
    try {
      await api.updateMemory(mem.id, { memory_value: editValue.trim() });
      setEditingId(null);
      setStatus('Memory updated.');
      await loadMemories();
    } catch (err) {
      setError(err.message || 'Could not update memory.');
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (mem) => {
    setError('');
    setStatus('');
    try {
      await api.deleteMemory(mem.id);
      setStatus('Memory deleted.');
      await loadMemories();
    } catch (err) {
      setError(err.message || 'Could not delete memory.');
    }
  };

  const handleClearAll = async () => {
    setBusy(true);
    setError('');
    setStatus('');
    try {
      const res = await api.clearMemories();
      setConfirmClear(false);
      setStatus(`Cleared ${res?.deleted_count ?? 0} saved memories.`);
      await loadMemories();
    } catch (err) {
      setError(err.message || 'Could not clear memories.');
    } finally {
      setBusy(false);
    }
  };

  const activeTypes = Object.keys(byType);

  return (
    <div className="glass-card rounded-3xl p-5 sm:p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3.5">
          <div className="rounded-2xl bg-[#8b5cf6]/16 p-2.5 text-violet-700 dark:text-[#c4b5fd]">
            <Brain className="h-4 w-4" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
              Memory Management
            </h3>
            <p className="text-xs text-slate-500 dark:text-[#8ea9d0]">
              Private facts and preferences Nexora AI remembers across your conversations.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowAdd((v) => !v)}
            className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-medium"
          >
            <Plus className="h-3.5 w-3.5" />
            Add Memory
          </button>
          {memories.length > 0 && !confirmClear && (
            <button
              type="button"
              onClick={() => setConfirmClear(true)}
              className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-medium text-rose-600 dark:text-rose-400"
            >
              <Trash2 className="h-3.5 w-3.5" />
              Clear All
            </button>
          )}
        </div>
      </div>

      {confirmClear && (
        <div className="glass-alert-warning flex flex-wrap items-center justify-between gap-3 rounded-2xl px-4 py-3 text-xs">
          <span>Delete all of your saved personal memories? This cannot be undone.</span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setConfirmClear(false)}
              className="glass-btn-secondary rounded-xl px-3 py-1.5 font-medium"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={handleClearAll}
              className="rounded-xl bg-rose-500/90 px-3 py-1.5 font-semibold text-white hover:bg-rose-500 transition"
            >
              Confirm Clear
            </button>
          </div>
        </div>
      )}

      {error && (
        <div className="glass-alert-error rounded-2xl px-4 py-2.5 text-xs text-rose-700 dark:text-rose-200">
          {error}
        </div>
      )}
      {status && (
        <div className="glass-alert-success rounded-2xl px-4 py-2.5 text-xs text-teal-800 dark:text-[#5eead4]">
          {status}
        </div>
      )}

      {showAdd && (
        <form onSubmit={handleAdd} className="glass-card-subtle rounded-2xl p-4 space-y-3 text-xs">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Category</span>
              <select
                value={newType}
                onChange={(e) => setNewType(e.target.value)}
                className="glass-input w-full rounded-xl px-3 py-2 cursor-pointer"
              >
                {MEMORY_TYPE_OPTIONS.map(([val, label]) => (
                  <option key={val} value={val}>{label}</option>
                ))}
              </select>
            </label>
            <label className="block space-y-1">
              <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Label / Key</span>
              <input
                required
                value={newKey}
                onChange={(e) => setNewKey(e.target.value)}
                placeholder="e.g., communication_preference"
                className="glass-input w-full rounded-xl px-3 py-2"
              />
            </label>
          </div>
          <label className="block space-y-1">
            <span className="font-medium text-slate-600 dark:text-[#b4c5e0]">Value</span>
            <input
              required
              value={newValue}
              onChange={(e) => setNewValue(e.target.value)}
              placeholder="e.g., Prefer concise bullet-point explanations"
              className="glass-input w-full rounded-xl px-3 py-2"
            />
          </label>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowAdd(false)}
              className="glass-btn-secondary rounded-xl px-3.5 py-1.5 font-medium"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busy}
              className="nexora-btn-primary rounded-xl px-4 py-1.5 font-semibold"
            >
              {busy ? 'Saving...' : 'Save Memory'}
            </button>
          </div>
        </form>
      )}

      {activeTypes.length > 1 && (
        <div className="flex flex-wrap gap-1.5 text-[11px]">
          <button
            type="button"
            onClick={() => setFilterType('all')}
            className={`rounded-full px-3 py-1 font-medium transition ${
              filterType === 'all'
                ? 'glass-conv-item-active text-teal-800 dark:text-[#01e5d4]'
                : 'glass-pill text-slate-600 dark:text-[#9cb2d3]'
            }`}
          >
            All
          </button>
          {activeTypes.map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setFilterType(t)}
              className={`rounded-full px-3 py-1 font-medium transition ${
                filterType === t
                  ? 'glass-conv-item-active text-teal-800 dark:text-[#01e5d4]'
                  : 'glass-pill text-slate-600 dark:text-[#9cb2d3]'
              }`}
            >
              {MEMORY_TYPE_LABELS[t] || t} ({byType[t]})
            </button>
          ))}
        </div>
      )}

      {loading ? (
        <p className="text-xs text-slate-500 dark:text-[#8ea9d0] py-4 text-center">Loading memories...</p>
      ) : memories.length === 0 ? (
        <div className="glass-card-subtle rounded-2xl p-5 text-center text-xs text-slate-500 dark:text-[#8ea9d0]">
          No saved memories yet. Tell Nexora AI things like <em>&ldquo;My name is...&rdquo;</em> or <em>&ldquo;I prefer beginner-friendly explanations&rdquo;</em> and it will remember them automatically.
        </div>
      ) : (
        <div className="glass-card-subtle glass-divide-y rounded-2xl overflow-hidden">
          {memories.map((mem) => {
            const isEditing = editingId === mem.id;
            return (
              <div key={mem.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded-full bg-[#8b5cf6]/16 px-2 py-0.5 text-[10px] font-semibold text-violet-800 dark:text-[#d8b4fe]">
                      {MEMORY_TYPE_LABELS[mem.memory_type] || mem.memory_type}
                    </span>
                    <span className="font-semibold text-slate-800 dark:text-slate-100">
                      {mem.memory_key.replace(/_/g, ' ')}
                    </span>
                    {mem.version > 1 && (
                      <span className="text-[10px] text-slate-400 dark:text-[#6c83a6]">
                        v{mem.version}
                      </span>
                    )}
                  </div>
                  {isEditing ? (
                    <div className="flex items-center gap-2 pt-1">
                      <input
                        autoFocus
                        value={editValue}
                        onChange={(e) => setEditValue(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') handleSaveEdit(mem);
                          if (e.key === 'Escape') setEditingId(null);
                        }}
                        className="glass-input flex-1 rounded-lg px-2.5 py-1.5 text-xs"
                      />
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleSaveEdit(mem)}
                        className="rounded-lg p-1.5 text-emerald-600 dark:text-[#01e5d4] hover:bg-emerald-500/15 transition"
                        aria-label="Save memory"
                      >
                        <Check className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditingId(null)}
                        className="rounded-lg p-1.5 text-slate-400 hover:bg-white/10 transition"
                        aria-label="Cancel edit"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ) : (
                    <div className="text-slate-600 dark:text-[#b4c5e0] break-words">
                      {mem.memory_value}
                    </div>
                  )}
                </div>
                {!isEditing && (
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => {
                        setEditingId(mem.id);
                        setEditValue(mem.memory_value);
                      }}
                      className="glass-icon-btn rounded-lg p-1.5"
                      title="Edit memory"
                      aria-label={`Edit ${mem.memory_key}`}
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDelete(mem)}
                      className="glass-icon-btn rounded-lg p-1.5 text-rose-500 hover:text-rose-400"
                      title="Delete memory"
                      aria-label={`Delete ${mem.memory_key}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
