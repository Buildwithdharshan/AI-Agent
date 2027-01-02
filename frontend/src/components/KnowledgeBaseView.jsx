import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Eye,
  FileText,
  GitCompare,
  Lock,
  MessageSquare,
  ScanText,
  Search,
  Trash2,
  UploadCloud,
} from 'lucide-react';
import { api } from '../lib/api';
import { saasApi } from '../lib/saasApi';
import { formatBytes, formatRelativeTime } from '../lib/format';
import { ConfirmDialog } from './ConfirmDialog';
import { UploadProgressCard } from './UploadProgressCard';
import { VersionDiffView } from './VersionDiffView';

const STATUS_BADGE = {
  completed: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300',
  indexed: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300',
  uploading: 'bg-[#01e5d4]/16 text-teal-800 dark:text-[#5eead4]',
  processing: 'bg-[#01e5d4]/16 text-teal-800 dark:text-[#5eead4]',
  extracting: 'bg-cyan-500/16 text-cyan-800 dark:text-cyan-300',
  chunking: 'bg-cyan-500/16 text-cyan-800 dark:text-cyan-300',
  embedding: 'bg-[#8b5cf6]/18 text-violet-800 dark:text-[#d8b4fe]',
  indexing: 'bg-[#8b5cf6]/18 text-violet-800 dark:text-[#d8b4fe]',
  failed: 'bg-rose-500/16 text-rose-700 dark:text-rose-300',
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
  maxFileSizeMb = 500,
  chunkSizeMb = 5,
  jobs = [],
  onRetryJob,
  onCancelJob,
  onDismissJob,
  onReviewDecision,
  onOpenReference,
  onAskDocumentInChat,
  onStartOcrRetryJob,
  isAdmin = true,
  user = null,
  activeOrgId = null,
}) {
  const fileInputRef = useRef(null);
  const [dragging, setDragging] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [expandedDocId, setExpandedDocId] = useState(null);
  const [versionsByDoc, setVersionsByDoc] = useState({});
  const [loadingVersions, setLoadingVersions] = useState(null);
  const [compareState, setCompareState] = useState(null);
  const [banner, setBanner] = useState(null);
  const [docSearch, setDocSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState('all');

  // Member assigned documents state (supports multiple assigned documents!)
  const [memberLoading, setMemberLoading] = useState(!isAdmin);
  const [memberError, setMemberError] = useState('');
  const [assignedDocs, setAssignedDocs] = useState([]);

  useEffect(() => {
    if (isAdmin || !activeOrgId) return;
    let active = true;
    setMemberLoading(true);
    setMemberError('');
    saasApi
      .getMyAssignment(activeOrgId)
      .then((res) => {
        if (!active) return;
        const list = Array.isArray(res?.documents)
          ? res.documents
          : res?.document
            ? [res.document]
            : [];
        setAssignedDocs(list);
      })
      .catch((err) => {
        if (active) setMemberError(err.message || 'Could not load your assigned documents.');
      })
      .finally(() => {
        if (active) setMemberLoading(false);
      });
    return () => {
      active = false;
    };
  }, [isAdmin, activeOrgId, user?.id]);

  // Dedicated Member View — displays ONLY explicitly assigned documents (zero inaccessible items shown!)
  if (!isAdmin) {
    return (
      <div className="mx-auto max-w-3xl p-6 sm:p-10 space-y-6 animate-fade-in">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Your Assigned Documents ({assignedDocs.length})
          </h2>
          <p className="mt-1.5 text-sm text-slate-500 dark:text-[#9cb2d3]">
            Your organization administrator controls document access. You can view and ask questions only about documents assigned to you.
          </p>
        </div>

        {memberLoading ? (
          <div className="glass-card rounded-3xl p-8 text-center text-sm text-slate-500 dark:text-[#8ea9d0]">
            Loading your assigned documents...
          </div>
        ) : memberError ? (
          <div className="glass-alert-error rounded-3xl p-6 text-sm text-rose-700 dark:text-rose-200">
            {memberError}
          </div>
        ) : assignedDocs.length === 0 ? (
          <div className="glass-card rounded-3xl p-10 text-center space-y-3">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-500/16 text-amber-600 dark:text-amber-300">
              <Lock className="h-6 w-6" />
            </div>
            <h3 className="text-base font-semibold text-slate-900 dark:text-white">
              No Documents Assigned
            </h3>
            <p className="text-sm text-slate-600 dark:text-[#9cb2d3]">
              No documents have been assigned to your account. Please contact your organization administrator.
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {assignedDocs.map((doc) => (
              <div key={doc.id} className="glass-card rounded-3xl p-5 space-y-3">
                <div className="flex items-start justify-between gap-4">
                  <div className="flex items-start gap-3.5 min-w-0">
                    <div className="rounded-2xl bg-[#01e5d4]/16 p-3 text-teal-700 dark:text-[#01e5d4] shrink-0">
                      <FileText className="h-5 w-5" />
                    </div>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-base font-bold text-slate-900 dark:text-white break-words">
                          {doc.filename}
                        </span>
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/16 text-emerald-700 dark:text-emerald-300 px-2.5 py-0.5 text-[10px] font-semibold">
                          <CheckCircle2 className="h-3 w-3" /> Assigned
                        </span>
                      </div>
                      <div className="mt-1 text-xs text-slate-500 dark:text-[#8ea9d0]">
                        {(doc.file_type || 'DOC').toUpperCase()} · Version {doc.latest_version_number || 1} · {doc.total_pages || 1} page(s)
                      </div>
                    </div>
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2.5 pt-1">
                  <button
                    type="button"
                    onClick={() => onAskDocumentInChat?.(doc, 'latest')}
                    className="nexora-btn-primary inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold"
                  >
                    <MessageSquare className="h-3.5 w-3.5" />
                    Ask About This Document
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      onOpenReference?.({
                        documentId: doc.id,
                        versionId: doc.latest_version_id,
                        versionNumber: doc.latest_version_number || 1,
                        filename: doc.filename,
                        pageNumber: null,
                      })
                    }
                    className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-medium"
                  >
                    <Eye className="h-3.5 w-3.5" />
                    Preview Document
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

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
    <div className="mx-auto max-w-4xl p-4 sm:p-6 lg:p-8 space-y-6 animate-fade-in">
      <div>
        <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">Documents</h2>
        <p className="mt-1 text-sm text-slate-500 dark:text-[#9cb2d3]">
          Upload PDF, Word, or text files. Uploading an updated file creates a new version while preserving every previous version.
        </p>
      </div>

      {/* Glass Upload Dropzone */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        onClick={() => fileInputRef.current?.click()}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            fileInputRef.current?.click();
          }
        }}
        className={`group cursor-pointer rounded-3xl p-8 sm:p-10 text-center transition-all duration-200 ${
          dragging ? 'glass-card-accent scale-[1.01]' : 'glass-card-interactive'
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
        <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-[#01e5d4]/22 via-[#5886c1]/18 to-[#8b5cf6]/22 text-teal-700 dark:text-[#01e5d4] shadow-[0_10px_28px_-10px_rgba(1,229,212,0.45)] transition-transform duration-200 group-hover:scale-105">
          <UploadCloud className="h-7 w-7" />
        </div>
        <p className="mt-4 text-sm font-semibold text-slate-900 dark:text-white">
          Drop a document here or click to upload
        </p>
        <p className="mt-1.5 text-xs text-slate-500 dark:text-[#8ea9d0]">
          Supports PDF (including scanned pages), Word (.docx), and text (.txt) · Up to {maxFileSizeMb} MB with resumable {chunkSizeMb} MB chunked transfer · Duplicates are automatically checked
        </p>
      </div>

      {/* Live Processing Jobs */}
      {jobs.length > 0 && (
        <div className="space-y-2.5">
          <h3 className="px-1 text-[11px] font-semibold uppercase tracking-[0.09em] text-slate-400 dark:text-[#6c83a6]">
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
          className={`rounded-2xl px-4 py-3 text-xs ${
            banner.type === 'success'
              ? 'glass-alert-success text-emerald-800 dark:text-emerald-200'
              : 'glass-alert-error text-rose-700 dark:text-rose-200'
          }`}
        >
          {banner.text}
        </div>
      )}

      {/* Version Diff Preview */}
      {compareState?.diff && (
        <div className="space-y-2.5">
          <div className="flex items-center justify-between px-1">
            <h3 className="text-[11px] font-semibold uppercase tracking-[0.09em] text-slate-400 dark:text-[#6c83a6]">
              Version Comparison
            </h3>
            <button
              onClick={() => setCompareState(null)}
              className="glass-btn-secondary rounded-lg px-2.5 py-1 text-xs"
            >
              Close
            </button>
          </div>
          <VersionDiffView diff={compareState.diff} />
        </div>
      )}

      {/* Documents Library with Search, Filter & Expandable Version History */}
      <div className="glass-card rounded-3xl overflow-hidden">
        <div className="glass-separator-bottom flex flex-wrap items-center justify-between gap-3 px-5 py-4">
          <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
            Saved Documents ({filteredDocs.length})
          </h3>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400 dark:text-[#6c83a6]" />
              <input
                type="text"
                value={docSearch}
                onChange={(e) => setDocSearch(e.target.value)}
                placeholder="Search documents..."
                aria-label="Search documents"
                className="glass-input rounded-xl py-1.5 pl-9 pr-3 text-xs"
              />
            </div>
            <select
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
              aria-label="Filter by file type"
              className="glass-input rounded-xl px-3 py-1.5 text-xs cursor-pointer"
            >
              <option value="all">All types</option>
              <option value="pdf">PDF</option>
              <option value="docx">Word (.docx)</option>
              <option value="txt">Text (.txt)</option>
            </select>
          </div>
        </div>
        {filteredDocs.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500 dark:text-[#8ea9d0]">
            {documents.length === 0
              ? 'No documents uploaded yet. Upload a file above to get started.'
              : 'No documents match your search or filter.'}
          </div>
        ) : (
          <div className="glass-divide-y">
            {filteredDocs.map((doc) => {
              const isExpanded = expandedDocId === doc.id;
              const vers = versionsByDoc[doc.id] || [];
              const st = doc.status || 'completed';
              const displayName = doc.document_name || doc.filename;

              return (
                <div key={doc.id}>
                  <div className="flex items-center justify-between gap-4 px-5 py-4 hover:bg-[var(--surface-glass-hover)] transition">
                    <button
                      onClick={() => toggleExpandDoc(doc)}
                      className="flex min-w-0 flex-1 items-center gap-3.5 text-left"
                    >
                      <div className="rounded-2xl bg-[#01e5d4]/14 p-2.5 text-teal-700 dark:text-[#01e5d4] shrink-0">
                        <FileText className="h-4 w-4" />
                      </div>
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="truncate text-sm font-semibold text-slate-900 dark:text-slate-100">
                            {displayName}
                          </span>
                          <span className="rounded-full bg-[#5886c1]/18 px-2 py-0.5 text-[10px] font-semibold text-blue-700 dark:text-[#93c5fd]">
                            V{doc.latest_version_number || 1}
                          </span>
                          <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-medium ${STATUS_BADGE[st] || STATUS_BADGE.completed}`}>
                            <span className="h-1.5 w-1.5 rounded-full bg-current" />
                            {FRIENDLY_STATUS[st] || st}
                          </span>
                        </div>
                        <div className="mt-0.5 text-xs text-slate-500 dark:text-[#8ea9d0]">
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
                        className="glass-icon-btn rounded-xl p-2 hover:text-teal-700 dark:hover:text-[#01e5d4]"
                        title="Ask about this document in Chat"
                        aria-label="Ask about this document in Chat"
                      >
                        <MessageSquare className="h-4 w-4" />
                      </button>
                      <button
                        onClick={() => setDeleteTarget(doc)}
                        className="glass-icon-btn rounded-xl p-2 hover:text-rose-600 dark:hover:text-rose-400"
                        title="Delete document"
                        aria-label="Delete document"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>

                  {/* Version History Panel */}
                  {isExpanded && (
                    <div className="glass-card-subtle glass-separator-top px-5 py-4 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[10px] font-semibold uppercase tracking-[0.09em] text-slate-500 dark:text-[#7f98bc]">
                          Version History
                        </span>
                        {vers.length >= 2 && (
                          <button
                            onClick={() => handleCompare(doc.id, vers[1].id, vers[0].id)}
                            className="nexora-btn-primary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-[11px]"
                          >
                            <GitCompare className="h-3.5 w-3.5" />
                            Compare V{vers[1].version_number} & V{vers[0].version_number}
                          </button>
                        )}
                      </div>

                      {loadingVersions === doc.id ? (
                        <p className="text-xs text-slate-400 dark:text-[#7f98bc]">Loading versions...</p>
                      ) : vers.length === 0 ? (
                        <p className="text-xs text-slate-400 dark:text-[#7f98bc]">No version records found.</p>
                      ) : (
                        <div className="space-y-2">
                          {vers.map((v) => {
                            const isLatest = v.id === doc.latest_version_id;
                            const lowQ = v.extraction_quality_label === 'low';
                            return (
                              <div
                                key={v.id}
                                className="glass-card flex flex-wrap items-center justify-between gap-3 rounded-2xl px-4 py-3 text-xs"
                              >
                                <div className="space-y-0.5 min-w-0">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <span className="font-semibold text-slate-900 dark:text-white">
                                      Version {v.version_number}
                                    </span>
                                    <span
                                      className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                        isLatest
                                          ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                                          : 'bg-slate-500/15 text-slate-600 dark:text-[#9cb2d3]'
                                      }`}
                                    >
                                      {isLatest ? 'Latest Version' : 'Previous Version'}
                                    </span>
                                    {lowQ && (
                                      <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/16 px-2 py-0.5 text-[10px] font-medium text-amber-800 dark:text-amber-300">
                                        <AlertTriangle className="h-3 w-3" /> Low readability
                                      </span>
                                    )}
                                  </div>
                                  <div className="text-[11px] text-slate-500 dark:text-[#8ea9d0]">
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
                                    className="glass-btn-secondary inline-flex items-center gap-1 rounded-xl px-3 py-1.5 text-[11px] font-medium"
                                  >
                                    <Eye className="h-3 w-3" /> View V{v.version_number}
                                  </button>
                                  <button
                                    onClick={() => onAskDocumentInChat?.(doc, v.id)}
                                    className="inline-flex items-center gap-1 rounded-xl bg-[#01e5d4]/16 px-3 py-1.5 text-[11px] font-semibold text-teal-800 dark:text-[#5eead4] hover:bg-[#01e5d4]/24 transition"
                                  >
                                    <MessageSquare className="h-3 w-3" /> Ask V{v.version_number}
                                  </button>
                                  {v.file_type === 'pdf' && lowQ && (
                                    <button
                                      onClick={() => handleRetryOcr(doc.id, v.id)}
                                      className="inline-flex items-center gap-1 rounded-xl bg-amber-500/90 px-3 py-1.5 text-[11px] font-semibold text-[#02081a] hover:bg-amber-400 transition"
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
