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
          <h4 className="text-[11px] font-semibold uppercase tracking-[0.09em] text-slate-500 dark:text-[#8ea9d0]">
            LLM Diagnostics Suite (Real Live Tests)
          </h4>
          <p className="text-[11px] text-slate-400 dark:text-[#6c83a6]">
            Tests Ollama connectivity, model availability, QA, JSON output, reasoning, intent routing, hallucination handling, and latency.
          </p>
        </div>
        <button
          onClick={handleRun}
          disabled={running}
          className="nexora-btn-primary inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs"
        >
          {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
          {running ? 'Running 12 tests...' : 'Run LLM Tests'}
        </button>
      </div>

      {error && (
        <div className="glass-alert-error rounded-2xl p-3 text-xs text-rose-700 dark:text-rose-200">
          {error}
        </div>
      )}

      {report && (
        <div className="space-y-3">
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5 text-xs">
            <div className="glass-card-subtle rounded-2xl p-3.5">
              <div className="text-[10px] text-slate-400 uppercase tracking-wider">Model</div>
              <div className="mt-1 font-mono font-semibold truncate text-slate-900 dark:text-white">{report.model_name}</div>
            </div>
            <div className="glass-card-subtle rounded-2xl p-3.5">
              <div className="text-[10px] text-slate-400 uppercase tracking-wider">Passed</div>
              <div className="mt-1 font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
                {report.passed_tests} / {report.total_tests}
              </div>
            </div>
            <div className="glass-card-subtle rounded-2xl p-3.5">
              <div className="text-[10px] text-slate-400 uppercase tracking-wider">Failed</div>
              <div className="mt-1 font-bold text-rose-600 dark:text-rose-400 tabular-nums">{report.failed_tests}</div>
            </div>
            <div className="glass-card-subtle rounded-2xl p-3.5">
              <div className="text-[10px] text-slate-400 uppercase tracking-wider">Success Rate</div>
              <div className="mt-1 font-bold text-teal-700 dark:text-[#01e5d4] tabular-nums">{report.success_percent}%</div>
            </div>
            <div className="glass-card-subtle rounded-2xl p-3.5">
              <div className="text-[10px] text-slate-400 uppercase tracking-wider">Avg Latency</div>
              <div className="mt-1 font-mono font-semibold text-slate-900 dark:text-white tabular-nums">{report.average_response_ms} ms</div>
            </div>
          </div>

          <div className="glass-card-subtle glass-divide-y rounded-2xl overflow-hidden">
            {(report.results || []).map((r) => (
              <div key={r.id} className="flex flex-wrap items-start justify-between gap-2 px-4 py-3 text-xs">
                <div className="flex items-start gap-2.5 min-w-0 flex-1">
                  {r.passed ? (
                    <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0 mt-0.5" />
                  ) : (
                    <XCircle className="h-4 w-4 text-rose-400 shrink-0 mt-0.5" />
                  )}
                  <div className="min-w-0">
                    <div className="font-semibold text-slate-800 dark:text-slate-100">
                      {r.name}{' '}
                      <span className="ml-1 rounded-md bg-slate-500/14 px-1.5 py-0.5 text-[10px] font-normal text-slate-500 dark:text-[#9cb2d3]">
                        {r.category}
                      </span>
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-500 dark:text-[#8ea9d0] break-words">
                      <span className="font-medium">Actual:</span> {r.actual || r.error || '—'}
                    </div>
                  </div>
                </div>
                <span className="font-mono text-[11px] text-slate-400 dark:text-[#6c83a6] shrink-0">{r.duration_ms} ms</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
