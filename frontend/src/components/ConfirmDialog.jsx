import { AlertTriangle, X } from 'lucide-react';

export function ConfirmDialog({
  open,
  title = 'Confirm action',
  message,
  confirmLabel = 'Delete',
  cancelLabel = 'Cancel',
  danger = true,
  onConfirm,
  onCancel,
}) {
  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#02081a]/70 backdrop-blur-md p-4 animate-fade-in"
      role="dialog"
      aria-modal="true"
    >
      <div className="glass-modal w-full max-w-md rounded-3xl p-6 animate-scale-in">
        <div className="flex items-start gap-3.5">
          <div
            className={`mt-0.5 rounded-2xl p-2.5 ${
              danger
                ? 'bg-rose-500/16 text-rose-500 dark:text-rose-400'
                : 'bg-[#01e5d4]/16 text-teal-600 dark:text-[#01e5d4]'
            }`}
          >
            <AlertTriangle className="h-5 w-5" />
          </div>
          <div className="flex-1">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-slate-900 dark:text-slate-100">{title}</h3>
              <button
                onClick={onCancel}
                className="glass-icon-btn rounded-xl p-1"
                aria-label="Close"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="mt-2 text-sm text-slate-600 dark:text-[#9cb2d3] leading-relaxed">{message}</p>
          </div>
        </div>
        <div className="mt-6 flex justify-end gap-2.5">
          <button
            onClick={onCancel}
            className="glass-btn-secondary rounded-xl px-4 py-2 text-sm font-medium"
          >
            {cancelLabel}
          </button>
          <button
            onClick={onConfirm}
            className={
              danger
                ? 'rounded-xl bg-rose-500/90 px-4 py-2 text-sm font-semibold text-white shadow-[0_10px_24px_-8px_rgba(244,63,94,0.5)] hover:bg-rose-500 transition'
                : 'nexora-btn-primary rounded-xl px-4 py-2 text-sm'
            }
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
