import { useEffect, useState } from 'react';
import { AlertTriangle, FileText, Loader2, ScanText, X } from 'lucide-react';
import { api } from '../lib/api';

function highlightExcerpt(text, snippet) {
  if (!text) return text;
  if (!snippet || snippet.trim().length < 8) return text;
  const cleanSnippet = snippet.replace(/\.\.\.$/, '').trim().slice(0, 80);
  const idx = text.toLowerCase().indexOf(cleanSnippet.toLowerCase());
  if (idx === -1) return text;
  const end = Math.min(text.length, idx + snippet.replace(/\.\.\.$/, '').trim().length);
  return (
    <>
      {text.slice(0, idx)}
      <mark className="rounded bg-[#01e5d4]/30 px-0.5 text-slate-900 dark:text-white">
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
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#02081a]/70 backdrop-blur-md p-4 animate-fade-in"
      onClick={onClose}
    >
      <div
        className="glass-modal w-full max-w-3xl max-h-[85vh] rounded-3xl flex flex-col overflow-hidden animate-scale-in"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="glass-separator-bottom flex items-center justify-between gap-3 px-6 py-4">
          <div className="flex items-center gap-3 min-w-0">
            <div className="rounded-xl bg-[#01e5d4]/14 p-2 text-teal-700 dark:text-[#01e5d4] shrink-0">
              <FileText className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <div className="truncate text-sm font-semibold text-slate-900 dark:text-white">
                {preview?.document_name || target.filename || 'Document Preview'}
              </div>
              <div className="text-[11px] text-slate-500 dark:text-[#8ea9d0]">
                Version {preview?.version_number || target.versionNumber || 1}
                {target.pageNumber ? ` · Page ${target.pageNumber}` : ''}
                {qualityLabel && (
                  <span
                    className={`ml-2 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                      qualityLabel === 'high'
                        ? 'bg-emerald-500/16 text-emerald-700 dark:text-emerald-300'
                        : qualityLabel === 'medium'
                          ? 'bg-amber-500/16 text-amber-700 dark:text-amber-300'
                          : 'bg-rose-500/16 text-rose-700 dark:text-rose-300'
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
                className="inline-flex items-center gap-1 rounded-xl bg-amber-500/90 px-3 py-1.5 text-[11px] font-semibold text-[#02081a] hover:bg-amber-400 transition"
              >
                <ScanText className="h-3.5 w-3.5" /> Retry Scan Reader
              </button>
            )}
            <button
              onClick={onClose}
              className="glass-icon-btn rounded-xl p-1.5"
              aria-label="Close preview"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {loading ? (
            <div className="flex items-center justify-center gap-2 py-12 text-sm text-slate-400 dark:text-[#8ea9d0]">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading page text...
            </div>
          ) : error ? (
            <div className="glass-alert-error rounded-2xl p-4 text-xs text-rose-700 dark:text-rose-200">
              {error}
            </div>
          ) : (
            <>
              {warnings.length > 0 && (
                <div className="glass-alert-warning flex items-start gap-2 rounded-2xl p-3.5 text-xs text-amber-800 dark:text-amber-200">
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
                  className="glass-card-subtle rounded-2xl p-5 space-y-2.5"
                >
                  <div className="text-[10px] font-semibold uppercase tracking-[0.09em] text-teal-700 dark:text-[#01e5d4]">
                    Page {pg.page_number}
                  </div>
                  <div className="text-sm text-slate-800 dark:text-[#e6edf7] whitespace-pre-wrap leading-relaxed">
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
