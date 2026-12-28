import { useEffect, useRef, useState } from 'react';
import { BookOpen, FileText, Loader2, Send, Square, UploadCloud } from 'lucide-react';
import { api } from '../lib/api';
import { MessageBubble } from './MessageBubble';

export function RagChatView({
  documents,
  messages,
  conversationId,
  selectedDocIds,
  onChangeSelectedDocIds,
  isStreaming,
  statusMessage,
  error,
  onSendRagMessage,
  onStopGeneration,
  onDocumentsChanged,
  onRegenerate,
}) {
  const [input, setInput] = useState('');
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef(null);
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isStreaming]);

  const toggleDoc = (id) => {
    if (selectedDocIds.includes(id)) {
      onChangeSelectedDocIds(selectedDocIds.filter((x) => x !== id));
    } else {
      onChangeSelectedDocIds([...selectedDocIds, id]);
    }
  };

  const handleQuickUpload = async (file) => {
    if (!file) return;
    setUploading(true);
    try {
      const res = await api.uploadDocument(file);
      onDocumentsChanged?.();
      if (res?.document?.id && !selectedDocIds.includes(res.document.id)) {
        onChangeSelectedDocIds([...selectedDocIds, res.document.id]);
      }
    } catch (err) {
      alert("Sorry, I couldn't upload that document. Please try again.");
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const handleSubmit = (e) => {
    e?.preventDefault();
    if (!input.trim() || isStreaming) return;
    const text = input;
    setInput('');
    onSendRagMessage(text);
  };

  return (
    <div className="flex h-full flex-col">
      {/* Document Picker Bar */}
      <div className="border-b border-slate-200 dark:border-slate-800 bg-white/80 dark:bg-slate-900/80 backdrop-blur px-4 sm:px-6 py-2.5">
        <div className="mx-auto max-w-4xl flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="inline-flex items-center gap-1.5 font-semibold text-emerald-700 dark:text-emerald-400 mr-1">
              <BookOpen className="h-3.5 w-3.5" /> Documents:
            </span>
            <button
              onClick={() => onChangeSelectedDocIds([])}
              className={`rounded-full px-2.5 py-1 text-[11px] font-medium border transition ${
                selectedDocIds.length === 0
                  ? 'border-emerald-500 bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                  : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 hover:border-emerald-400'
              }`}
            >
              All Documents ({documents.length})
            </button>
            {documents.map((doc) => {
              const active = selectedDocIds.includes(doc.id);
              return (
                <button
                  key={doc.id}
                  onClick={() => toggleDoc(doc.id)}
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium border transition max-w-[180px] ${
                    active
                      ? 'border-emerald-500 bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                      : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 hover:border-emerald-400'
                  }`}
                  title={doc.filename}
                >
                  <FileText className="h-3 w-3 shrink-0" />
                  <span className="truncate">{doc.filename}</span>
                </button>
              );
            })}
          </div>
          <div>
            <input
              ref={fileRef}
              type="file"
              accept=".pdf,.docx,.txt"
              className="hidden"
              onChange={(e) => handleQuickUpload(e.target.files?.[0])}
            />
            <button
              onClick={() => fileRef.current?.click()}
              disabled={uploading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1 text-[11px] font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition"
            >
              {uploading ? <Loader2 className="h-3 w-3 animate-spin" /> : <UploadCloud className="h-3 w-3" />}
              {uploading ? 'Uploading...' : 'Upload'}
            </button>
          </div>
        </div>
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-6">
        <div className="mx-auto max-w-3xl space-y-5">
          {messages.length === 0 ? (
            <div className="py-12 text-center">
              <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-emerald-500 to-teal-600 text-white shadow-lg shadow-emerald-500/20">
                <BookOpen className="h-6 w-6" />
              </div>
              <h2 className="mt-4 text-xl font-bold text-slate-900 dark:text-white">
                Chat with Documents
              </h2>
              <p className="mt-1.5 max-w-md mx-auto text-sm text-slate-500 dark:text-slate-400">
                Ask questions about your PDF, Word, or text files. Every chat is saved in your <b>Document Chat History</b> with page references.
              </p>
            </div>
          ) : (
            messages.map((msg, i) => (
              <MessageBubble
                key={msg.id}
                message={msg}
                onRegenerate={
                  msg.role === 'assistant' && i === messages.length - 1 && !isStreaming
                    ? onRegenerate
                    : undefined
                }
              />
            ))
          )}
          {isStreaming && statusMessage && (
            <div className="pl-11 text-xs text-slate-500 dark:text-slate-400">{statusMessage}</div>
          )}
          {error && (
            <div className="rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 px-4 py-3 text-xs text-rose-700 dark:text-rose-300">
              {error}
            </div>
          )}
          <div ref={bottomRef} />
        </div>
      </div>

      {/* Composer */}
      <div className="border-t border-slate-200 dark:border-slate-800 bg-white/80 dark:bg-slate-900/80 backdrop-blur px-4 sm:px-6 py-3.5">
        <form onSubmit={handleSubmit} className="mx-auto max-w-3xl flex items-end gap-2 rounded-2xl border border-emerald-300/70 dark:border-emerald-800/80 bg-white dark:bg-slate-950 p-2 shadow-sm focus-within:ring-2 focus-within:ring-emerald-500/20">
          <textarea
            rows={1}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                handleSubmit();
              }
            }}
            placeholder={
              selectedDocIds.length
                ? `Ask a question about ${selectedDocIds.length} selected document(s)...`
                : 'Ask a question about your uploaded documents...'
            }
            className="max-h-36 flex-1 resize-none bg-transparent px-2.5 py-2 text-sm outline-none"
          />
          {isStreaming ? (
            <button
              type="button"
              onClick={onStopGeneration}
              className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-rose-600 px-3.5 text-xs font-medium text-white hover:bg-rose-700 transition"
            >
              <Square className="h-3.5 w-3.5 fill-current" /> Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              className="inline-flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-40 transition"
            >
              <Send className="h-4 w-4" />
            </button>
          )}
        </form>
        {conversationId && (
          <div className="mx-auto max-w-3xl mt-1 px-1 text-[10px] text-slate-400">
            Saved in Document Chat History
          </div>
        )}
      </div>
    </div>
  );
}
