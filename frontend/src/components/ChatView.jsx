import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  BookOpen,
  Calculator,
  Clock,
  CloudSun,
  ListTodo,
  Send,
  Sparkles,
  Square,
} from 'lucide-react';
import { MessageBubble } from './MessageBubble';
import { ToolStatusBar } from './ToolStatusBar';

const STARTER_PROMPTS = [
  { label: 'Weather in Chennai', prompt: 'What is the weather in Chennai?', icon: CloudSun },
  { label: 'Calculate expression', prompt: 'Calculate (125 * 4) + sqrt(144) - 15% of 200', icon: Calculator },
  { label: 'Add a task', prompt: 'Add task Review project architecture high priority due tomorrow', icon: ListTodo },
  { label: 'Show pending tasks', prompt: 'Show my pending tasks', icon: ListTodo },
  { label: 'Current date & time', prompt: 'What is the current date and time?', icon: Clock },
  { label: 'Ask uploaded docs', prompt: 'Summarize the key points from my uploaded documents', icon: BookOpen },
];

export function ChatView({
  messages,
  isStreaming,
  statusMessage,
  activeTools,
  error,
  useRag,
  onToggleRag,
  onSendMessage,
  onStopGeneration,
  onConfirmAction,
  onRegenerate,
  documentCount,
}) {
  const [input, setInput] = useState('');
  const bottomRef = useRef(null);
  const textareaRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isStreaming, statusMessage]);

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

  return (
    <div className="flex h-full flex-col">
      {/* Messages Area */}
      <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-6">
        <div className="mx-auto max-w-3xl space-y-5">
          {messages.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-10 sm:py-16 text-center animate-fade-in">
              <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-lg shadow-indigo-500/20">
                <Sparkles className="h-7 w-7" />
              </div>
              <h1 className="mt-5 text-2xl sm:text-3xl font-bold tracking-tight text-slate-900 dark:text-white">
                How can I help you today?
              </h1>
              <p className="mt-2 max-w-lg text-sm text-slate-500 dark:text-slate-400">
                Ask anything, search your uploaded documents, check the weather, do quick math, or organize your daily tasks.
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

      {/* Composer */}
      <div className="border-t border-slate-200 dark:border-slate-800 bg-white/80 dark:bg-slate-900/80 backdrop-blur px-4 sm:px-6 py-3.5">
        <form onSubmit={handleSubmit} className="mx-auto max-w-3xl space-y-2">
          <div className="flex items-end gap-2 rounded-2xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 p-2 shadow-sm focus-within:border-indigo-500 focus-within:ring-2 focus-within:ring-indigo-500/20 transition">
            <textarea
              ref={textareaRef}
              rows={1}
              value={input}
              onChange={handleTextareaChange}
              onKeyDown={handleKeyDown}
              placeholder="Ask anything, check weather, calculate, manage tasks, or query your docs..."
              className="max-h-40 flex-1 resize-none bg-transparent px-2.5 py-2 text-sm text-slate-900 dark:text-slate-100 placeholder-slate-400 outline-none"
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
              <span>
                Include my documents · {documentCount} saved
              </span>
            </label>
            <span>Enter to send · Shift+Enter for new line</span>
          </div>
        </form>
      </div>
    </div>
  );
}
