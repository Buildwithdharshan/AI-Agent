import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  BookOpen,
  CloudSun,
  FileText,
  GitCompare,
  ListTodo,
  Paperclip,
  Send,
  Sparkles,
  Square,
  X,
} from 'lucide-react';
import { api } from '../lib/api';
import { MessageBubble } from './MessageBubble';
import { ToolStatusBar } from './ToolStatusBar';
import { UploadProgressCard } from './UploadProgressCard';

const STARTER_PROMPTS = [
  { label: 'Summarize a document', prompt: 'Summarize the key points from my uploaded document', icon: BookOpen },
  { label: 'Compare document versions', prompt: 'Compare Version 1 and Version 2 of my document', icon: GitCompare },
  { label: 'Check the weather', prompt: 'What is the weather in Chennai?', icon: CloudSun },
  { label: 'Manage tasks', prompt: 'Show all my tasks', icon: ListTodo },
];

export function ChatView({
  messages,
  isStreaming,
  statusMessage,
  activeTools,
  error,
  documents = [],
  selectedDocId,
  onSelectDocId,
  selectedVersionId,
  onSelectVersionId,
  useRag,
  onToggleRag,
  onSendMessage,
  onStopGeneration,
  onConfirmAction,
  onRegenerate,
  onUploadFile,
  activeJobs = [],
  onRetryJob,
  onCancelJob,
  onDismissJob,
  onReviewDecision,
  onOpenReference,
}) {
  const [input, setInput] = useState('');
  const [versions, setVersions] = useState([]);
  const [draggingFile, setDraggingFile] = useState(false);
  const bottomRef = useRef(null);
  const textareaRef = useRef(null);
  const fileInputRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isStreaming, statusMessage, activeJobs.length]);

  // Fetch versions whenever selected document changes
  useEffect(() => {
    if (!selectedDocId) {
      setVersions([]);
      return;
    }
    let active = true;
    api
      .listVersions(selectedDocId)
      .then((list) => {
        if (active) setVersions(list || []);
      })
      .catch(() => {
        if (active) setVersions([]);
      });
    return () => {
      active = false;
    };
  }, [selectedDocId, documents]);

  const selectedDoc = documents.find((d) => d.id === selectedDocId) || null;
  const selectedVer = versions.find((v) => v.id === selectedVersionId) || null;

  const handleSubmit = (e) => {
    e?.preventDefault();
    if (!input.trim() || isStreaming) return;
    const text = input;
    setInput('');
    if (textareaRef.current) textareaRef.current.style.height = 'auto';
    onSendMessage(text);
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  };

  const handleTextareaChange = (e) => {
    setInput(e.target.value);
    e.target.style.height = 'auto';
    e.target.style.height = `${Math.min(e.target.scrollHeight, 160)}px`;
  };

  const visibleJobs = activeJobs.slice(0, 2);

  return (
    <div
      className="relative flex h-full flex-col"
      onDragOver={(e) => {
        e.preventDefault();
        setDraggingFile(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setDraggingFile(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        setDraggingFile(false);
        const file = e.dataTransfer.files?.[0];
        if (file) onUploadFile?.(file);
      }}
    >
      {draggingFile && (
        <div className="pointer-events-none fixed inset-0 z-40 flex items-center justify-center bg-indigo-950/30 backdrop-blur-xs">
          <div className="rounded-3xl border-2 border-dashed border-indigo-500 bg-white/95 dark:bg-slate-900/95 px-10 py-8 text-center shadow-2xl">
            <Paperclip className="mx-auto h-8 w-8 text-indigo-600 dark:text-indigo-400" />
            <div className="mt-3 text-base font-bold text-slate-900 dark:text-white">Drop file to upload</div>
            <div className="mt-1 text-xs text-slate-500">Supports PDF, Word (.docx), and text (.txt)</div>
          </div>
        </div>
      )}
      {/* Messages Area */}
      <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-6">
        <div className="mx-auto max-w-3xl space-y-5">
          {/* Inline live upload progress cards (user can keep chatting or navigate freely!) */}
          {visibleJobs.length > 0 && (
            <div className="space-y-2.5">
              {visibleJobs.map((job) => (
                <UploadProgressCard
                  key={job.id}
                  job={job}
                  onRetry={onRetryJob}
                  onRetryOcr={onRetryJob}
                  onCancel={onCancelJob}
                  onDismiss={onDismissJob}
                  onReviewDecision={onReviewDecision}
                />
              ))}
            </div>
          )}

          {messages.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-10 sm:py-16 text-center animate-fade-in">
              <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-lg shadow-indigo-500/20">
                <Sparkles className="h-7 w-7" />
              </div>
              <h1 className="mt-5 text-2xl sm:text-3xl font-bold tracking-tight text-slate-900 dark:text-white">
                How can I help you today?
              </h1>
              <p className="mt-2 max-w-lg text-sm text-slate-500 dark:text-slate-400">
                Ask anything, query any version of your uploaded documents, manage tasks, check live weather, or run calculations — all in one conversation.
              </p>

              <div className="mt-8 grid w-full grid-cols-1 sm:grid-cols-2 gap-2.5 text-left">
                {STARTER_PROMPTS.map(({ label, prompt, icon: Icon }) => (
                  <button
                    key={label}
                    onClick={() => onSendMessage(prompt)}
                    className="group flex items-start gap-3 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 hover:border-indigo-400 dark:hover:border-indigo-600 hover:shadow-sm transition"
                  >
                    <div className="rounded-xl bg-indigo-50 dark:bg-indigo-950/60 p-2 text-indigo-600 dark:text-indigo-400 group-hover:scale-105 transition">
                      <Icon className="h-4 w-4" />
                    </div>
                    <div className="min-w-0">
                      <div className="text-xs font-semibold text-slate-800 dark:text-slate-100">
                        {label}
                      </div>
                      <div className="mt-0.5 truncate text-[11px] text-slate-500 dark:text-slate-400">
                        {prompt}
                      </div>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((msg, idx) => (
              <MessageBubble
                key={msg.id}
                message={msg}
                onConfirmAction={onConfirmAction}
                onOpenReference={onOpenReference}
                onTaskAction={(cmd) => onSendMessage(cmd)}
                onRegenerate={
                  msg.role === 'assistant' && idx === messages.length - 1 && !isStreaming
                    ? onRegenerate
                    : undefined
                }
              />
            ))
          )}

          {isStreaming && (statusMessage || activeTools.length > 0) && (
            <div className="flex flex-wrap items-center gap-2 pl-11 text-xs text-slate-500 dark:text-slate-400 animate-fade-in">
              {activeTools.length > 0 && <ToolStatusBar tools={activeTools} compact />}
              {statusMessage && <span>{statusMessage}</span>}
            </div>
          )}

          {error && (
            <div className="flex items-start gap-2 rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 px-4 py-3 text-xs text-rose-700 dark:text-rose-300">
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          <div ref={bottomRef} />
        </div>
      </div>

      {/* Composer with integrated Document & Version Selector */}
      <div className="border-t border-slate-200 dark:border-slate-800 bg-white/85 dark:bg-slate-900/85 backdrop-blur px-4 sm:px-6 py-3">
        <form onSubmit={handleSubmit} className="mx-auto max-w-3xl space-y-2">
          {/* Document & Version Selector Bar */}
          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            <div className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2 py-1">
              <FileText className="h-3.5 w-3.5 text-indigo-500" />
              <select
                value={selectedDocId || ''}
                onChange={(e) => {
                  const val = e.target.value || null;
                  onSelectDocId?.(val);
                  onSelectVersionId?.('latest');
                }}
                className="bg-transparent font-medium text-slate-700 dark:text-slate-200 outline-none max-w-[180px] truncate"
                title="Choose document"
              >
                <option value="">All Documents ({documents.length})</option>
                {documents.map((doc) => (
                  <option key={doc.id} value={doc.id}>
                    {doc.document_name || doc.filename}
                  </option>
                ))}
              </select>
            </div>

            {selectedDoc && (
              <div className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 dark:border-indigo-800 bg-indigo-50 dark:bg-indigo-950/60 px-2 py-1">
                <span className="text-indigo-700 dark:text-indigo-300 font-medium">Version:</span>
                <select
                  value={selectedVersionId || 'latest'}
                  onChange={(e) => onSelectVersionId?.(e.target.value)}
                  className="bg-transparent font-semibold text-indigo-800 dark:text-indigo-200 outline-none"
                  title="Select document version"
                >
                  <option value="latest">
                    Latest (V{selectedDoc.latest_version_number || 1})
                  </option>
                  {versions.map((v) => (
                    <option key={v.id} value={v.id}>
                      V{v.version_number}
                      {v.id === selectedDoc.latest_version_id ? ' (Latest)' : ''}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => {
                    onSelectDocId?.(null);
                    onSelectVersionId?.('latest');
                  }}
                  className="ml-0.5 text-indigo-500 hover:text-indigo-700"
                  title="Clear selection"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            )}

            {selectedDoc && (
              <span className="text-slate-400">
                Querying {selectedVer ? `V${selectedVer.version_number}` : `Latest (V${selectedDoc.latest_version_number || 1})`}
              </span>
            )}
          </div>

          {/* Input Box */}
          <div className="flex items-end gap-2 rounded-2xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 p-2 shadow-sm focus-within:border-indigo-500 focus-within:ring-2 focus-within:ring-indigo-500/20 transition">
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.docx,.txt"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) onUploadFile?.(file);
                if (fileInputRef.current) fileInputRef.current.value = '';
              }}
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex h-9 w-9 items-center justify-center rounded-xl text-slate-500 hover:bg-slate-100 hover:text-indigo-600 dark:hover:bg-slate-800 dark:hover:text-indigo-400 transition shrink-0"
              title="Upload document (PDF, DOCX, TXT)"
            >
              <Paperclip className="h-4 w-4" />
            </button>
            <textarea
              ref={textareaRef}
              rows={1}
              value={input}
              onChange={handleTextareaChange}
              onKeyDown={handleKeyDown}
              placeholder={
                selectedDoc
                  ? `Ask about ${selectedDoc.document_name || selectedDoc.filename}...`
                  : 'Ask anything, manage tasks, check weather, or upload a document...'
              }
              className="max-h-40 flex-1 resize-none bg-transparent px-1.5 py-2 text-sm text-slate-900 dark:text-slate-100 placeholder-slate-400 outline-none"
            />
            {isStreaming ? (
              <button
                type="button"
                onClick={onStopGeneration}
                className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-rose-600 px-3.5 text-xs font-medium text-white hover:bg-rose-700 transition shrink-0"
                title="Stop generation"
              >
                <Square className="h-3.5 w-3.5 fill-current" />
                Stop
              </button>
            ) : (
              <button
                type="submit"
                disabled={!input.trim()}
                className="inline-flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600 text-white hover:bg-indigo-700 disabled:opacity-40 disabled:cursor-not-allowed transition shrink-0"
                title="Send message"
              >
                <Send className="h-4 w-4" />
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-slate-500 dark:text-slate-400">
            <label className="inline-flex cursor-pointer items-center gap-2 select-none">
              <input
                type="checkbox"
                checked={useRag}
                onChange={(e) => onToggleRag(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
              />
              <span>Search my documents automatically</span>
            </label>
            <span>Enter to send · Shift+Enter for new line</span>
          </div>
        </form>
      </div>
    </div>
  );
}
