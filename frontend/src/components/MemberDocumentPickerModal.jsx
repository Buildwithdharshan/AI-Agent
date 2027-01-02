import { useEffect, useMemo, useState } from 'react';
import { Check, CheckSquare, FileText, Search, Square, X } from 'lucide-react';

export function MemberDocumentPickerModal({
  open,
  member,
  documents = [],
  busy = false,
  onSave,
  onClose,
}) {
  const [selectedIds, setSelectedIds] = useState([]);
  const [query, setQuery] = useState('');

  useEffect(() => {
    if (open && member) {
      const initial = Array.isArray(member.assigned_document_ids)
        ? member.assigned_document_ids
        : member.assigned_document_id
          ? [member.assigned_document_id]
          : [];
      setSelectedIds(initial);
      setQuery('');
    }
  }, [open, member]);

  const filteredDocs = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return documents;
    return documents.filter((d) =>
      (d.document_name || d.filename || '').toLowerCase().includes(q)
    );
  }, [documents, query]);

  if (!open || !member) return null;

  const selectedSet = new Set(selectedIds);
  const allFilteredSelected =
    filteredDocs.length > 0 && filteredDocs.every((d) => selectedSet.has(d.id));

  const toggleDoc = (docId) => {
    setSelectedIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId]
    );
  };

  const handleToggleAllFiltered = () => {
    if (allFilteredSelected) {
      const filteredSet = new Set(filteredDocs.map((d) => d.id));
      setSelectedIds((prev) => prev.filter((id) => !filteredSet.has(id)));
    } else {
      const merged = new Set([...selectedIds, ...filteredDocs.map((d) => d.id)]);
      setSelectedIds(Array.from(merged));
    }
  };

  const handleSave = () => {
    const validIds = documents.map((d) => d.id);
    const validSet = new Set(validIds);
    onSave?.(selectedIds.filter((id) => validSet.has(id)));
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#02081a]/70 p-4 backdrop-blur-md">
      <div className="glass-modal w-full max-w-lg rounded-3xl p-6 text-slate-900 dark:text-slate-100 space-y-4 animate-scale-in">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 className="text-base font-bold tracking-tight">Assign Organization Documents</h3>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-[#8ea9d0]">
              Member: <span className="font-semibold text-slate-800 dark:text-white">{member.full_name}</span> ({member.email})
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="glass-icon-btn rounded-xl p-1.5"
            aria-label="Close modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="relative flex-1 min-w-[180px]">
            <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400 dark:text-[#6c83a6]" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search documents by filename..."
              aria-label="Search documents"
              className="glass-input w-full rounded-xl py-2 pl-9 pr-3 text-xs"
            />
          </div>
          <button
            type="button"
            onClick={handleToggleAllFiltered}
            disabled={filteredDocs.length === 0}
            className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3 py-2 text-[11px] font-medium disabled:opacity-50"
          >
            {allFilteredSelected ? (
              <>
                <Square className="h-3.5 w-3.5" /> Deselect All
              </>
            ) : (
              <>
                <CheckSquare className="h-3.5 w-3.5" /> Select All
              </>
            )}
          </button>
        </div>

        <div className="flex items-center justify-between text-[11px] text-slate-500 dark:text-[#8ea9d0]">
          <span>
            Available Organization Documents: <strong className="text-slate-800 dark:text-white">{documents.length}</strong>
          </span>
          <span className="rounded-full bg-[#01e5d4]/14 px-2.5 py-0.5 font-semibold text-teal-800 dark:text-[#5eead4]">
            {selectedIds.length} selected
          </span>
        </div>

        <div className="glass-card-subtle max-h-72 overflow-y-auto rounded-2xl glass-divide-y">
          {filteredDocs.length === 0 ? (
            <p className="p-6 text-center text-xs text-slate-500 dark:text-[#8ea9d0]">
              {documents.length === 0
                ? 'No documents uploaded in this organization yet.'
                : 'No documents match your search.'}
            </p>
          ) : (
            filteredDocs.map((doc) => {
              const checked = selectedSet.has(doc.id);
              const name = doc.document_name || doc.filename;
              return (
                <label
                  key={doc.id}
                  className={`flex items-center gap-3 px-4 py-3 text-xs cursor-pointer transition ${
                    checked ? 'bg-[#01e5d4]/10' : 'hover:bg-[var(--surface-glass-hover)]'
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggleDoc(doc.id)}
                    className="h-4 w-4 rounded accent-[#01e5d4] cursor-pointer"
                  />
                  <FileText className={`h-4 w-4 shrink-0 ${checked ? 'text-teal-600 dark:text-[#01e5d4]' : 'text-slate-400 dark:text-[#6c83a6]'}`} />
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-semibold text-slate-900 dark:text-white">{name}</div>
                    <div className="text-[10px] text-slate-500 dark:text-[#7f98bc]">
                      {(doc.file_type || 'DOC').toUpperCase()} · V{doc.latest_version_number || 1}
                    </div>
                  </div>
                  {checked && <Check className="h-4 w-4 shrink-0 text-teal-600 dark:text-[#01e5d4]" />}
                </label>
              );
            })
          )}
        </div>

        <p className="text-[11px] text-slate-500 dark:text-[#7f98bc]">
          This member will only be able to view and ask AI questions about the checked documents. Unchecking a document revokes access immediately.
        </p>

        <div className="flex items-center justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={onClose}
            className="glass-btn-secondary rounded-xl px-4 py-2 text-xs font-medium"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={handleSave}
            className="nexora-btn-primary rounded-xl px-5 py-2 text-xs font-bold"
          >
            {busy ? 'Saving...' : 'Save Assignments'}
          </button>
        </div>
      </div>
    </div>
  );
}
