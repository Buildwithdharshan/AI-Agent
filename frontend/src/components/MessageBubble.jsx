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
  const sourceType = message.metadata_json?.source_type;
  const retrievalConfidence = message.metadata_json?.retrieval_confidence;

  const resolveModelLabel = () => {
    const meta = message.metadata_json || {};
    if (meta.model_label) return meta.model_label;
    if (meta.provider_label && meta.model_display_name) {
      return `${meta.provider_label} · ${meta.model_display_name}`;
    }
    const raw = (message.model || '').trim();
    if (!raw) return null;
    if (
      raw === 'security_guard' ||
      raw === 'authorization_guard' ||
      raw === 'memory_manager' ||
      raw === 'router' ||
      raw === 'version_diff' ||
      raw.startsWith('mcp:')
    ) {
      return null;
    }
    if (raw === 'openai/gpt-oss-120b') return 'Groq · GPT-OSS 120B';
    if (raw.startsWith('groq:')) return `Groq · ${raw.slice(5)}`;
    if (raw.startsWith('ollama:')) return `Ollama · ${raw.slice(7)}`;
    if (raw.toLowerCase().includes('qwen')) return `Ollama · ${raw}`;
    if (meta.provider_label) return `${meta.provider_label} · ${raw}`;
    return raw;
  };
  const executedModelLabel = !isUser && !message.isError ? resolveModelLabel() : null;

  const SOURCE_BADGE = {
    documents: {
      label:
        message.metadata_json?.rag_status === 'answered_from_document'
          ? 'Documents (Global RAG)'
          : message.metadata_json?.rag_status === 'retrieval_error'
            ? 'Document Retrieval Error'
            : 'Documents',
      cls: 'bg-[#01e5d4]/14 text-teal-800 dark:text-[#5eead4]',
    },
    general_ai: {
      label: executedModelLabel || 'General AI',
      cls: 'bg-[#5886c1]/16 text-blue-800 dark:text-[#93c5fd]',
    },
    tasks: {
      label: 'Task Agent',
      cls: 'bg-[#8b5cf6]/16 text-violet-800 dark:text-[#d8b4fe]',
    },
    calculator: {
      label: 'Calculator',
      cls: 'bg-[#01e5d4]/14 text-teal-800 dark:text-[#5eead4]',
    },
    weather: {
      label: 'Live Weather',
      cls: 'bg-[#5886c1]/16 text-blue-800 dark:text-[#93c5fd]',
    },
    security_guard: {
      label: 'Safety Guard',
      cls: 'bg-amber-500/16 text-amber-800 dark:text-amber-300',
    },
    unsupported: {
      label: 'Unsupported Action',
      cls: 'bg-slate-500/14 text-slate-700 dark:text-slate-300',
    },
    clarification: {
      label: 'Clarification',
      cls: 'bg-[#8b5cf6]/16 text-violet-800 dark:text-[#d8b4fe]',
    },
  };
  const activeSourceBadge = !isUser && sourceType ? SOURCE_BADGE[sourceType] : null;
  const showSeparateModelBadge = Boolean(
    !isUser && executedModelLabel && sourceType !== 'general_ai'
  );

  return (
    <div className={`flex gap-3.5 animate-fade-in ${isUser ? 'justify-end' : 'justify-start'}`}>
      {!isUser && (
        <div
          className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl ${
            isSafetyRefusal
              ? 'bg-gradient-to-br from-amber-400 to-orange-500 text-white shadow-[0_8px_22px_-8px_rgba(245,158,11,0.55)]'
              : 'bg-[#040d27] text-[#01e5d4] shadow-[0_6px_20px_-6px_rgba(1,229,212,0.52),inset_0_1px_0_rgba(200,235,255,0.16)]'
          }`}
        >
          {isSafetyRefusal ? <ShieldCheck className="h-4 w-4" /> : <Bot className="h-4 w-4" />}
        </div>
      )}

      <div className={`min-w-0 ${isUser ? 'max-w-[85%] sm:max-w-[75%] items-end' : 'max-w-[90%] sm:max-w-[84%] items-start flex-1'} space-y-2.5`}>
        {!isUser && tools.length > 0 && <ToolStatusBar tools={tools} />}

        {isUser ? (
          <div className="rounded-3xl rounded-br-lg bg-gradient-to-br from-[#0d7c98]/90 via-[#3b5aa8]/88 to-[#6d3fd1]/88 backdrop-blur-md px-5 py-3 text-[14.5px] leading-relaxed text-white shadow-[0_14px_32px_-12px_rgba(1,180,212,0.34),0_6px_20px_-10px_rgba(119,77,201,0.36),inset_0_1px_0_rgba(255,255,255,0.22)]">
            <p className="whitespace-pre-wrap">{message.content}</p>
          </div>
        ) : message.isError ? (
          <div className="glass-alert-error rounded-2xl rounded-bl-md px-4 py-3 text-sm text-rose-800 dark:text-rose-200">
            <div className="markdown-body">
              <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeHighlight]}>
                {message.content}
              </ReactMarkdown>
            </div>
          </div>
        ) : isSafetyRefusal ? (
          <div className="glass-alert-warning rounded-2xl rounded-bl-md px-4 py-3 text-sm text-amber-900 dark:text-amber-100">
            <div className="markdown-body">
              <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeHighlight]}>
                {message.content}
              </ReactMarkdown>
            </div>
          </div>
        ) : (
          /* Clean, borderless editorial typography for AI responses */
          <div className="py-1 text-[14.5px] text-slate-800 dark:text-[#e6edf7]">
            {message.content ? (
              <div className="markdown-body">
                <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeHighlight]}>
                  {message.content}
                </ReactMarkdown>
              </div>
            ) : message.streaming ? (
              <span className="inline-flex items-center gap-1.5 py-2 text-slate-400">
                <span className="h-2 w-2 rounded-full bg-[#01e5d4] animate-pulse-soft" />
                <span className="h-2 w-2 rounded-full bg-[#5886c1] animate-pulse-soft [animation-delay:0.2s]" />
                <span className="h-2 w-2 rounded-full bg-[#8b5cf6] animate-pulse-soft [animation-delay:0.4s]" />
              </span>
            ) : null}

            {message.streaming && message.content && (
              <span className="inline-block ml-1 h-4 w-1.5 rounded-full bg-[#01e5d4] align-middle animate-pulse" />
            )}
          </div>
        )}

        {!isUser && weatherTool && <WeatherCard weather={weatherTool.data} compact />}

        {!isUser && calcTool && (
          <div className="glass-card inline-flex items-center gap-2.5 rounded-2xl px-4 py-2.5 text-xs">
            <Calculator className="h-4 w-4 text-teal-600 dark:text-[#01e5d4]" />
            <span className="font-mono text-slate-600 dark:text-[#9cb2d3]">{calcTool.data.expression}</span>
            <span className="text-slate-400">=</span>
            <span className="font-mono text-sm font-bold text-teal-700 dark:text-[#5eead4]">
              {String(calcTool.data.result)}
            </span>
          </div>
        )}

        {!isUser && inlineTasks.length > 0 && (
          <TaskCards tasks={inlineTasks} onAction={onTaskAction} />
        )}

        {!isUser && versionDiff && <VersionDiffView diff={versionDiff} />}

        {!isUser && (activeSourceBadge || showSeparateModelBadge || message.metadata_json?.rag_status === 'answered_from_document') && (
          <div className="flex flex-wrap items-center gap-2 pt-0.5">
            {activeSourceBadge && (
              <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[10px] font-semibold ${activeSourceBadge.cls}`}>
                {sourceType === 'documents' && <BookOpen className="h-3 w-3" />}
                {sourceType === 'security_guard' && <ShieldCheck className="h-3 w-3" />}
                {activeSourceBadge.label}
              </span>
            )}
            {showSeparateModelBadge && (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-[#5886c1]/16 px-2.5 py-1 text-[10px] font-semibold text-blue-800 dark:text-[#93c5fd]">
                {executedModelLabel}
              </span>
            )}
            {message.metadata_json?.rag_status === 'answered_from_document' &&
              typeof retrievalConfidence === 'number' && (
                <span className="glass-pill inline-flex items-center rounded-full px-2.5 py-1 text-[10px] font-medium text-slate-600 dark:text-[#93c5fd]">
                  Retrieval similarity: {Math.round(retrievalConfidence * 100)}%
                </span>
              )}
          </div>
        )}

        {!isUser && sources.length > 0 && (
          <SourceReferences sources={sources} onOpenReference={onOpenReference} />
        )}

        {!isUser && needsConfirm && onConfirmAction && (
          <div className="flex items-center gap-2 pt-1">
            <button
              onClick={() => onConfirmAction(message.metadata_json.pending_query)}
              className="rounded-xl bg-rose-500/90 px-4 py-2 text-xs font-semibold text-white shadow-[0_8px_20px_-8px_rgba(244,63,94,0.55)] hover:bg-rose-500 transition"
            >
              Confirm & Delete
            </button>
            <button
              onClick={() => onTaskAction?.('cancel')}
              className="glass-btn-secondary rounded-xl px-4 py-2 text-xs font-medium"
            >
              Cancel
            </button>
          </div>
        )}

        {!isUser && !message.streaming && message.content && (
          <div className="flex items-center gap-3 pt-0.5 text-[11px] text-slate-400 dark:text-[#6c83a6]">
            {message.created_at && (
              <span>
                {new Date(message.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
              </span>
            )}
            {message.metadata_json?.stopped_early && <span className="text-amber-400">· Stopped</span>}
            <div className="ml-auto flex items-center gap-1">
              {onRegenerate && (
                <button
                  onClick={onRegenerate}
                  className="glass-icon-btn inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px]"
                  title="Try again"
                >
                  <RotateCcw className="h-3 w-3" /> Regenerate
                </button>
              )}
              <button
                onClick={handleCopy}
                className="glass-icon-btn inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px]"
                title="Copy answer"
              >
                {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                {copied ? 'Copied' : 'Copy'}
              </button>
            </div>
          </div>
        )}
      </div>

      {isUser && (
        <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl glass-card-subtle text-slate-600 dark:text-[#b4c5e0]">
          <User className="h-4 w-4" />
        </div>
      )}
    </div>
  );
}
