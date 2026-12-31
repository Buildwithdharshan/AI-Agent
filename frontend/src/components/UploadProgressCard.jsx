import { AlertTriangle, CheckCircle2, Circle, FileText, Loader2, RefreshCw, ScanText, X } from 'lucide-react';
import { formatBytes } from '../lib/format';

const FRIENDLY_STAGE_LABELS = {
  waiting: 'Waiting',
  uploading: 'Uploading',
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
      className={`rounded-2xl border p-4 text-sm shadow-sm transition ${
        isFailed
          ? 'border-rose-200 dark:border-rose-900 bg-rose-50/70 dark:bg-rose-950/30'
          : isAwaiting
            ? 'border-amber-300 dark:border-amber-800 bg-amber-50/80 dark:bg-amber-950/30'
            : isDone
              ? 'border-emerald-200 dark:border-emerald-900 bg-emerald-50/70 dark:bg-emerald-950/30'
              : 'border-indigo-200 dark:border-indigo-900 bg-white dark:bg-slate-900'
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="rounded-xl bg-slate-100 dark:bg-slate-800 p-2 text-indigo-600 dark:text-indigo-400 shrink-0">
            <FileText className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2 min-w-0">
              <span className="truncate font-semibold text-slate-900 dark:text-slate-100">
                {job.filename}
              </span>
              {job.file_size_bytes > 0 && (
                <span className="shrink-0 text-[10px] text-slate-400">
                  {formatBytes(job.file_size_bytes)}
                </span>
              )}
            </div>
            <div className={`text-xs ${isFailed ? 'text-rose-700 dark:text-rose-300' : 'text-slate-500 dark:text-slate-400'}`}>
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
              className="rounded-lg p-1 text-slate-400 hover:bg-rose-100 hover:text-rose-600 dark:hover:bg-rose-950/60"
              title="Cancel upload"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
          {(isDone || isFailed || isCancelled) && onDismiss && (
            <button
              onClick={() => onDismiss(job.id)}
              className="rounded-lg p-1 text-slate-400 hover:bg-slate-200/70 dark:hover:bg-slate-800"
              title="Remove"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Live Progress Bar */}
      <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-slate-200/80 dark:bg-slate-800">
        <div
          className={`h-full rounded-full transition-all duration-300 ${
            isFailed
              ? 'bg-rose-500'
              : isAwaiting
                ? 'bg-amber-500'
                : isDone
                  ? 'bg-emerald-500'
                  : 'bg-indigo-600'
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
                className={`flex items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] ${
                  done
                    ? 'bg-emerald-100/70 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300'
                    : active
                      ? 'bg-indigo-100 text-indigo-800 dark:bg-indigo-950/70 dark:text-indigo-200 font-medium'
                      : failed
                        ? 'bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300 font-medium'
                        : 'bg-slate-100/70 text-slate-400 dark:bg-slate-800/50 dark:text-slate-500'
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
        <div className="mt-3 flex items-start gap-2 rounded-xl border border-amber-200 dark:border-amber-900 bg-amber-50 dark:bg-amber-950/30 p-2.5 text-xs text-amber-800 dark:text-amber-200">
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
      <div className="mt-3 flex flex-wrap gap-2">
        {isAwaiting && onReviewDecision && (
          <button
            onClick={() => onReviewDecision(job)}
            className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-700 transition"
          >
            Review Changes
          </button>
        )}
        {isFailed && onRetry && (
          <button
            onClick={() => onRetry(job.id, false)}
            className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-700 transition"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Retry
          </button>
        )}
        {isFailed && onRetryOcr && job.file_type === 'pdf' && (
          <button
            onClick={() => onRetryOcr(job.id, true)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition"
          >
            <ScanText className="h-3.5 w-3.5" /> Retry with Scan Reader
          </button>
        )}
      </div>
    </div>
  );
}
