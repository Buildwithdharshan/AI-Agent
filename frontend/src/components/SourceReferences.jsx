import { useState } from 'react';
import { BookOpen, ChevronDown, ChevronUp, ExternalLink, FileText } from 'lucide-react';

const MATCH_BADGE = {
  'Strong source match': 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300',
  'Moderate source match': 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
  'Weak source match': 'bg-slate-500/15 text-slate-600 dark:text-slate-300',
};

export function SourceReferences({ sources = [], onOpenReference }) {
  const [expanded, setExpanded] = useState(true);
  if (!sources.length) return null;

  return (
    <div className="glass-card mt-2 rounded-2xl overflow-hidden">
      <button
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center justify-between px-4 py-2.5 text-xs font-medium text-slate-600 dark:text-[#b4c5e0] hover:text-teal-700 dark:hover:text-[#01e5d4] transition"
      >
        <span className="inline-flex items-center gap-2">
          <BookOpen className="h-3.5 w-3.5 text-teal-600 dark:text-[#01e5d4]" />
          Verified Sources ({sources.length})
        </span>
        {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
      </button>

      {expanded && (
        <div className="glass-separator-top glass-divide-y">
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
                className={`p-3.5 text-xs space-y-1.5 transition ${
                  canPreview ? 'cursor-pointer hover:bg-[var(--surface-glass-hover)]' : ''
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex flex-wrap items-center gap-1.5 font-semibold text-slate-800 dark:text-slate-100">
                    <span className="rounded-md bg-[#01e5d4]/15 px-1.5 py-0.5 text-[10px] font-bold text-teal-700 dark:text-[#01e5d4]">
                      Source {idx + 1}
                    </span>
                    <FileText className="h-3.5 w-3.5 text-slate-400" />
                    <span className="truncate max-w-[200px]">{src.filename}</span>
                    <span className="rounded-full bg-[#5886c1]/18 px-2 py-0.5 text-[10px] font-semibold text-blue-700 dark:text-[#93c5fd]">
                      {verLabel}
                    </span>
                    {src.page_number && (
                      <span className="text-[11px] font-normal text-slate-500 dark:text-[#7f98bc]">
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
                  <div className="text-[11px] font-medium text-slate-500 dark:text-[#8ea9d0]">
                    Section: {src.section_title}
                  </div>
                )}

                <p className="text-slate-600 dark:text-[#9cb2d3] leading-relaxed whitespace-pre-wrap">
                  {src.snippet || src.excerpt}
                </p>

                {src.reliability_note && (
                  <p className="text-[10px] italic text-slate-400 dark:text-[#6c83a6]">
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
