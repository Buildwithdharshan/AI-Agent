import { useState } from 'react';
import { CheckCircle2, Loader2, Play, XCircle } from 'lucide-react';
import { api } from '../lib/api';

export function LLMTestingView() {
  const [running, setRunning] = useState(false);
  const [report, setReport] = useState(null);
  const [error, setError] = useState(null);

  const handleRun = async () => {
    setRunning(true);
    setError(null);
    try {
      const data = await api.runLlmTests();
      setReport(data);
    } catch (err) {
      setError(err.message || 'Could not run LLM diagnostics. Verify the backend is running.');
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            LLM Diagnostics Suite (Real Live Tests)
          </h4>
          <p className="text-[11px] text-slate-400">
            Tests Ollama connectivity, model availability, QA, JSON output, reasoning, intent routing, hallucination handling, and latency.
          </p>
        </div>
        <button
          onClick={handleRun}
          disabled={running}
          className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50 transition"
        >
          {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
          {running ? 'Running 12 tests...' : 'Run LLM Tests'}
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/30 p-3 text-xs text-rose-700 dark:text-rose-300">
          {error}
        </div>
      )}

      {report && (
        <div className="space-y-3">
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5 text-xs">
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 p-3">
              <div className="text-[10px] text-slate-400 uppercase">Model</div>
              <div className="mt-1 font-mono font-semibold truncate">{report.model_name}</div>
            </div>
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 p-3">
              <div className="text-[10px] text-slate-400 uppercase">Passed</div>
              <div className="mt-1 font-bold text-emerald-600 dark:text-emerald-400">
                {report.passed_tests} / {report.total_tests}
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 p-3">
              <div className="text-[10px] text-slate-400 uppercase">Failed</div>
              <div className="mt-1 font-bold text-rose-600 dark:text-rose-400">{report.failed_tests}</div>
            </div>
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 p-3">
              <div className="text-[10px] text-slate-400 uppercase">Success Rate</div>
              <div className="mt-1 font-bold text-indigo-600 dark:text-indigo-400">{report.success_percent}%</div>
            </div>
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 p-3">
              <div className="text-[10px] text-slate-400 uppercase">Avg Latency</div>
              <div className="mt-1 font-mono font-semibold">{report.average_response_ms} ms</div>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden divide-y divide-slate-200 dark:divide-slate-800">
            {(report.results || []).map((r) => (
              <div key={r.id} className="flex flex-wrap items-start justify-between gap-2 px-3.5 py-2.5 text-xs bg-white dark:bg-slate-900">
                <div className="flex items-start gap-2 min-w-0 flex-1">
                  {r.passed ? (
                    <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0 mt-0.5" />
                  ) : (
                    <XCircle className="h-4 w-4 text-rose-500 shrink-0 mt-0.5" />
                  )}
                  <div className="min-w-0">
                    <div className="font-semibold text-slate-800 dark:text-slate-100">
                      {r.name}{' '}
                      <span className="ml-1 rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 text-[10px] font-normal text-slate-500">
                        {r.category}
                      </span>
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400 break-words">
                      <span className="font-medium">Actual:</span> {r.actual || r.error || '—'}
                    </div>
                  </div>
                </div>
                <span className="font-mono text-[11px] text-slate-400 shrink-0">{r.duration_ms} ms</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
