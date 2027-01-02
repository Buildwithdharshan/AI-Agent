import { AlertTriangle, CheckCircle2, Circle, FileText, Loader2, RefreshCw, ScanText, X } from 'lucide-react';
import { formatBytes } from '../lib/format';

const FRIENDLY_STAGE_LABELS = {
  waiting: 'Waiting',
  preparing: 'Preparing file',
  uploading: 'Uploading parts',
  verifying: 'Verifying upload',
  assembling: 'Reassembling file',
  uploaded: 'Uploaded',
  validating: 'Validating file',
  extracting: 'Reading text',
  cleaning: 'Cleaning text',
  structuring: 'Detecting pages & layout',
  chunking: 'Organizing sections',
  embedding: 'Preparing search',
  storing: 'Saving document',
  indexing: 'Finishing up',
  completed: 'Ready',
};

export function UploadProgressCard({ job, onRetry, onRetryOcr, onCancel, onDismiss, onReviewDecision, compact = false }) {
  if (!job) return null;

  const isDone = job.status === 'completed';
  const isFailed = job.status === 'failed';
  const isAwaiting = job.status === 'awaiting_decision';
  const isCancelled = job.status === 'cancelled';
  const isActive = !isDone && !isFailed && !isAwaiting && !isCancelled;
  const isDuplicate = Boolean(job.result?.duplicate);
  const warnings = job.result?.quality_warnings || [];
  const pct = Math.max(0, Math.min(100, job.progress_percent ?? 0));
  const stages = job.stages || [];

  return (
    <div
      className={`rounded-2xl p-4 text-sm transition ${
        isFailed
          ? 'glass-alert-error'
          : isAwaiting
            ? 'glass-alert-warning'
            : isDone
              ? 'glass-alert-success'
              : 'glass-card'
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="rounded-xl bg-[#01e5d4]/14 p-2 text-teal-700 dark:text-[#01e5d4] shrink-0">
            <FileText className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2 min-w-0">
              <span className="truncate font-semibold text-slate-900 dark:text-slate-100">
                {job.filename}
              </span>
              {job.file_size_bytes > 0 && (
                <span className="shrink-0 text-[10px] text-slate-400 dark:text-[#7f98bc]">
                  {formatBytes(job.file_size_bytes)}
                </span>
              )}
            </div>
            <div className={`text-xs ${isFailed ? 'text-rose-700 dark:text-rose-300' : 'text-slate-500 dark:text-[#9cb2d3]'}`}>
              {isFailed
                ? (job.error_message || 'Processing failed.')
                : isAwaiting
                  ? (job.message || 'Action needed before saving.')
                  : isCancelled
                    ? 'Upload cancelled.'
                    : isDone
                      ? (job.result?.message || job.message || 'Uploaded successfully.')
                      : (job.message || FRIENDLY_STAGE_LABELS[job.stage] || 'Processing...')}
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <span className="text-xs font-bold tabular-nums text-slate-700 dark:text-slate-200">
            {pct}%
          </span>
          {isActive && onCancel && (
            <button
              onClick={() => onCancel(job.id)}
              className="glass-icon-btn rounded-lg p-1 hover:text-rose-600 dark:hover:text-rose-400"
              title="Cancel upload"
              aria-label="Cancel upload"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
          {(isDone || isFailed || isCancelled) && onDismiss && (
            <button
              onClick={() => onDismiss(job.id)}
              className="glass-icon-btn rounded-lg p-1"
              title="Remove"
              aria-label="Remove"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Live Progress Bar */}
      <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-slate-200/70 dark:bg-white/[0.07]">
        <div
          className={`h-full rounded-full transition-all duration-300 ${
            isFailed
              ? 'bg-rose-500'
              : isAwaiting
                ? 'bg-amber-400'
                : isDone
                  ? 'bg-emerald-400'
                  : 'bg-gradient-to-r from-[#01e5d4] via-[#38bdf8] to-[#8b5cf6] shadow-nexora-cyan'
          }`}
          style={{ width: `${pct}%` }}
        />
      </div>

      {/* Stage List */}
      {!compact && stages.length > 0 && !isDuplicate && (
        <div className="mt-3 grid grid-cols-2 sm:grid-cols-5 gap-1.5">
          {stages.map((st) => {
            const label = FRIENDLY_STAGE_LABELS[st.key] || st.label;
            const done = st.status === 'completed';
            const active = st.status === 'in_progress';
            const failed = st.status === 'failed';
            return (
              <div
                key={st.key}
                className={`flex items-center gap-1.5 rounded-xl px-2.5 py-1.5 text-[11px] ${
                  done
                    ? 'bg-emerald-500/14 text-emerald-700 dark:text-emerald-300'
                    : active
                      ? 'bg-[#01e5d4]/16 text-teal-800 dark:text-[#5eead4] font-medium'
                      : failed
                        ? 'bg-rose-500/16 text-rose-700 dark:text-rose-300 font-medium'
                        : 'bg-slate-200/50 text-slate-400 dark:bg-white/[0.03] dark:text-[#6c83a6]'
                }`}
              >
                {done ? (
                  <CheckCircle2 className="h-3 w-3 shrink-0" />
                ) : active ? (
                  <Loader2 className="h-3 w-3 shrink-0 animate-spin" />
                ) : failed ? (
                  <AlertTriangle className="h-3 w-3 shrink-0" />
                ) : (
                  <Circle className="h-3 w-3 shrink-0 opacity-50" />
                )}
                <span className="truncate">{label}</span>
              </div>
            );
          })}
        </div>
      )}

      {/* Quality warnings if any */}
      {isDone && warnings.length > 0 && (
        <div className="glass-alert-warning mt-3 flex items-start gap-2 rounded-xl p-3 text-xs text-amber-800 dark:text-amber-200">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
          <div className="space-y-0.5">
            <div className="font-semibold">Some pages had low readability</div>
            <div>
              Affected page(s): {warnings.map((w) => w.page_number).filter(Boolean).join(', ')}. You can retry with the scan reader (OCR) for clearer results.
            </div>
          </div>
        </div>
      )}

      {/* Actions */}
      {(isAwaiting || isFailed) && (
        <div className="mt-3 flex flex-wrap gap-2">
          {isAwaiting && onReviewDecision && (
            <button
              onClick={() => onReviewDecision(job)}
              className="inline-flex items-center gap-1.5 rounded-xl bg-amber-500/90 px-3.5 py-1.5 text-xs font-semibold text-[#02081a] hover:bg-amber-400 transition"
            >
              Review Changes
            </button>
          )}
          {isFailed && onRetry && (
            <button
              onClick={() => onRetry(job.id, false)}
              className="inline-flex items-center gap-1.5 rounded-xl bg-rose-500/90 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-500 transition"
            >
              <RefreshCw className="h-3.5 w-3.5" /> Retry
            </button>
          )}
          {isFailed && onRetryOcr && job.file_type === 'pdf' && (
            <button
              onClick={() => onRetryOcr(job.id, true)}
              className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs font-medium"
            >
              <ScanText className="h-3.5 w-3.5" /> Retry with Scan Reader
            </button>
          )}
        </div>
      )}
    </div>
  );
}
