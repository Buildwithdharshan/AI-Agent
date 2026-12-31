import { ArrowRight, GitCompare, Minus, Plus } from 'lucide-react';

export function VersionDiffView({ diff }) {
  if (!diff) return null;
  const changes = diff.changes || [];
  const oldLabel = diff.old_label || `V${diff.version_a?.version_number || 1}`;
  const newLabel = diff.new_label || `V${diff.version_b?.version_number || 2}`;

  return (
    <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-950/60 px-4 py-3">
        <div className="flex items-center gap-2 text-xs font-semibold text-slate-900 dark:text-white">
          <GitCompare className="h-4 w-4 text-indigo-500" />
          <span>{diff.document_name ? `${diff.document_name} · ` : ''}{oldLabel} → {newLabel}</span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-medium">
          {diff.modified_count > 0 && (
            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
              {diff.modified_count} modified
            </span>
          )}
          {diff.added_count > 0 && (
            <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
              +{diff.added_count} added
            </span>
          )}
          {diff.deleted_count > 0 && (
            <span className="rounded-full bg-rose-100 px-2 py-0.5 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300">
              -{diff.deleted_count} removed
            </span>
          )}
        </div>
      </div>

      {changes.length === 0 ? (
        <div className="p-4 text-xs text-slate-500 dark:text-slate-400">
          No content differences were found between {oldLabel} and {newLabel}.
        </div>
      ) : (
        <div className="divide-y divide-slate-200 dark:divide-slate-800 max-h-96 overflow-y-auto">
          {changes.map((ch, idx) => (
            <div key={idx} className="p-3.5 text-xs space-y-2">
              {ch.change_type === 'modified' && (
                <>
                  <div className="inline-flex items-center gap-1 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
                    Changed
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                    <div className="rounded-xl border border-rose-200/80 dark:border-rose-900/60 bg-rose-50/70 dark:bg-rose-950/30 p-2.5">
                      <div className="text-[10px] font-semibold text-rose-700 dark:text-rose-400 mb-1">Old ({oldLabel})</div>
                      <p className="text-slate-800 dark:text-slate-200 whitespace-pre-wrap leading-relaxed">{ch.old_text}</p>
                    </div>
                    <div className="rounded-xl border border-emerald-200/80 dark:border-emerald-900/60 bg-emerald-50/70 dark:bg-emerald-950/30 p-2.5">
                      <div className="text-[10px] font-semibold text-emerald-700 dark:text-emerald-400 mb-1">New ({newLabel})</div>
                      <p className="text-slate-800 dark:text-slate-200 whitespace-pre-wrap leading-relaxed">{ch.new_text}</p>
                    </div>
                  </div>
                  {ch.inline_changes?.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-0.5">
                      {ch.inline_changes.map((ic, i) => (
                        <span
                          key={i}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2 py-0.5 text-[11px]"
                        >
                          {ic.old && <span className="line-through text-rose-600 dark:text-rose-400">{ic.old}</span>}
                          <ArrowRight className="h-3 w-3 text-slate-400" />
                          {ic.new && <span className="font-semibold text-emerald-600 dark:text-emerald-400">{ic.new}</span>}
                        </span>
                      ))}
                    </div>
                  )}
                </>
              )}

              {ch.change_type === 'added' && (
                <div className="rounded-xl border border-emerald-200/80 dark:border-emerald-900/60 bg-emerald-50/70 dark:bg-emerald-950/30 p-2.5">
                  <div className="inline-flex items-center gap-1 text-[10px] font-semibold text-emerald-700 dark:text-emerald-400 mb-1">
                    <Plus className="h-3 w-3" /> Added in {newLabel}
                  </div>
                  <p className="text-slate-800 dark:text-slate-200 whitespace-pre-wrap leading-relaxed">{ch.new_text}</p>
                </div>
              )}

              {ch.change_type === 'deleted' && (
                <div className="rounded-xl border border-rose-200/80 dark:border-rose-900/60 bg-rose-50/70 dark:bg-rose-950/30 p-2.5">
                  <div className="inline-flex items-center gap-1 text-[10px] font-semibold text-rose-700 dark:text-rose-400 mb-1">
                    <Minus className="h-3 w-3" /> Removed from {oldLabel}
                  </div>
                  <p className="text-slate-800 dark:text-slate-200 whitespace-pre-wrap leading-relaxed line-through">{ch.old_text}</p>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
