import { useState } from 'react';
import { BookOpen, ChevronDown, ChevronUp, FileText } from 'lucide-react';

export function SourceReferences({ sources = [] }) {
  const [expanded, setExpanded] = useState(false);
  if (!sources.length) return null;

  return (
    <div className="mt-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-900/60">
      <button
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center justify-between px-3 py-2 text-xs font-medium text-slate-600 dark:text-slate-300 hover:text-indigo-600 dark:hover:text-indigo-400 transition"
      >
        <span className="inline-flex items-center gap-1.5">
          <BookOpen className="h-3.5 w-3.5" />
          From {sources.length} document reference{sources.length > 1 ? 's' : ''}
        </span>
        {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
      </button>

      {expanded && (
        <div className="divide-y divide-slate-200 dark:divide-slate-800 border-t border-slate-200 dark:border-slate-800">
          {sources.map((src, idx) => (
            <div key={src.chunk_id || idx} className="p-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 font-semibold text-slate-800 dark:text-slate-200">
                  <span className="rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-bold text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                    Reference {idx + 1}
                  </span>
                  <FileText className="h-3.5 w-3.5 text-slate-400" />
                  {src.filename}
                </span>
                {src.page_number && (
                  <span className="text-slate-500 dark:text-slate-400">Page {src.page_number}</span>
                )}
              </div>
              <p className="mt-1.5 text-slate-600 dark:text-slate-400 leading-relaxed whitespace-pre-wrap">
                {src.excerpt}
              </p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
