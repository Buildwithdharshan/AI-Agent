import { useEffect, useState } from 'react';
import { AlertTriangle, FileText, Loader2, ScanText, X } from 'lucide-react';
import { api } from '../lib/api';

function highlightExcerpt(text, snippet) {
  if (!text) return text;
  if (!snippet || snippet.trim().length < 8) return text;
  // Find a reliable prefix phrase from the snippet to highlight
  const cleanSnippet = snippet.replace(/\.\.\.$/, '').trim().slice(0, 80);
  const idx = text.toLowerCase().indexOf(cleanSnippet.toLowerCase());
  if (idx === -1) return text;
  const end = Math.min(text.length, idx + snippet.replace(/\.\.\.$/, '').trim().length);
  return (
    <>
      {text.slice(0, idx)}
      <mark className="rounded bg-amber-200/90 dark:bg-amber-500/40 px-0.5 text-slate-900 dark:text-white">
        {text.slice(idx, end)}
      </mark>
      {text.slice(end)}
    </>
  );
}

export function DocumentPreviewModal({ target, onClose, onRetryOcr }) {
  const [loading, setLoading] = useState(true);
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!target?.documentId || !target?.versionId) return;
    let active = true;
    setLoading(true);
    setError(null);
    api
      .previewDocumentPage(target.documentId, target.versionId, target.pageNumber || null)
      .then((data) => {
        if (active) setPreview(data);
      })
      .catch((err) => {
        if (active) setError(err.message || 'Could not load document preview.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [target]);

  if (!target) return null;

  const qualityLabel = preview?.extraction_quality_label;
  const warnings = preview?.quality_warnings || [];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-sm p-4 animate-fade-in"
      onClick={onClose}
    >
      <div
        className="w-full max-w-3xl max-h-[85vh] rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-3 border-b border-slate-200 dark:border-slate-800 px-5 py-3.5">
          <div className="flex items-center gap-2.5 min-w-0">
            <FileText className="h-4 w-4 text-indigo-500 shrink-0" />
            <div className="min-w-0">
              <div className="truncate text-sm font-semibold text-slate-900 dark:text-white">
                {preview?.document_name || target.filename || 'Document Preview'}
              </div>
              <div className="text-[11px] text-slate-500 dark:text-slate-400">
                Version {preview?.version_number || target.versionNumber || 1}
                {target.pageNumber ? ` · Page ${target.pageNumber}` : ''}
                {qualityLabel && (
                  <span
                    className={`ml-2 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                      qualityLabel === 'high'
                        ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                        : qualityLabel === 'medium'
                          ? 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300'
                          : 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300'
                    }`}
                  >
                    {qualityLabel === 'high' ? 'Clear text' : qualityLabel === 'medium' ? 'Fair readability' : 'Low readability'}
                  </span>
                )}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {onRetryOcr && qualityLabel === 'low' && (
              <button
                onClick={() => onRetryOcr(target.documentId, target.versionId)}
                className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-amber-700 transition"
              >
                <ScanText className="h-3.5 w-3.5" /> Retry Scan Reader
              </button>
            )}
            <button
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {loading ? (
            <div className="flex items-center justify-center gap-2 py-12 text-sm text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading page text...
            </div>
          ) : error ? (
            <div className="rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/30 p-4 text-xs text-rose-700 dark:text-rose-300">
              {error}
            </div>
          ) : (
            <>
              {warnings.length > 0 && (
                <div className="flex items-start gap-2 rounded-xl border border-amber-200 dark:border-amber-900 bg-amber-50/70 dark:bg-amber-950/30 p-3 text-xs text-amber-800 dark:text-amber-200">
                  <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
                  <div>
                    Some pages contain low-readability or scanned fragments. Affected page(s):{' '}
                    {warnings.map((w) => w.page_number).filter(Boolean).join(', ')}.
                  </div>
                </div>
              )}
              {(preview?.pages || []).map((pg) => (
                <div
                  key={pg.page_number}
                  className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/60 p-4 space-y-2"
                >
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                    Page {pg.page_number}
                  </div>
                  <div className="text-sm text-slate-800 dark:text-slate-200 whitespace-pre-wrap leading-relaxed">
                    {highlightExcerpt(pg.text, target.snippet)}
                  </div>
                </div>
              ))}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
