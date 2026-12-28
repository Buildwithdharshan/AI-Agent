import { useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  FileText,
  Loader2,
  Search,
  Trash2,
  UploadCloud,
} from 'lucide-react';
import { api } from '../lib/api';
import { formatBytes, formatRelativeTime } from '../lib/format';
import { ConfirmDialog } from './ConfirmDialog';
import { SourceReferences } from './SourceReferences';

const UPLOAD_STAGES = [
  'Uploading document...',
  'Reading document...',
  'Processing information...',
  'Getting document ready...',
];

export function KnowledgeBaseView({ documents, onDocumentsChanged }) {
  const fileInputRef = useRef(null);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadStage, setUploadStage] = useState('');
  const [statusBanner, setStatusBanner] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);

  const [question, setQuestion] = useState('');
  const [querying, setQuerying] = useState(false);
  const [ragResult, setRagResult] = useState(null);
  const [ragError, setRagError] = useState(null);

  const handleUploadFile = async (file) => {
    if (!file) return;
    setUploading(true);
    setStatusBanner(null);
    let idx = 0;
    setUploadStage(UPLOAD_STAGES[0]);
    const timer = setInterval(() => {
      idx = Math.min(idx + 1, UPLOAD_STAGES.length - 1);
      setUploadStage(UPLOAD_STAGES[idx]);
    }, 900);

    try {
      const res = await api.uploadDocument(file);
      setUploadStage('Document ready!');
      setStatusBanner({
        type: 'success',
        text: res.duplicate
          ? 'This document is already in your library. You can ask questions about it anytime.'
          : 'Your document is ready! You can now ask questions about it.',
      });
      onDocumentsChanged?.();
    } catch {
      setStatusBanner({
        type: 'error',
        text: "Sorry, I couldn't read that document right now. Please make sure it's a PDF, Word, or text file and try again.",
      });
    } finally {
      clearInterval(timer);
      setUploading(false);
      setUploadStage('');
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleDrop = (e) => {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file) handleUploadFile(file);
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    try {
      await api.deleteDocument(deleteTarget.id);
      setStatusBanner({ type: 'success', text: `Removed '${deleteTarget.filename}'.` });
      onDocumentsChanged?.();
    } catch {
      setStatusBanner({ type: 'error', text: "Sorry, I couldn't remove that document right now. Please try again." });
    } finally {
      setDeleteTarget(null);
    }
  };

  const handleQuickQuestion = async (e) => {
    e.preventDefault();
    if (!question.trim()) return;
    setQuerying(true);
    setRagError(null);
    setRagResult(null);
    try {
      const res = await api.ragQuery({ question: question.trim() });
      setRagResult(res);
    } catch {
      setRagError("Sorry, I couldn't find an answer right now. Please try again.");
    } finally {
      setQuerying(false);
    }
  };

  return (
    <div className="mx-auto max-w-4xl p-4 sm:p-6 space-y-6 animate-fade-in">
      <div>
        <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">My Documents</h2>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Upload your PDF, Word, or text files and ask questions about them anytime.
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
        onClick={() => !uploading && fileInputRef.current?.click()}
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
          onChange={(e) => handleUploadFile(e.target.files?.[0])}
        />
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-50 dark:bg-indigo-950/60 text-indigo-600 dark:text-indigo-400">
          {uploading ? <Loader2 className="h-6 w-6 animate-spin" /> : <UploadCloud className="h-6 w-6" />}
        </div>
        <p className="mt-3 text-sm font-semibold text-slate-800 dark:text-slate-100">
          {uploading ? uploadStage : 'Drop a document here or click to upload'}
        </p>
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
          Supports PDF, Word (.docx), and text (.txt) files
        </p>
      </div>

      {statusBanner && (
        <div
          className={`flex items-start gap-2.5 rounded-xl border p-3.5 text-sm ${
            statusBanner.type === 'success'
              ? 'border-emerald-200 dark:border-emerald-900 bg-emerald-50 dark:bg-emerald-950/40 text-emerald-800 dark:text-emerald-200'
              : 'border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 text-rose-700 dark:text-rose-300'
          }`}
        >
          {statusBanner.type === 'success' ? (
            <CheckCircle2 className="h-5 w-5 shrink-0" />
          ) : (
            <AlertCircle className="h-5 w-5 shrink-0" />
          )}
          <span>{statusBanner.text}</span>
        </div>
      )}

      {/* Documents List */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-200 dark:border-slate-800 px-5 py-3.5">
          <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
            Saved Documents ({documents.length})
          </h3>
        </div>
        {documents.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500 dark:text-slate-400">
            No documents uploaded yet. Upload a file above to get started.
          </div>
        ) : (
          <div className="divide-y divide-slate-200 dark:divide-slate-800">
            {documents.map((doc) => (
              <div
                key={doc.id}
                className="flex items-center justify-between gap-4 px-5 py-3.5 hover:bg-slate-50 dark:hover:bg-slate-800/40 transition"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <div className="rounded-xl bg-slate-100 dark:bg-slate-800 p-2 text-indigo-600 dark:text-indigo-400">
                    <FileText className="h-4 w-4" />
                  </div>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">
                        {doc.filename}
                      </span>
                      <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-medium text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300">
                        Ready
                      </span>
                    </div>
                    <div className="text-xs text-slate-500 dark:text-slate-400">
                      {doc.file_type.toUpperCase()} · {formatBytes(doc.file_size_bytes)} · Added {formatRelativeTime(doc.created_at)}
                    </div>
                  </div>
                </div>
                <button
                  onClick={() => setDeleteTarget(doc)}
                  className="rounded-lg p-2 text-slate-400 hover:bg-rose-100 hover:text-rose-600 dark:hover:bg-rose-950/60 dark:hover:text-rose-400 transition"
                  title="Delete document"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Quick Question Box */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
        <div>
          <h3 className="text-sm font-semibold text-slate-900 dark:text-white">Ask a Quick Question</h3>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Find answers directly from your uploaded documents.
          </p>
        </div>
        <form onSubmit={handleQuickQuestion} className="flex flex-col sm:flex-row gap-2.5">
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask something from your documents..."
            className="flex-1 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-3.5 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
          />
          <button
            type="submit"
            disabled={querying || !question.trim()}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50 transition"
          >
            {querying ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
            Ask
          </button>
        </form>

        {ragError && (
          <div className="rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 p-3 text-xs text-rose-700 dark:text-rose-300">
            {ragError}
          </div>
        )}

        {ragResult && (
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-4 space-y-2">
            <p className="text-sm text-slate-800 dark:text-slate-100 whitespace-pre-wrap leading-relaxed">
              {ragResult.answer}
            </p>
            <SourceReferences sources={ragResult.sources} />
          </div>
        )}
      </div>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete document?"
        message={`This will permanently remove '${deleteTarget?.filename}' from your documents.`}
        confirmLabel="Delete"
        onConfirm={handleConfirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
