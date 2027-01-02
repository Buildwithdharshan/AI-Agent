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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#02081a]/70 backdrop-blur-md p-4 animate-fade-in">
      <div className="glass-modal w-full max-w-2xl rounded-3xl overflow-hidden max-h-[90vh] flex flex-col animate-scale-in">
        <div className="glass-separator-bottom flex items-start justify-between gap-3 px-6 py-5">
          <div className="flex items-start gap-3.5">
            <div className="rounded-2xl bg-amber-500/16 text-amber-600 dark:text-amber-300 p-2.5">
              <AlertTriangle className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-base font-semibold text-slate-900 dark:text-white">
                {isModified
                  ? `Changes detected in "${matchedName}"`
                  : `Similar document found: "${matchedName}"`}
              </h3>
              <p className="mt-1 text-xs text-slate-600 dark:text-[#9cb2d3] leading-relaxed">
                {isModified
                  ? `We compared "${job.filename}" against Version ${matchedVer} of "${matchedName}". Would you like to save it as Version ${nextVer} while keeping Version ${matchedVer} permanently?`
                  : `"${job.filename}" looks very similar to "${matchedName}" (Version ${matchedVer}). Choose whether to save it as a new version or as a separate document.`}
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="glass-icon-btn rounded-xl p-1.5"
            aria-label="Close modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-6 overflow-y-auto flex-1 space-y-4">
          {info.diff_preview ? (
            <VersionDiffView diff={{ ...info.diff_preview, document_name: matchedName }} />
          ) : (
            <p className="text-xs text-slate-500 dark:text-[#8ea9d0]">Content comparison preview is not available.</p>
          )}
        </div>

        <div className="glass-separator-top glass-card-subtle flex flex-wrap items-center justify-end gap-2.5 px-6 py-4">
          <button
            onClick={() => onDecide(job.id, 'cancel')}
            className="glass-btn-secondary rounded-xl px-4 py-2 text-xs font-medium"
          >
            Cancel
          </button>
          <button
            onClick={() => onDecide(job.id, 'new_document')}
            className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-medium"
          >
            <FilePlus2 className="h-3.5 w-3.5" /> Save as Separate Document
          </button>
          <button
            onClick={() => onDecide(job.id, 'new_version', info.matched_document_id)}
            className="nexora-btn-primary inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs"
          >
            <GitBranchPlus className="h-3.5 w-3.5" /> Create Version {nextVer}
          </button>
        </div>
      </div>
    </div>
  );
}
