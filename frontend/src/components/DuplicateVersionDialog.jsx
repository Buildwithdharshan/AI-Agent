import { AlertTriangle, FilePlus2, GitBranchPlus, X } from 'lucide-react';
import { VersionDiffView } from './VersionDiffView';

export function DuplicateVersionDialog({ job, onDecide, onClose }) {
  if (!job || !job.result) return null;
  const info = job.result;
  const isModified = info.outcome === 'modified_existing' || info.status === 'modified_existing';
  const matchedName = info.matched_document_name || 'existing document';
  const matchedVer = info.matched_version_number || 1;
  const nextVer = matchedVer + 1;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-sm p-4 animate-fade-in">
      <div className="w-full max-w-2xl rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl overflow-hidden max-h-[90vh] flex flex-col">
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 dark:border-slate-800 px-5 py-4">
          <div className="flex items-start gap-3">
            <div className="rounded-xl bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300 p-2">
              <AlertTriangle className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-base font-semibold text-slate-900 dark:text-white">
                {isModified
                  ? `Changes detected in "${matchedName}"`
                  : `Similar document found: "${matchedName}"`}
              </h3>
              <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
                {isModified
                  ? `We compared "${job.filename}" against Version ${matchedVer} of "${matchedName}". Would you like to save it as Version ${nextVer} while keeping Version ${matchedVer} permanently?`
                  : `"${job.filename}" looks very similar to "${matchedName}" (Version ${matchedVer}). Choose whether to save it as a new version or as a separate document.`}
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-5 overflow-y-auto flex-1 space-y-4">
          {info.diff_preview ? (
            <VersionDiffView diff={{ ...info.diff_preview, document_name: matchedName }} />
          ) : (
            <p className="text-xs text-slate-500">Content comparison preview is not available.</p>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-200 dark:border-slate-800 px-5 py-3.5 bg-slate-50/70 dark:bg-slate-950/50">
          <button
            onClick={() => onDecide(job.id, 'cancel')}
            className="rounded-xl border border-slate-200 dark:border-slate-700 px-3.5 py-2 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition"
          >
            Cancel
          </button>
          <button
            onClick={() => onDecide(job.id, 'new_document')}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3.5 py-2 text-xs font-medium text-slate-800 dark:text-slate-100 hover:bg-slate-100 dark:hover:bg-slate-800 transition"
          >
            <FilePlus2 className="h-3.5 w-3.5" /> Save as Separate Document
          </button>
          <button
            onClick={() => onDecide(job.id, 'new_version', info.matched_document_id)}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-700 transition shadow-sm"
          >
            <GitBranchPlus className="h-3.5 w-3.5" /> Create Version {nextVer}
          </button>
        </div>
      </div>
    </div>
  );
}
