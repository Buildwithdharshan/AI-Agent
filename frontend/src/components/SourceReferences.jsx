import { useState } from 'react';
import { BookOpen, ChevronDown, ChevronUp, ExternalLink, FileText } from 'lucide-react';

const MATCH_BADGE = {
  'Strong source match': 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300',
  'Moderate source match': 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  'Weak source match': 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
};

export function SourceReferences({ sources = [], onOpenReference }) {
  const [expanded, setExpanded] = useState(true);
  if (!sources.length) return null;

  return (
    <div className="mt-2 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-900/60 overflow-hidden">
      <button
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center justify-between px-3.5 py-2 text-xs font-medium text-slate-600 dark:text-slate-300 hover:text-indigo-600 dark:hover:text-indigo-400 transition"
      >
        <span className="inline-flex items-center gap-1.5">
          <BookOpen className="h-3.5 w-3.5 text-indigo-500" />
          Sources ({sources.length})
        </span>
        {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
      </button>

      {expanded && (
        <div className="divide-y divide-slate-200 dark:divide-slate-800 border-t border-slate-200 dark:border-slate-800">
          {sources.map((src, idx) => {
            const label = src.match_label || 'Moderate source match';
            const verLabel = src.version_label || `V${src.version_number || 1}`;
            const canPreview = Boolean(src.document_id && src.version_id && onOpenReference);

            return (
              <div
                key={src.chunk_id || idx}
                onClick={() =>
                  canPreview &&
                  onOpenReference({
                    documentId: src.document_id,
                    versionId: src.version_id,
                    versionNumber: src.version_number || 1,
                    filename: src.filename,
                    pageNumber: src.page_number,
                    snippet: src.snippet || src.excerpt,
                  })
                }
                className={`p-3 text-xs space-y-1.5 transition ${
                  canPreview ? 'cursor-pointer hover:bg-indigo-50/60 dark:hover:bg-indigo-950/30' : ''
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex flex-wrap items-center gap-1.5 font-semibold text-slate-800 dark:text-slate-200">
                    <span className="rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-bold text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                      Source {idx + 1}
                    </span>
                    <FileText className="h-3.5 w-3.5 text-slate-400" />
                    <span className="truncate max-w-[200px]">{src.filename}</span>
                    <span className="rounded-full border border-indigo-200 dark:border-indigo-800 bg-indigo-50 dark:bg-indigo-950/60 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700 dark:text-indigo-300">
                      {verLabel}
                    </span>
                    {src.page_number && (
                      <span className="text-[11px] font-normal text-slate-500 dark:text-slate-400">
                        Page {src.page_number}
                      </span>
                    )}
                  </span>

                  <div className="flex items-center gap-1.5">
                    <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${MATCH_BADGE[label] || MATCH_BADGE['Moderate source match']}`}>
                      {label}
                    </span>
                    {canPreview && <ExternalLink className="h-3 w-3 text-slate-400" />}
                  </div>
                </div>

                {src.section_title && (
                  <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                    Section: {src.section_title}
                  </div>
                )}

                <p className="text-slate-600 dark:text-slate-400 leading-relaxed whitespace-pre-wrap">
                  {src.snippet || src.excerpt}
                </p>

                {src.reliability_note && (
                  <p className="text-[10px] italic text-slate-400 dark:text-slate-500">
                    {src.reliability_note}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
