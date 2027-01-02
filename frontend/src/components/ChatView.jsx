import { useEffect, useId, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowUp,
  Check,
  ChevronDown,
  Cpu,
  FileText,
  Loader2,
  Lock,
  Mic,
  MicOff,
  MoonStar,
  Paperclip,
  RefreshCw,
  Square,
  Sun,
  Sunrise,
  X,
} from 'lucide-react';
import { api } from '../lib/api';
import { useSpeechRecognition } from '../hooks/useSpeechRecognition';
import { MessageBubble } from './MessageBubble';
import { ToolStatusBar } from './ToolStatusBar';
import { UploadProgressCard } from './UploadProgressCard';

function getTimeOfDayGreeting(hour) {
  if (hour >= 5 && hour < 12) {
    return {
      label: 'Good morning',
      Icon: Sunrise,
      iconClass: 'text-amber-500 dark:text-amber-300',
    };
  }
  if (hour >= 12 && hour < 17) {
    return {
      label: 'Good afternoon',
      Icon: Sun,
      iconClass: 'text-teal-600 dark:text-[#01e5d4]',
    };
  }
  return {
    label: 'Good evening',
    Icon: MoonStar,
    iconClass: 'text-indigo-500 dark:text-violet-300',
  };
}

/**
 * Lightweight pure SVG/CSS abstract intelligence orb for the Nexora AI home screen.
 * Respects prefers-reduced-motion and uses zero heavy WebGL/3D rendering.
 */
function NexoraIntelligenceOrb() {
  const uid = useId();
  const coreId = `${uid}-core`;
  const ringAId = `${uid}-ring-a`;
  const ringBId = `${uid}-ring-b`;

  return (
    <div
      className="relative flex h-24 w-24 sm:h-28 sm:w-28 items-center justify-center select-none nexora-orb-float"
      aria-hidden="true"
    >
      {/* Soft ambient aura */}
      <div className="pointer-events-none absolute -inset-6 rounded-full bg-[radial-gradient(circle,rgba(1,229,212,0.20)_0%,rgba(88,134,193,0.14)_45%,rgba(119,77,201,0.10)_68%,transparent_80%)] blur-xl nexora-ambient-pulse" />

      {/* Outer orbital ring */}
      <svg
        viewBox="0 0 120 120"
        className="pointer-events-none absolute inset-0 h-full w-full nexora-ring-spin"
        fill="none"
      >
        <defs>
          <linearGradient id={ringAId} x1="8" y1="104" x2="112" y2="16" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#01e5d4" stopOpacity="0.85" />
            <stop offset="50%" stopColor="#5886c1" stopOpacity="0.45" />
            <stop offset="100%" stopColor="#774dc9" stopOpacity="0.1" />
          </linearGradient>
        </defs>
        <ellipse
          cx="60"
          cy="60"
          rx="52"
          ry="24"
          transform="rotate(-22 60 60)"
          stroke={`url(#${ringAId})`}
          strokeWidth="1.4"
        />
        <circle cx="107" cy="41" r="2.2" fill="#01e5d4" opacity="0.9" />
      </svg>

      {/* Secondary tilted orbital ring */}
      <svg
        viewBox="0 0 120 120"
        className="pointer-events-none absolute inset-0 h-full w-full nexora-ring-spin-reverse"
        fill="none"
      >
        <defs>
          <linearGradient id={ringBId} x1="110" y1="98" x2="14" y2="20" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#774dc9" stopOpacity="0.7" />
            <stop offset="55%" stopColor="#5886c1" stopOpacity="0.35" />
            <stop offset="100%" stopColor="#01e5d4" stopOpacity="0.12" />
          </linearGradient>
        </defs>
        <ellipse
          cx="60"
          cy="60"
          rx="48"
          ry="18"
          transform="rotate(34 60 60)"
          stroke={`url(#${ringBId})`}
          strokeWidth="1.2"
        />
        <circle cx="24" cy="31" r="1.8" fill="#8b5cf6" opacity="0.85" />
      </svg>

      {/* Luminous core sphere */}
      <div className="relative flex h-16 w-16 sm:h-[74px] sm:w-[74px] items-center justify-center rounded-full bg-[#040d27] shadow-[0_18px_40px_-10px_rgba(1,229,212,0.48),0_10px_28px_-10px_rgba(139,92,246,0.48),inset_0_1px_0_rgba(210,240,255,0.2)] overflow-hidden">
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_30%_26%,rgba(1,229,212,0.42),transparent_58%),radial-gradient(circle_at_78%_78%,rgba(119,77,201,0.48),transparent_62%)]" />
        <svg viewBox="0 0 64 64" className="relative h-9 w-9 sm:h-10 sm:w-10" fill="none">
          <defs>
            <linearGradient id={coreId} x1="12" y1="50" x2="52" y2="14" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="#01e5d4" />
              <stop offset="52%" stopColor="#5886c1" />
              <stop offset="100%" stopColor="#a78bfa" />
            </linearGradient>
          </defs>
          <path
            d="M15 47 C16 17 25 14 33 31 C41 48 47 45 50 17"
            stroke={`url(#${coreId})`}
            strokeWidth="5.2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <circle cx="16" cy="42" r="2.2" fill="#01e5d4" />
        </svg>
      </div>
    </div>
  );
}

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
  availableModels = [],
  selectedModelKey = '',
  onSelectModelKey,
  onRefreshModels,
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
  isAdmin = true,
  assignedDoc = null,
  assignedDocs = [],
  greeting = null,
  userName = '',
}) {
  const [input, setInput] = useState('');
  const [versions, setVersions] = useState([]);
  const [draggingFile, setDraggingFile] = useState(false);
  const [currentHour, setCurrentHour] = useState(() => new Date().getHours());
  const [modelMenuOpen, setModelMenuOpen] = useState(false);
  const [refreshingModels, setRefreshingModels] = useState(false);
  const [showUnsupportedVoice, setShowUnsupportedVoice] = useState(false);
  const bottomRef = useRef(null);
  const textareaRef = useRef(null);
  const fileInputRef = useRef(null);
  const modelMenuRef = useRef(null);

  const resizeTextarea = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  };

  const voice = useSpeechRecognition({
    onTranscriptChange: (nextText) => {
      setInput(nextText);
      requestAnimationFrame(resizeTextarea);
    },
  });

  const handleVoiceToggle = () => {
    if (!voice.isSupported) {
      setShowUnsupportedVoice((prev) => !prev);
      return;
    }
    if (voice.isTranscribing) return;
    setShowUnsupportedVoice(false);
    if (voice.isListening) {
      voice.stopListening();
      textareaRef.current?.focus();
    } else {
      voice.startListening(input);
    }
  };

  const isEmptyHome = messages.length === 0 && !isStreaming && !error;

  useEffect(() => {
    if (!isEmptyHome) return undefined;
    setCurrentHour(new Date().getHours());
    const intervalId = setInterval(() => {
      setCurrentHour(new Date().getHours());
    }, 60_000);
    return () => clearInterval(intervalId);
  }, [isEmptyHome]);

  const timeGreeting = getTimeOfDayGreeting(currentHour);
  const TimeGreetingIcon = timeGreeting.Icon;
  const displayName = (userName || '').trim();

  useEffect(() => {
    if (!isEmptyHome) {
      bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, isStreaming, statusMessage, activeJobs.length, isEmptyHome]);

  // Fetch versions whenever selected document changes (admins only)
  useEffect(() => {
    if (!isAdmin || !selectedDocId) {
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
  }, [isAdmin, selectedDocId, documents]);

  const selectedDoc = isAdmin ? documents.find((d) => d.id === selectedDocId) || null : null;
  const activeModel =
    availableModels.find((m) => m.id === selectedModelKey) || availableModels[0] || null;

  useEffect(() => {
    if (!modelMenuOpen) return undefined;
    const handleOutsideClick = (event) => {
      if (modelMenuRef.current && !modelMenuRef.current.contains(event.target)) {
        setModelMenuOpen(false);
      }
    };
    const handleEscape = (event) => {
      if (event.key === 'Escape') setModelMenuOpen(false);
    };
    document.addEventListener('mousedown', handleOutsideClick);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('mousedown', handleOutsideClick);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [modelMenuOpen]);

  const handleRefreshModels = async () => {
    if (!onRefreshModels || refreshingModels) return;
    setRefreshingModels(true);
    try {
      await onRefreshModels();
    } finally {
      setRefreshingModels(false);
    }
  };

  const getModelStatusMeta = (model) => {
    if (!model) {
      return {
        label: 'No model',
        dotClass: 'bg-slate-400',
        textClass: 'text-slate-500 dark:text-slate-400',
      };
    }
    if (model.available) {
      return {
        label: 'Available',
        dotClass: 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.75)]',
        textClass: 'text-emerald-600 dark:text-emerald-300',
      };
    }
    if (model.status === 'not_configured') {
      return {
        label: 'Key required',
        dotClass: 'bg-amber-400',
        textClass: 'text-amber-600 dark:text-amber-300',
      };
    }
    if (model.status === 'auth_error') {
      return {
        label: 'Invalid key',
        dotClass: 'bg-rose-400',
        textClass: 'text-rose-600 dark:text-rose-300',
      };
    }
    if (model.status === 'rate_limited') {
      return {
        label: 'Rate limited',
        dotClass: 'bg-amber-400',
        textClass: 'text-amber-600 dark:text-amber-300',
      };
    }
    return {
      label: 'Unavailable',
      dotClass: 'bg-rose-400',
      textClass: 'text-rose-600 dark:text-rose-300',
    };
  };

  const handleSubmit = (e) => {
    e?.preventDefault();
    if (!input.trim() || isStreaming) return;
    if (voice.isListening) voice.stopListening();
    voice.clearError();
    voice.clearDetectedLanguage();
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

  const visibleJobs = isAdmin ? activeJobs.slice(0, 2) : [];

  const placeholderText = selectedDoc
    ? `Ask about ${selectedDoc.document_name || selectedDoc.filename}...`
    : 'Ask Nexora anything...';

  const renderComposer = (centered = false) => (
    <form
      onSubmit={handleSubmit}
      className="mx-auto w-full max-w-3xl"
    >
      {/* Elevated floating glass input surface — overflow-visible so model popover never clips */}
      <div
        className={`glass-floating relative rounded-[28px] overflow-visible transition-shadow ${
          voice.isListening ? 'nexora-composer-recording' : ''
        }`}
      >
        {/* Active Voice Recording Indicator + Animated Waveform */}
        {voice.isListening && (
          <div
            className="flex flex-wrap items-center justify-between gap-2 px-4 pt-3 pb-1 text-[11px]"
            role="status"
            aria-live="polite"
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="h-2 w-2 shrink-0 rounded-full bg-[#01e5d4] shadow-[0_0_10px_rgba(1,229,212,0.85)] animate-pulse" />
              <span className="font-semibold text-teal-700 dark:text-[#5eead4]">
                Listening · Auto-detect
              </span>
              <span className="inline-flex items-center gap-[3px] h-4" aria-hidden="true">
                {[0, 0.14, 0.28, 0.42, 0.22].map((delay, idx) => (
                  <span
                    key={idx}
                    className="nexora-waveform-bar"
                    style={{ animationDelay: `${delay}s` }}
                  />
                ))}
              </span>
            </div>

            <button
              type="button"
              onClick={handleVoiceToggle}
              className="inline-flex h-7 items-center gap-1.5 rounded-full bg-rose-500/16 px-3 text-[11px] font-semibold text-rose-700 dark:text-rose-200 hover:bg-rose-500/25 transition"
              aria-label="Stop listening"
            >
              <Square className="h-2.5 w-2.5 fill-current" />
              Stop
            </button>
          </div>
        )}

        {/* Transcribing & Auto-Detecting Spoken Language */}
        {voice.isTranscribing && (
          <div
            className="flex items-center gap-2 px-4 pt-3 pb-1 text-[11px] text-teal-700 dark:text-[#5eead4]"
            role="status"
            aria-live="polite"
          >
            <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
            <span className="font-medium">Detecting language &amp; transcribing…</span>
          </div>
        )}

        {/* Read-only Detected Language Confirmation */}
        {!voice.isListening && !voice.isTranscribing && voice.detectedLanguage && (
          <div
            className="flex items-center justify-between gap-2 px-4 pt-2.5 pb-0.5 text-[11px]"
            role="status"
            aria-live="polite"
          >
            <span className="inline-flex items-center gap-1.5 rounded-full bg-teal-500/12 px-2.5 py-0.5 font-medium text-teal-700 dark:text-[#5eead4]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#01e5d4]" aria-hidden="true" />
              Detected language: {voice.detectedLanguage}
            </span>
            <button
              type="button"
              onClick={voice.clearDetectedLanguage}
              className="rounded-full p-0.5 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition"
              aria-label="Dismiss detected language notice"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        )}

        {/* Voice Error or Unsupported Browser Notice */}
        {(voice.error || showUnsupportedVoice) && (
          <div
            className="mx-3.5 mt-3 flex items-start gap-2 rounded-2xl bg-amber-500/12 px-3.5 py-2 text-[11px] text-amber-800 dark:text-amber-200"
            role="alert"
          >
            <AlertCircle className="h-3.5 w-3.5 shrink-0 mt-0.5 text-amber-600 dark:text-amber-300" />
            <span className="flex-1 leading-snug">
              {voice.error || 'Voice input is not supported in this browser. Try Chrome, Edge, or Safari.'}
            </span>
            <button
              type="button"
              onClick={() => {
                voice.clearError();
                setShowUnsupportedVoice(false);
              }}
              className="rounded-full p-0.5 hover:bg-amber-500/20 transition"
              aria-label="Dismiss voice notice"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        )}

        <div className="flex items-end gap-1.5 px-3.5 pt-3.5 pb-2.5 sm:px-4 sm:pt-4">
          {isAdmin && (
            <>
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
                className="glass-icon-btn inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl text-slate-500 dark:text-[#8ea9d0] hover:text-teal-700 dark:hover:text-[#01e5d4]"
                title="Attach document (PDF, DOCX, TXT)"
                aria-label="Attach document"
              >
                <Paperclip className="h-[18px] w-[18px]" />
              </button>
            </>
          )}

          <button
            type="button"
            onClick={handleVoiceToggle}
            disabled={voice.isTranscribing}
            aria-pressed={voice.isListening}
            aria-label={
              !voice.isSupported
                ? 'Voice input unavailable in this browser'
                : voice.isTranscribing
                  ? 'Transcribing voice input'
                  : voice.isListening
                    ? 'Stop voice recording'
                    : 'Start voice input (automatic language detection)'
            }
            title={
              !voice.isSupported
                ? 'Voice input is not supported in this browser (try Chrome, Edge, Firefox, or Safari)'
                : voice.isTranscribing
                  ? 'Detecting language and transcribing...'
                  : voice.isListening
                    ? 'Stop recording'
                    : 'Speak to type (auto-detects English, Tamil, Hindi & more)'
            }
            className={`inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl transition ${
              !voice.isSupported
                ? 'glass-icon-btn text-slate-400/70 dark:text-[#5b7194] hover:text-amber-500'
                : voice.isTranscribing
                  ? 'glass-icon-btn text-teal-600 dark:text-[#01e5d4] cursor-wait opacity-85'
                  : voice.isListening
                    ? 'nexora-mic-active'
                    : 'glass-icon-btn text-slate-500 dark:text-[#8ea9d0] hover:text-teal-700 dark:hover:text-[#01e5d4]'
            }`}
          >
            {!voice.isSupported ? (
              <MicOff className="h-[18px] w-[18px]" />
            ) : voice.isTranscribing ? (
              <Loader2 className="h-[18px] w-[18px] animate-spin" />
            ) : (
              <Mic className="h-[18px] w-[18px]" />
            )}
          </button>

          <textarea
            ref={textareaRef}
            rows={1}
            value={input}
            onChange={handleTextareaChange}
            onKeyDown={handleKeyDown}
            placeholder={voice.isListening ? 'Speak now…' : placeholderText}
            aria-label="Ask Nexora anything"
            className={`max-h-40 flex-1 resize-none bg-transparent px-1.5 py-2.5 text-[15px] leading-relaxed text-slate-900 dark:text-slate-100 placeholder-slate-400 dark:placeholder-[#6c83a6] outline-none focus-visible:shadow-none ${
              !input ? 'truncate overflow-hidden' : ''
            }`}
          />

          {isStreaming ? (
            <button
              type="button"
              onClick={onStopGeneration}
              className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-2xl bg-rose-500/90 px-4 text-xs font-semibold text-white shadow-[0_10px_24px_-8px_rgba(244,63,94,0.55)] hover:bg-rose-500 transition"
              title="Stop generation"
              aria-label="Stop generation"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              className="nexora-btn-primary inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl"
              title="Send message"
              aria-label="Send message"
            >
              <ArrowUp className="h-[18px] w-[18px] stroke-[2.5]" />
            </button>
          )}
        </div>

        {/* Aligned single-row inline context / model selector bar */}
        <div className="glass-separator-top flex flex-wrap sm:flex-nowrap items-center justify-between gap-2 px-3.5 py-2.5 text-[11px] sm:px-4">
          <div className="flex flex-wrap sm:flex-nowrap items-center gap-2 min-w-0">
            {isAdmin ? (
              <>
                <label className="glass-pill inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 text-slate-600 dark:text-[#b4c5e0] cursor-pointer">
                  <FileText className="h-3.5 w-3.5 shrink-0 text-teal-600 dark:text-[#01e5d4]" />
                  <select
                    value={selectedDocId || ''}
                    onChange={(e) => {
                      const val = e.target.value || null;
                      onSelectDocId?.(val);
                      onSelectVersionId?.('latest');
                    }}
                    aria-label="Select document scope"
                    className="bg-transparent font-medium text-slate-700 dark:text-slate-100 outline-none focus-visible:shadow-none max-w-[140px] sm:max-w-[175px] truncate cursor-pointer"
                  >
                    <option value="">All Docs ({documents.length})</option>
                    {documents.map((doc) => (
                      <option key={doc.id} value={doc.id}>
                        {doc.document_name || doc.filename}
                      </option>
                    ))}
                  </select>
                </label>

                {selectedDoc && (
                  <div className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full bg-indigo-500/14 px-2.5 shadow-[inset_0_1px_0_rgba(165,180,252,0.18)]">
                    <select
                      value={selectedVersionId || 'latest'}
                      onChange={(e) => onSelectVersionId?.(e.target.value)}
                      aria-label="Select document version"
                      className="bg-transparent font-semibold text-indigo-800 dark:text-indigo-200 outline-none focus-visible:shadow-none cursor-pointer"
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
                      className="rounded-full p-0.5 text-indigo-500 hover:bg-indigo-500/15 hover:text-indigo-700 dark:hover:text-indigo-200 transition"
                      title="Clear document selection"
                      aria-label="Clear document selection"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                )}
              </>
            ) : (
              <div
                className="glass-pill inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 text-slate-600 dark:text-[#b4c5e0]"
                title="Assigned by your organization administrator"
              >
                <Lock className="h-3.5 w-3.5 shrink-0 text-teal-600 dark:text-[#01e5d4]" />
                {assignedDocs.length > 1 ? (
                  <select
                    value={selectedDocId || ''}
                    onChange={(e) => {
                      onSelectDocId?.(e.target.value || null);
                      onSelectVersionId?.('latest');
                    }}
                    aria-label="Select assigned document scope"
                    className="bg-transparent font-medium text-slate-700 dark:text-slate-100 outline-none focus-visible:shadow-none max-w-[150px] sm:max-w-[185px] truncate cursor-pointer"
                  >
                    <option value="">Assigned ({assignedDocs.length})</option>
                    {assignedDocs.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.filename}
                      </option>
                    ))}
                  </select>
                ) : (
                  <span className="font-medium truncate max-w-[160px] sm:max-w-[200px]">
                    {assignedDoc ? assignedDoc.filename : 'No document assigned'}
                  </span>
                )}
              </div>
            )}
          </div>

          <div className="flex flex-wrap sm:flex-nowrap items-center gap-2 shrink-0">
            {availableModels.length > 0 && (() => {
              const activeStatus = getModelStatusMeta(activeModel);
              return (
                <div ref={modelMenuRef} className="relative">
                  <button
                    type="button"
                    onClick={() => {
                      const nextOpen = !modelMenuOpen;
                      setModelMenuOpen(nextOpen);
                      if (nextOpen) handleRefreshModels();
                    }}
                    aria-haspopup="listbox"
                    aria-expanded={modelMenuOpen}
                    aria-label="Select AI model"
                    title={
                      activeModel
                        ? `${activeModel.provider_label} · ${activeModel.display_name} (${activeModel.model_id}) · ${activeModel.inference.toUpperCase()} · ${activeModel.available ? 'Available' : activeModel.error || activeStatus.label}`
                        : 'Select AI model'
                    }
                    className="glass-pill inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 text-slate-700 dark:text-slate-100 whitespace-nowrap"
                  >
                    <span
                      className={`h-1.5 w-1.5 shrink-0 rounded-full ${activeStatus.dotClass}`}
                      aria-hidden="true"
                    />
                    <Cpu className="h-3.5 w-3.5 shrink-0 text-teal-600 dark:text-[#01e5d4]" />
                    <span className="font-medium max-w-[165px] sm:max-w-[190px] truncate">
                      {activeModel
                        ? `${activeModel.provider_label} · ${activeModel.display_name}`
                        : 'Select model'}
                    </span>
                    <ChevronDown
                      className={`h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform duration-150 ${
                        modelMenuOpen ? 'rotate-180' : ''
                      }`}
                    />
                  </button>

                  {modelMenuOpen && (
                    <div
                      role="listbox"
                      aria-label="Available AI models"
                      className={`glass-dropdown absolute right-0 z-50 w-[300px] sm:w-[320px] rounded-2xl p-2 text-left animate-scale-in bg-white/[0.97] dark:bg-[#071330]/[0.96] ${
                        centered ? 'top-full mt-2 origin-top-right' : 'bottom-full mb-2 origin-bottom-right'
                      }`}
                    >
                      <div className="flex items-center justify-between px-2.5 pt-1 pb-1.5">
                        <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500 dark:text-[#8ea9d0]">
                          AI Models
                        </span>
                        <button
                          type="button"
                          onClick={handleRefreshModels}
                          disabled={refreshingModels}
                          className="glass-icon-btn inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[10px] font-medium text-slate-500 dark:text-[#8ea9d0]"
                          title="Refresh model availability"
                        >
                          <RefreshCw
                            className={`h-3 w-3 ${refreshingModels ? 'animate-spin' : ''}`}
                          />
                          <span>{refreshingModels ? 'Checking' : 'Refresh'}</span>
                        </button>
                      </div>

                      <div className="space-y-1">
                        {availableModels.map((m) => {
                          const statusMeta = getModelStatusMeta(m);
                          const isSelected = m.id === selectedModelKey;
                          return (
                            <button
                              key={m.id}
                              type="button"
                              role="option"
                              aria-selected={isSelected}
                              disabled={!m.available}
                              onClick={() => {
                                if (!m.available) return;
                                onSelectModelKey?.(m.id);
                                setModelMenuOpen(false);
                              }}
                              className={`w-full rounded-xl px-2.5 py-2 text-left transition ${
                                isSelected
                                  ? 'glass-conv-item-active text-slate-900 dark:text-white'
                                  : m.available
                                    ? 'glass-conv-item text-slate-700 dark:text-slate-100 cursor-pointer'
                                    : 'opacity-65 cursor-not-allowed text-slate-500 dark:text-slate-400'
                              }`}
                            >
                              <div className="flex items-center justify-between gap-2">
                                <div className="flex items-center gap-2 min-w-0">
                                  <span
                                    className={`h-2 w-2 shrink-0 rounded-full ${statusMeta.dotClass}`}
                                    aria-hidden="true"
                                  />
                                  <span className="text-[12px] font-semibold truncate">
                                    {m.provider_label} · {m.display_name}
                                  </span>
                                </div>
                                <div className="flex items-center gap-1.5 shrink-0">
                                  <span
                                    className={`rounded-full px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider ${
                                      m.inference === 'cloud'
                                        ? 'bg-sky-500/15 text-sky-700 dark:text-sky-300'
                                        : 'bg-teal-500/15 text-teal-700 dark:text-[#01e5d4]'
                                    }`}
                                  >
                                    {m.inference}
                                  </span>
                                  {isSelected && (
                                    <Check className="h-3.5 w-3.5 text-teal-600 dark:text-[#01e5d4]" />
                                  )}
                                </div>
                              </div>

                              <div className="mt-1 flex items-center justify-between gap-2 pl-4 text-[10px]">
                                <span className="font-mono text-slate-500 dark:text-[#7f98bc] truncate">
                                  {m.model_id}
                                </span>
                                <span className={`font-medium shrink-0 ${statusMeta.textClass}`}>
                                  {statusMeta.label}
                                </span>
                              </div>

                              {!m.available && m.error && (
                                <p className="mt-1 pl-4 text-[10px] leading-snug text-amber-700/90 dark:text-amber-300/90">
                                  {m.error}
                                </p>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              );
            })()}
          </div>
        </div>
      </div>
    </form>
  );

  return (
    <div
      className="relative flex h-full flex-col overflow-hidden"
      onDragOver={(e) => {
        if (!isAdmin) return;
        e.preventDefault();
        setDraggingFile(true);
      }}
      onDragLeave={(e) => {
        if (!isAdmin) return;
        if (e.currentTarget === e.target) setDraggingFile(false);
      }}
      onDrop={(e) => {
        if (!isAdmin) return;
        e.preventDefault();
        setDraggingFile(false);
        const file = e.dataTransfer.files?.[0];
        if (file) onUploadFile?.(file);
      }}
    >
      {/* Subtle ambient background accents for empty home state */}
      {isEmptyHome && (
        <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden="true">
          <div className="absolute -top-32 left-1/2 -translate-x-1/2 h-[420px] w-[720px] rounded-full bg-[radial-gradient(ellipse_at_center,rgba(1,229,212,0.09)_0%,rgba(88,134,193,0.06)_45%,transparent_72%)] blur-3xl dark:bg-[radial-gradient(ellipse_at_center,rgba(1,229,212,0.12)_0%,rgba(119,77,201,0.10)_48%,transparent_72%)]" />
          <div className="absolute bottom-[-160px] right-[-100px] h-[380px] w-[380px] rounded-full bg-[radial-gradient(circle,rgba(119,77,201,0.07)_0%,transparent_70%)] blur-3xl dark:bg-[radial-gradient(circle,rgba(119,77,201,0.12)_0%,transparent_70%)]" />
        </div>
      )}

      {draggingFile && (
        <div className="pointer-events-none fixed inset-0 z-40 flex items-center justify-center bg-[#02081a]/55 backdrop-blur-sm">
          <div className="glass-modal rounded-3xl px-10 py-8 text-center shadow-nexora-cyan">
            <Paperclip className="mx-auto h-8 w-8 text-teal-600 dark:text-[#01e5d4]" />
            <div className="mt-3 text-base font-bold text-slate-900 dark:text-white">Drop file to upload</div>
            <div className="mt-1 text-xs text-slate-500 dark:text-[#9cb2d3]">PDF, Word (.docx), or text (.txt)</div>
          </div>
        </div>
      )}

      {isEmptyHome ? (
        /* Minimal, Premium Centered Home Dashboard */
        <div className="relative flex flex-1 flex-col items-center justify-center overflow-y-auto px-4 sm:px-8 py-8">
          {visibleJobs.length > 0 && (
            <div className="absolute top-4 left-4 right-4 mx-auto max-w-2xl space-y-2">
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

          <div className="flex w-full max-w-3xl flex-col items-center text-center">
            <div className="nexora-greeting-enter" style={{ animationDelay: '0ms' }}>
              <NexoraIntelligenceOrb />
            </div>

            <div
              className="mt-6 glass-pill inline-flex items-center gap-1.5 rounded-full px-3.5 py-1 text-[11px] sm:text-xs font-medium tracking-wide text-slate-600 dark:text-[#b8d0ee] nexora-greeting-enter"
              style={{ animationDelay: '40ms' }}
            >
              <TimeGreetingIcon className={`h-3.5 w-3.5 shrink-0 ${timeGreeting.iconClass}`} aria-hidden="true" />
              <span>{timeGreeting.label}</span>
            </div>

            <h1
              className="mt-4 max-w-2xl text-balance break-words text-[28px] sm:text-[38px] md:text-[42px] font-semibold leading-[1.15] tracking-[-0.025em] text-[#0b1633] dark:text-white nexora-greeting-enter"
              style={{ animationDelay: '80ms' }}
            >
              Hey{' '}
              <span className="nexora-gradient-text font-bold">
                {displayName || 'there'}
              </span>
              !{' '}
              <span className="nexora-wave" role="img" aria-hidden="true">
                👋
              </span>
            </h1>

            <p
              className="mt-2.5 max-w-xl text-[15px] sm:text-[17px] font-normal leading-relaxed text-slate-600 dark:text-[#a8c0e0] nexora-greeting-enter"
              style={{ animationDelay: '120ms' }}
            >
              What can I help you with today?
            </p>

            <div
              className="relative z-30 mt-8 sm:mt-9 w-full nexora-greeting-enter"
              style={{ animationDelay: '160ms' }}
            >
              {renderComposer(true)}
            </div>

            <p
              className={`relative z-0 mt-6 text-[10px] sm:text-[11px] font-medium tracking-[0.2em] uppercase text-slate-500/90 dark:text-[#7d98bf] transition-opacity duration-150 nexora-greeting-enter ${
                modelMenuOpen ? 'opacity-0' : ''
              }`}
              style={{ animationDelay: '200ms' }}
            >
              ONE AI. ENDLESS POSSIBILITIES.
            </p>
          </div>
        </div>
      ) : (
        /* Active Conversation Layout */
        <>
          <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-6">
            <div className="mx-auto max-w-3xl space-y-5">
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

              {messages.map((msg, idx) => (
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
              ))}

              {isStreaming && (statusMessage || activeTools.length > 0) && (
                <div className="flex flex-wrap items-center gap-2 pl-11 text-xs text-slate-500 dark:text-slate-400 animate-fade-in">
                  {activeTools.length > 0 && <ToolStatusBar tools={activeTools} compact />}
                  {statusMessage && <span>{statusMessage}</span>}
                </div>
              )}

              {error && (
                <div className="glass-alert-error flex items-start gap-2.5 rounded-2xl px-4 py-3 text-xs text-rose-700 dark:text-rose-200">
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-rose-500 dark:text-rose-400" />
                  <span>{error}</span>
                </div>
              )}

              <div ref={bottomRef} />
            </div>
          </div>

          <div className="bg-gradient-to-t from-[var(--app-bg)] via-[var(--app-bg)]/90 to-transparent px-4 sm:px-6 pb-4 pt-3">
            {renderComposer(false)}
          </div>
        </>
      )}
    </div>
  );
}
