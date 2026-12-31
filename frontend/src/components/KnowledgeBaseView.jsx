import { useRef, useState } from 'react';
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Eye,
  FileText,
  GitCompare,
  MessageSquare,
  ScanText,
  Search,
  Trash2,
  UploadCloud,
} from 'lucide-react';
import { api } from '../lib/api';
import { formatBytes, formatRelativeTime } from '../lib/format';
import { ConfirmDialog } from './ConfirmDialog';
import { UploadProgressCard } from './UploadProgressCard';
import { VersionDiffView } from './VersionDiffView';

const STATUS_BADGE = {
  completed: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300',
  indexed: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300',
  uploading: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300',
  processing: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300',
  extracting: 'bg-cyan-100 text-cyan-700 dark:bg-cyan-950/60 dark:text-cyan-300',
  chunking: 'bg-cyan-100 text-cyan-700 dark:bg-cyan-950/60 dark:text-cyan-300',
  embedding: 'bg-violet-100 text-violet-700 dark:bg-violet-950/60 dark:text-violet-300',
  indexing: 'bg-violet-100 text-violet-700 dark:bg-violet-950/60 dark:text-violet-300',
  failed: 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300',
};

const FRIENDLY_STATUS = {
  completed: 'Ready',
  indexed: 'Ready',
  uploading: 'Uploading',
  processing: 'Processing',
  extracting: 'Reading Text',
  chunking: 'Organizing',
  embedding: 'Preparing Search',
  indexing: 'Finishing',
  failed: 'Failed',
};

export function KnowledgeBaseView({
  documents,
  onDocumentsChanged,
  onUploadFile,
  jobs = [],
  onRetryJob,
  onCancelJob,
  onDismissJob,
  onReviewDecision,
  onOpenReference,
  onAskDocumentInChat,
  onStartOcrRetryJob,
}) {
  const fileInputRef = useRef(null);
  const [dragging, setDragging] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [expandedDocId, setExpandedDocId] = useState(null);
  const [versionsByDoc, setVersionsByDoc] = useState({});
  const [loadingVersions, setLoadingVersions] = useState(null);
  const [compareState, setCompareState] = useState(null); // { docId, diff }
  const [banner, setBanner] = useState(null);
  const [docSearch, setDocSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState('all');

  const filteredDocs = documents.filter((d) => {
    if (typeFilter !== 'all' && (d.file_type || '').toLowerCase() !== typeFilter) return false;
    if (docSearch.trim()) {
      const q = docSearch.trim().toLowerCase();
      return (d.document_name || d.filename || '').toLowerCase().includes(q);
    }
    return true;
  });

  const handleDrop = (e) => {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file) onUploadFile?.(file);
  };

  const toggleExpandDoc = async (doc) => {
    if (expandedDocId === doc.id) {
      setExpandedDocId(null);
      return;
    }
    setExpandedDocId(doc.id);
    setLoadingVersions(doc.id);
    try {
      const vers = await api.listVersions(doc.id);
      setVersionsByDoc((prev) => ({ ...prev, [doc.id]: vers || [] }));
    } catch {
      setVersionsByDoc((prev) => ({ ...prev, [doc.id]: [] }));
    } finally {
      setLoadingVersions(null);
    }
  };

  const handleCompare = async (docId, vA, vB) => {
    try {
      const diff = await api.compareVersions(docId, vA, vB);
      setCompareState({ docId, diff });
    } catch (err) {
      setBanner({ type: 'error', text: err.message || 'Could not compare those versions.' });
    }
  };

  const handleRetryOcr = async (docId, versionId) => {
    try {
      const res = await api.retryVersionOcr(docId, versionId);
      if (res?.job) {
        onStartOcrRetryJob?.(res.job);
      }
      setBanner({ type: 'success', text: 'Started scan reader (OCR) reprocessing in the background.' });
    } catch (err) {
      setBanner({ type: 'error', text: err.message || 'Could not start OCR retry.' });
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    try {
      await api.deleteDocument(deleteTarget.id);
      setBanner({ type: 'success', text: `Removed '${deleteTarget.document_name || deleteTarget.filename}'.` });
      onDocumentsChanged?.();
    } catch {
      setBanner({ type: 'error', text: "Sorry, I couldn't remove that document right now." });
    } finally {
      setDeleteTarget(null);
    }
  };

  return (
    <div className="mx-auto max-w-4xl p-4 sm:p-6 space-y-6 animate-fade-in">
      <div>
        <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">Documents</h2>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Upload PDF, Word, or text files. Uploading an updated file creates a new version while preserving every previous version.
        </p>
      </div>

      {/* Upload Dropzone */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        onClick={() => fileInputRef.current?.click()}
        className={`cursor-pointer rounded-2xl border-2 border-dashed p-8 text-center transition ${
          dragging
            ? 'border-indigo-500 bg-indigo-50/70 dark:bg-indigo-950/30'
            : 'border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-indigo-400'
        }`}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf,.docx,.txt"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) onUploadFile?.(file);
            if (fileInputRef.current) fileInputRef.current.value = '';
          }}
        />
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-50 dark:bg-indigo-950/60 text-indigo-600 dark:text-indigo-400">
          <UploadCloud className="h-6 w-6" />
        </div>
        <p className="mt-3 text-sm font-semibold text-slate-800 dark:text-slate-100">
          Drop a document here or click to upload
        </p>
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
          Supports PDF (including scanned pages), Word (.docx), and text (.txt) · Duplicates are automatically checked
        </p>
      </div>

      {/* Live Processing Jobs */}
      {jobs.length > 0 && (
        <div className="space-y-2.5">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Recent Upload Activity
          </h3>
          {jobs.map((job) => (
            <UploadProgressCard
              key={job.id}
              job={job}
              onRetry={onRetryJob}
              onRetryOcr={onRetryJob}
              onCancel={onCancelJob}
              onDismiss={onDismissJob}
              onReviewDecision={onReviewDecision}
            />
          ))}
        </div>
      )}

      {banner && (
        <div
          className={`rounded-xl border px-4 py-3 text-xs ${
            banner.type === 'success'
              ? 'border-emerald-200 dark:border-emerald-900 bg-emerald-50 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-200'
              : 'border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/30 text-rose-700 dark:text-rose-300'
          }`}
        >
          {banner.text}
        </div>
      )}

      {/* Version Diff Preview Modal/Card */}
      {compareState?.diff && (
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Version Comparison
            </h3>
            <button
              onClick={() => setCompareState(null)}
              className="text-xs text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
            >
              Close
            </button>
          </div>
          <VersionDiffView diff={compareState.diff} />
        </div>
      )}

      {/* Documents Library with Search, Filter & Expandable Version History */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 dark:border-slate-800 px-5 py-3.5">
          <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
            Saved Documents ({filteredDocs.length})
          </h3>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400" />
              <input
                type="text"
                value={docSearch}
                onChange={(e) => setDocSearch(e.target.value)}
                placeholder="Search documents..."
                className="rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 py-1.5 pl-8 pr-2.5 text-xs outline-none focus:border-indigo-500"
              />
            </div>
            <select
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
              className="rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2.5 py-1.5 text-xs outline-none"
            >
              <option value="all">All types</option>
              <option value="pdf">PDF</option>
              <option value="docx">Word (.docx)</option>
              <option value="txt">Text (.txt)</option>
            </select>
          </div>
        </div>
        {filteredDocs.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500 dark:text-slate-400">
            {documents.length === 0
              ? 'No documents uploaded yet. Upload a file above to get started.'
              : 'No documents match your search or filter.'}
          </div>
        ) : (
          <div className="divide-y divide-slate-200 dark:divide-slate-800">
            {filteredDocs.map((doc) => {
              const isExpanded = expandedDocId === doc.id;
              const vers = versionsByDoc[doc.id] || [];
              const st = doc.status || 'completed';
              const displayName = doc.document_name || doc.filename;

              return (
                <div key={doc.id}>
                  <div className="flex items-center justify-between gap-4 px-5 py-3.5 hover:bg-slate-50 dark:hover:bg-slate-800/40 transition">
                    <button
                      onClick={() => toggleExpandDoc(doc)}
                      className="flex min-w-0 flex-1 items-center gap-3 text-left"
                    >
                      <div className="rounded-xl bg-slate-100 dark:bg-slate-800 p-2 text-indigo-600 dark:text-indigo-400 shrink-0">
                        <FileText className="h-4 w-4" />
                      </div>
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">
                            {displayName}
                          </span>
                          <span className="rounded-full bg-indigo-50 border border-indigo-200 dark:border-indigo-800 dark:bg-indigo-950/60 px-2 py-0.5 text-[10px] font-semibold text-indigo-700 dark:text-indigo-300">
                            V{doc.latest_version_number || 1}
                          </span>
                          <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${STATUS_BADGE[st] || STATUS_BADGE.completed}`}>
                            {FRIENDLY_STATUS[st] || st}
                          </span>
                        </div>
                        <div className="text-xs text-slate-500 dark:text-slate-400">
                          {doc.file_type.toUpperCase()} · {doc.total_pages || 1} page(s) · {formatBytes(doc.file_size_bytes)} · Updated {formatRelativeTime(doc.updated_at)}
                        </div>
                      </div>
                      {isExpanded ? (
                        <ChevronUp className="h-4 w-4 text-slate-400 shrink-0" />
                      ) : (
                        <ChevronDown className="h-4 w-4 text-slate-400 shrink-0" />
                      )}
                    </button>

                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        onClick={() => onAskDocumentInChat?.(doc, 'latest')}
                        className="rounded-lg p-2 text-slate-400 hover:bg-indigo-100 hover:text-indigo-600 dark:hover:bg-indigo-950/60 dark:hover:text-indigo-400 transition"
                        title="Ask about this document in Chat"
                      >
                        <MessageSquare className="h-4 w-4" />
                      </button>
                      <button
                        onClick={() => setDeleteTarget(doc)}
                        className="rounded-lg p-2 text-slate-400 hover:bg-rose-100 hover:text-rose-600 dark:hover:bg-rose-950/60 dark:hover:text-rose-400 transition"
                        title="Delete document"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>

                  {/* Version History Panel */}
                  {isExpanded && (
                    <div className="border-t border-slate-100 dark:border-slate-800/70 bg-slate-50/70 dark:bg-slate-950/50 px-5 py-3.5 space-y-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                          Version History
                        </span>
                        {vers.length >= 2 && (
                          <button
                            onClick={() => handleCompare(doc.id, vers[1].id, vers[0].id)}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-indigo-700 transition"
                          >
                            <GitCompare className="h-3.5 w-3.5" />
                            Compare V{vers[1].version_number} & V{vers[0].version_number}
                          </button>
                        )}
                      </div>

                      {loadingVersions === doc.id ? (
                        <p className="text-xs text-slate-400">Loading versions...</p>
                      ) : vers.length === 0 ? (
                        <p className="text-xs text-slate-400">No version records found.</p>
                      ) : (
                        <div className="space-y-2">
                          {vers.map((v) => {
                            const isLatest = v.id === doc.latest_version_id;
                            const lowQ = v.extraction_quality_label === 'low';
                            return (
                              <div
                                key={v.id}
                                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-3.5 py-2.5 text-xs"
                              >
                                <div className="space-y-0.5 min-w-0">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <span className="font-semibold text-slate-900 dark:text-white">
                                      Version {v.version_number}
                                    </span>
                                    <span
                                      className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                        isLatest
                                          ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                                          : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400'
                                      }`}
                                    >
                                      {isLatest ? 'Latest Version' : 'Previous Version'}
                                    </span>
                                    {lowQ && (
                                      <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-medium text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
                                        <AlertTriangle className="h-3 w-3" /> Low readability
                                      </span>
                                    )}
                                  </div>
                                  <div className="text-[11px] text-slate-500 dark:text-slate-400">
                                    {v.original_filename} · {v.page_count || 1} page(s) · {formatRelativeTime(v.created_at)}
                                    {v.diff_summary_json?.summary ? ` · ${v.diff_summary_json.summary}` : ''}
                                  </div>
                                </div>

                                <div className="flex flex-wrap items-center gap-1.5">
                                  <button
                                    onClick={() =>
                                      onOpenReference?.({
                                        documentId: doc.id,
                                        versionId: v.id,
                                        versionNumber: v.version_number,
                                        filename: v.original_filename,
                                        pageNumber: null,
                                      })
                                    }
                                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1 text-[11px] font-medium hover:bg-slate-100 dark:hover:bg-slate-800 transition"
                                  >
                                    <Eye className="h-3 w-3" /> View V{v.version_number}
                                  </button>
                                  <button
                                    onClick={() => onAskDocumentInChat?.(doc, v.id)}
                                    className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 dark:border-indigo-800 bg-indigo-50 dark:bg-indigo-950/40 px-2.5 py-1 text-[11px] font-medium text-indigo-700 dark:text-indigo-300 hover:bg-indigo-100 transition"
                                  >
                                    <MessageSquare className="h-3 w-3" /> Ask V{v.version_number}
                                  </button>
                                  {v.file_type === 'pdf' && lowQ && (
                                    <button
                                      onClick={() => handleRetryOcr(doc.id, v.id)}
                                      className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-amber-700 transition"
                                    >
                                      <ScanText className="h-3 w-3" /> Retry Scan Reader
                                    </button>
                                  )}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete document and all versions?"
        message={`This will permanently remove '${deleteTarget?.document_name || deleteTarget?.filename}' and all saved versions from your library.`}
        confirmLabel="Delete"
        onConfirm={handleConfirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
