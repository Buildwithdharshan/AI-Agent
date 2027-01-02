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
    } catch {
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
      <div className="glass-sidebar glass-separator-bottom px-4 sm:px-6 py-3">
        <div className="mx-auto max-w-4xl flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="inline-flex items-center gap-1.5 font-semibold text-teal-700 dark:text-[#01e5d4] mr-1">
              <BookOpen className="h-3.5 w-3.5" /> Documents:
            </span>
            <button
              onClick={() => onChangeSelectedDocIds([])}
              className={`rounded-full px-3 py-1 text-[11px] font-medium transition ${
                selectedDocIds.length === 0
                  ? 'glass-conv-item-active text-teal-800 dark:text-[#01e5d4]'
                  : 'glass-pill text-slate-600 dark:text-[#9cb2d3]'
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
                  className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px] font-medium transition max-w-[180px] ${
                    active
                      ? 'glass-conv-item-active text-teal-800 dark:text-[#01e5d4]'
                      : 'glass-pill text-slate-600 dark:text-[#9cb2d3]'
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
              className="glass-btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-[11px] font-medium"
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
            <div className="py-14 text-center">
              <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-[#01e5d4] via-[#38bdf8] to-[#8b5cf6] text-[#02081a] shadow-nexora-cyan">
                <BookOpen className="h-6 w-6" />
              </div>
              <h2 className="mt-4 text-xl font-bold text-slate-900 dark:text-white">
                Chat with Documents
              </h2>
              <p className="mt-1.5 max-w-md mx-auto text-sm text-slate-500 dark:text-[#9cb2d3]">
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
            <div className="pl-11 text-xs text-slate-500 dark:text-[#8ea9d0]">{statusMessage}</div>
          )}
          {error && (
            <div className="glass-alert-error rounded-2xl px-4 py-3 text-xs text-rose-700 dark:text-rose-200">
              {error}
            </div>
          )}
          <div ref={bottomRef} />
        </div>
      </div>

      {/* Composer */}
      <div className="bg-gradient-to-t from-[var(--app-bg)] via-[var(--app-bg)]/90 to-transparent px-4 sm:px-6 pb-4 pt-3">
        <form onSubmit={handleSubmit} className="glass-floating mx-auto max-w-3xl flex items-end gap-2 rounded-[26px] p-2.5">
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
            className="max-h-36 flex-1 resize-none bg-transparent px-3 py-2 text-sm text-slate-900 dark:text-slate-100 placeholder-slate-400 dark:placeholder-[#6c83a6] outline-none focus-visible:shadow-none"
          />
          {isStreaming ? (
            <button
              type="button"
              onClick={onStopGeneration}
              className="inline-flex h-10 items-center gap-1.5 rounded-2xl bg-rose-500/90 px-4 text-xs font-semibold text-white hover:bg-rose-500 transition"
            >
              <Square className="h-3.5 w-3.5 fill-current" /> Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              className="nexora-btn-primary inline-flex h-10 w-10 items-center justify-center rounded-2xl"
              aria-label="Send message"
            >
              <Send className="h-4 w-4" />
            </button>
          )}
        </form>
        {conversationId && (
          <div className="mx-auto max-w-3xl mt-1.5 px-2 text-[10px] text-slate-400 dark:text-[#6c83a6]">
            Saved in Document Chat History
          </div>
        )}
      </div>
    </div>
  );
}
