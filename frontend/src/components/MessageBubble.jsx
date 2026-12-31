import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import rehypeHighlight from 'rehype-highlight';
import { BookOpen, Bot, Calculator, Check, Copy, RotateCcw, ShieldCheck, User } from 'lucide-react';
import { useState } from 'react';
import { ToolStatusBar } from './ToolStatusBar';
import { SourceReferences } from './SourceReferences';
import { WeatherCard } from './WeatherCard';
import { VersionDiffView } from './VersionDiffView';
import { TaskCards } from './TaskCards';

export function MessageBubble({
  message,
  onConfirmAction,
  onRegenerate,
  onOpenReference,
  onTaskAction,
}) {
  const isUser = message.role === 'user';
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.content || '');
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // ignore clipboard errors
    }
  };

  const tools = message.tools_json || [];
  const sources = message.sources_json || [];
  const weatherTool = tools.find((t) => t.tool_name === 'weather_lookup' && t.success && t.data);
  const calcTool = tools.find((t) => t.tool_name === 'calculator' && t.success && t.data);
  const taskTool = tools.find((t) => t.tool_name === 'task_management' && t.success && t.data);
  const inlineTasks = taskTool?.data?.tasks || taskTool?.data?.matches || [];
  const versionDiff = message.metadata_json?.version_diff;
  const needsConfirm = message.metadata_json?.requires_confirmation && message.metadata_json?.pending_query;
  const isSafetyRefusal = message.intent === 'security_refusal';

  return (
    <div className={`flex gap-3 animate-fade-in ${isUser ? 'justify-end' : 'justify-start'}`}>
      {!isUser && (
        <div
          className={`mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl text-white shadow-sm ${
            isSafetyRefusal
              ? 'bg-gradient-to-br from-amber-500 to-orange-600'
              : 'bg-gradient-to-br from-indigo-500 to-violet-600'
          }`}
        >
          {isSafetyRefusal ? <ShieldCheck className="h-4 w-4" /> : <Bot className="h-4 w-4" />}
        </div>
      )}

      <div className={`max-w-[88%] sm:max-w-[80%] space-y-2 ${isUser ? 'items-end' : 'items-start'}`}>
        {!isUser && tools.length > 0 && <ToolStatusBar tools={tools} />}

        <div
          className={`rounded-2xl px-4 py-3 text-sm shadow-sm ${
            isUser
              ? 'bg-indigo-600 text-white rounded-br-md'
              : message.isError
                ? 'border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 text-rose-800 dark:text-rose-200 rounded-bl-md'
                : isSafetyRefusal
                  ? 'border border-amber-200 dark:border-amber-900/70 bg-amber-50/70 dark:bg-amber-950/30 text-amber-900 dark:text-amber-100 rounded-bl-md'
                  : 'border border-slate-200/80 dark:border-slate-800 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 rounded-bl-md'
          }`}
        >
          {isUser ? (
            <p className="whitespace-pre-wrap leading-relaxed">{message.content}</p>
          ) : (
            <>
              {message.content ? (
                <div className="markdown-body">
                  <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeHighlight]}>
                    {message.content}
                  </ReactMarkdown>
                </div>
              ) : message.streaming ? (
                <span className="inline-flex items-center gap-1.5 text-slate-400">
                  <span className="h-2 w-2 rounded-full bg-indigo-500 animate-pulse-soft" />
                  <span className="h-2 w-2 rounded-full bg-indigo-500 animate-pulse-soft [animation-delay:0.2s]" />
                  <span className="h-2 w-2 rounded-full bg-indigo-500 animate-pulse-soft [animation-delay:0.4s]" />
                </span>
              ) : null}

              {message.streaming && message.content && (
                <span className="inline-block ml-1 h-4 w-1.5 bg-indigo-500 align-middle animate-pulse" />
              )}
            </>
          )}
        </div>

        {!isUser && weatherTool && <WeatherCard weather={weatherTool.data} compact />}

        {!isUser && calcTool && (
          <div className="inline-flex items-center gap-2.5 rounded-xl border border-indigo-200 dark:border-indigo-900/70 bg-indigo-50/70 dark:bg-indigo-950/40 px-3.5 py-2 text-xs">
            <Calculator className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
            <span className="font-mono text-slate-600 dark:text-slate-300">{calcTool.data.expression}</span>
            <span className="text-slate-400">=</span>
            <span className="font-mono text-sm font-bold text-indigo-700 dark:text-indigo-300">
              {String(calcTool.data.result)}
            </span>
          </div>
        )}

        {!isUser && inlineTasks.length > 0 && (
          <TaskCards tasks={inlineTasks} onAction={onTaskAction} />
        )}

        {!isUser && versionDiff && <VersionDiffView diff={versionDiff} />}

        {!isUser && message.metadata_json?.rag_status === 'answered_from_document' && (
          <div className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 dark:bg-emerald-950/50 border border-emerald-200 dark:border-emerald-900 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
            <BookOpen className="h-3 w-3" />
            Answer generated from selected document
          </div>
        )}

        {!isUser && sources.length > 0 && (
          <SourceReferences sources={sources} onOpenReference={onOpenReference} />
        )}

        {!isUser && needsConfirm && onConfirmAction && (
          <div className="flex items-center gap-2">
            <button
              onClick={() => onConfirmAction(message.metadata_json.pending_query)}
              className="rounded-xl bg-rose-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-rose-700 transition shadow-sm"
            >
              Confirm & Delete
            </button>
            <button
              onClick={() => onTaskAction?.('cancel')}
              className="rounded-xl border border-slate-200 dark:border-slate-700 px-3.5 py-1.5 text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition"
            >
              Cancel
            </button>
          </div>
        )}

        {!isUser && !message.streaming && message.content && (
          <div className="flex items-center gap-3 px-1 text-[11px] text-slate-400">
            {message.created_at && (
              <span>
                {new Date(message.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
              </span>
            )}
            {message.metadata_json?.stopped_early && <span className="text-amber-500">· Stopped</span>}
            <div className="ml-auto flex items-center gap-2.5">
              {onRegenerate && (
                <button
                  onClick={onRegenerate}
                  className="inline-flex items-center gap-1 hover:text-slate-700 dark:hover:text-slate-200 transition"
                  title="Try again"
                >
                  <RotateCcw className="h-3 w-3" /> Regenerate
                </button>
              )}
              <button
                onClick={handleCopy}
                className="inline-flex items-center gap-1 hover:text-slate-700 dark:hover:text-slate-200 transition"
                title="Copy answer"
              >
                {copied ? <Check className="h-3 w-3 text-emerald-500" /> : <Copy className="h-3 w-3" />}
                {copied ? 'Copied' : 'Copy'}
              </button>
            </div>
          </div>
        )}
      </div>

      {isUser && (
        <div className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-slate-200">
          <User className="h-4 w-4" />
        </div>
      )}
    </div>
  );
}
