import { useCallback, useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { AlertCircle, CheckCircle2, X } from 'lucide-react';
import { api } from './lib/api';
import { useTheme } from './hooks/useTheme';
import { useChatStream } from './hooks/useChatStream';
import { Sidebar } from './components/Sidebar';
import { ChatView } from './components/ChatView';
import { KnowledgeBaseView } from './components/KnowledgeBaseView';
import { TasksView } from './components/TasksView';
import { WeatherView } from './components/WeatherCard';
import { SettingsView } from './components/SettingsView';
import { ConfirmDialog } from './components/ConfirmDialog';
import { DuplicateVersionDialog } from './components/DuplicateVersionDialog';
import { DocumentPreviewModal } from './components/DocumentPreviewModal';

const ALLOWED_EXTENSIONS = ['.pdf', '.docx', '.txt'];
const MAX_UPLOAD_MB = 15;

export default function App() {
  const { theme, toggleTheme } = useTheme();
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [activeTab, setActiveTab] = useState('chat');
  const [searchQuery, setSearchQuery] = useState('');

  const [health, setHealth] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [activeConversationId, setActiveConversationId] = useState(null);
  const [selectedDocId, setSelectedDocId] = useState(null);
  const [selectedVersionId, setSelectedVersionId] = useState('latest');
  const [documents, setDocuments] = useState([]);
  const [useRag, setUseRag] = useState(true);
  const [deleteConvTarget, setDeleteConvTarget] = useState(null);
  const [toast, setToast] = useState(null);

  // Global live processing jobs (persist across tab navigation!)
  const [jobs, setJobs] = useState([]);
  const [decisionJob, setDecisionJob] = useState(null);
  const [previewTarget, setPreviewTarget] = useState(null);
  const eventSourcesRef = useRef({});
  // Preserve real File objects keyed by job ID so Retry genuinely re-uploads after network/404 errors!
  const fileMapRef = useRef({});
  const cancelXhrMapRef = useRef({});

  const showToast = useCallback((type, text) => {
    setToast({ type, text, id: Date.now() });
    setTimeout(() => {
      setToast((prev) => (prev && prev.text === text ? null : prev));
    }, 4500);
  }, []);

  const loadHealth = useCallback(async () => {
    try {
      const data = await api.getHealth();
      setHealth(data);
    } catch {
      setHealth(null);
    }
  }, []);

  const loadConversations = useCallback(
    async (q = searchQuery) => {
      try {
        const list = await api.listConversations(null, q);
        setConversations(list || []);
      } catch {
        // ignore if backend offline
      }
    },
    [searchQuery]
  );

  const loadDocuments = useCallback(async () => {
    try {
      const data = await api.listDocuments();
      setDocuments(data || []);
    } catch {
      // ignore if backend offline
    }
  }, []);

  const upsertJob = useCallback((updated) => {
    if (!updated?.id) return;
    setJobs((prev) => {
      const exists = prev.some((j) => j.id === updated.id);
      if (!exists) return [updated, ...prev];
      return prev.map((j) => (j.id === updated.id ? updated : j));
    });
  }, []);

  const watchJob = useCallback(
    (jobId) => {
      if (eventSourcesRef.current[jobId]) return;
      const close = api.subscribeJobStream(
        jobId,
        (payload) => {
          upsertJob(payload);
          if (payload.status === 'completed') {
            loadDocuments();
            showToast('success', payload.result?.message || `'${payload.filename}' is ready!`);
            delete fileMapRef.current[jobId];
            delete eventSourcesRef.current[jobId];
          } else if (payload.status === 'awaiting_decision') {
            setDecisionJob(payload);
            delete eventSourcesRef.current[jobId];
          } else if (payload.status === 'failed' || payload.status === 'cancelled') {
            if (payload.status === 'failed') {
              showToast('error', payload.error_message || `Failed to process '${payload.filename}'.`);
            }
            delete eventSourcesRef.current[jobId];
          }
        },
        () => {
          delete eventSourcesRef.current[jobId];
        }
      );
      eventSourcesRef.current[jobId] = close;
    },
    [upsertJob, loadDocuments, showToast]
  );

  useEffect(() => {
    loadHealth();
    loadDocuments();
    api
      .listJobs(10)
      .then((list) => {
        const activeList = (list || []).filter((j) =>
          ['uploading', 'processing', 'extracting', 'chunking', 'embedding', 'indexing', 'awaiting_decision'].includes(
            j.status
          )
        );
        if (activeList.length) {
          setJobs(activeList);
          activeList.forEach((j) => {
            if (j.status !== 'awaiting_decision') watchJob(j.id);
          });
        }
      })
      .catch(() => {});

    return () => {
      Object.values(eventSourcesRef.current).forEach((close) => close?.());
      eventSourcesRef.current = {};
    };
  }, [loadHealth, loadDocuments, watchJob]);

  useEffect(() => {
    const timer = setTimeout(() => loadConversations(searchQuery), 180);
    return () => clearTimeout(timer);
  }, [searchQuery, loadConversations]);

  const handleUploadFile = useCallback(
    async (file, replaceJobId = null) => {
      if (!file) return;
      const lower = (file.name || '').toLowerCase();
      const validExt = ALLOWED_EXTENSIONS.some((ext) => lower.endsWith(ext));
      const tempId = replaceJobId || `local-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;

      if (!validExt) {
        const errJob = {
          id: tempId,
          filename: file.name,
          file_size_bytes: file.size,
          status: 'failed',
          stage: 'failed',
          progress_percent: 0,
          error_message: 'Unsupported file type. Please upload a PDF, Word (.docx), or text (.txt) file.',
          stages: [],
          isLocalError: true,
        };
        upsertJob(errJob);
        showToast('error', errJob.error_message);
        return;
      }

      if (file.size <= 0) {
        const errJob = {
          id: tempId,
          filename: file.name,
          file_size_bytes: 0,
          status: 'failed',
          stage: 'failed',
          progress_percent: 0,
          error_message: 'This file is empty. Please choose a valid document.',
          stages: [],
          isLocalError: true,
        };
        upsertJob(errJob);
        return;
      }

      if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
        const errJob = {
          id: tempId,
          filename: file.name,
          file_size_bytes: file.size,
          status: 'failed',
          stage: 'failed',
          progress_percent: 0,
          error_message: `File exceeds the permitted size of ${MAX_UPLOAD_MB} MB.`,
          stages: [],
          isLocalError: true,
        };
        upsertJob(errJob);
        showToast('error', errJob.error_message);
        return;
      }

      // Store real File object for retry
      fileMapRef.current[tempId] = file;
      const cancelRef = { current: null };
      cancelXhrMapRef.current[tempId] = cancelRef;

      upsertJob({
        id: tempId,
        filename: file.name,
        file_size_bytes: file.size,
        file_type: lower.split('.').pop(),
        status: 'uploading',
        stage: 'uploading',
        progress_percent: 1,
        message: 'Uploading file...',
        stages: [],
        isLocalError: false,
      });

      try {
        const res = await api.uploadDocumentAsync(file, {
          onCancelRef: cancelRef,
          onProgress: (pct) => {
            setJobs((prev) =>
              prev.map((j) =>
                j.id === tempId ? { ...j, progress_percent: pct, message: `Uploading file (${pct}%)...` } : j
              )
            );
          },
        });
        delete cancelXhrMapRef.current[tempId];
        if (res?.job) {
          const realJob = { ...res.job, file_size_bytes: file.size };
          // Keep File mapped to real backend job ID too in case ingestion needs re-upload
          fileMapRef.current[realJob.id] = file;
          delete fileMapRef.current[tempId];
          setJobs((prev) => [realJob, ...prev.filter((j) => j.id !== tempId && j.id !== realJob.id)]);
          watchJob(realJob.id);
        }
      } catch (err) {
        delete cancelXhrMapRef.current[tempId];
        if (err.aborted) {
          setJobs((prev) =>
            prev.map((j) =>
              j.id === tempId
                ? { ...j, status: 'cancelled', stage: 'cancelled', message: 'Upload cancelled.', isLocalError: true }
                : j
            )
          );
          return;
        }
        const msg = err.message || 'Upload failed. Please try again.';
        upsertJob({
          id: tempId,
          filename: file.name,
          file_size_bytes: file.size,
          file_type: lower.split('.').pop(),
          status: 'failed',
          stage: 'failed',
          progress_percent: 0,
          error_message: msg,
          stages: [],
          isLocalError: true,
        });
        showToast('error', msg);
      }
    },
    [upsertJob, watchJob, showToast]
  );

  const handleStartOcrRetryJob = useCallback(
    (job) => {
      upsertJob(job);
      watchJob(job.id);
    },
    [upsertJob, watchJob]
  );

  const handleDecideJob = useCallback(
    async (jobId, action, targetDocumentId = null) => {
      setDecisionJob(null);
      try {
        const res = await api.decideJob(jobId, action, targetDocumentId);
        if (res?.job) {
          upsertJob(res.job);
          if (action !== 'cancel') {
            watchJob(res.job.id);
          }
        }
      } catch (err) {
        showToast('error', err.message || 'Could not save your decision.');
      }
    },
    [upsertJob, watchJob, showToast]
  );

  const handleRetryJob = useCallback(
    async (jobId, useOcr = false) => {
      const targetJob = jobs.find((j) => j.id === jobId);
      const preservedFile = fileMapRef.current[jobId];

      // Client-side upload/network/404 error -> ACTUALLY re-upload the preserved File object!
      if (String(jobId).startsWith('local-') || String(jobId).startsWith('err-') || targetJob?.isLocalError) {
        if (preservedFile) {
          await handleUploadFile(preservedFile, jobId);
          return;
        }
        showToast('error', 'Please select the file again to retry uploading.');
        return;
      }

      // Server-side ingestion failure -> retry real backend job ID
      try {
        const res = await api.retryJob(jobId, useOcr);
        if (res?.job) {
          upsertJob(res.job);
          watchJob(res.job.id);
        }
      } catch (err) {
        // Fallback: if backend lost staged file but we still have the File in memory, re-upload cleanly!
        if (preservedFile) {
          await handleUploadFile(preservedFile, jobId);
          return;
        }
        showToast('error', err.message || 'Retry failed. Please re-upload the file.');
      }
    },
    [jobs, handleUploadFile, upsertJob, watchJob, showToast]
  );

  const handleCancelJob = useCallback(
    async (jobId) => {
      // Abort active XHR upload if still transferring
      const xhrCancel = cancelXhrMapRef.current[jobId];
      if (xhrCancel?.current) {
        xhrCancel.current();
        return;
      }
      // Close SSE listener
      if (eventSourcesRef.current[jobId]) {
        eventSourcesRef.current[jobId]();
        delete eventSourcesRef.current[jobId];
      }
      if (String(jobId).startsWith('local-')) {
        setJobs((prev) =>
          prev.map((j) =>
            j.id === jobId ? { ...j, status: 'cancelled', stage: 'cancelled', message: 'Upload cancelled.' } : j
          )
        );
        return;
      }
      try {
        const res = await api.cancelJob(jobId);
        if (res?.job) upsertJob(res.job);
      } catch {
        setJobs((prev) =>
          prev.map((j) =>
            j.id === jobId ? { ...j, status: 'cancelled', stage: 'cancelled', message: 'Upload cancelled.' } : j
          )
        );
      }
    },
    [upsertJob]
  );

  const handleDismissJob = useCallback((jobId) => {
    delete fileMapRef.current[jobId];
    setJobs((prev) => prev.filter((j) => j.id !== jobId));
  }, []);

  const {
    messages,
    isStreaming,
    statusMessage,
    activeTools,
    error,
    sendMessage,
    stopGeneration,
    resetMessages,
  } = useChatStream({
    onConversationUpdated: (convId) => {
      if (convId) setActiveConversationId(convId);
      loadConversations(searchQuery);
    },
  });

  const handleNewChat = () => {
    stopGeneration();
    setActiveConversationId(null);
    resetMessages([]);
    setSelectedDocId(null);
    setSelectedVersionId('latest');
    setActiveTab('chat');
  };

  const handleSelectConversation = async (convId, chatType = 'general') => {
    stopGeneration();
    setActiveTab('chat');
    setActiveConversationId(convId);
    try {
      const detail =
        chatType === 'rag'
          ? await api.getRagConversation(convId)
          : await api.getConversation(convId);
      resetMessages(detail.messages || []);
      const docId =
        detail.selected_document_id ||
        (Array.isArray(detail.document_ids_json) && detail.document_ids_json[0]) ||
        null;
      setSelectedDocId(docId);
      setSelectedVersionId(detail.selected_version_id || 'latest');
    } catch {
      resetMessages([]);
    }
  };

  const handleRenameConversation = async (conv, newTitle) => {
    try {
      await api.renameConversation(conv.id, newTitle);
      loadConversations(searchQuery);
    } catch (err) {
      showToast('error', err.message || 'Could not rename conversation.');
    }
  };

  const handleConfirmDeleteConversation = async () => {
    if (!deleteConvTarget) return;
    const { id } = deleteConvTarget;
    try {
      await api.deleteConversation(id);
      if (activeConversationId === id) {
        setActiveConversationId(null);
        resetMessages([]);
      }
      loadConversations(searchQuery);
    } catch (err) {
      showToast('error', err.message || 'Could not delete conversation.');
    } finally {
      setDeleteConvTarget(null);
    }
  };

  const handleSendUnified = async (text, confirmAction = false) => {
    const isDocSelected = Boolean(selectedDocId);
    const newId = await sendMessage({
      text,
      conversationId: activeConversationId,
      // Explicitly send 'rag' whenever a document is selected so backend enforces mandatory strict RAG
      chatType: isDocSelected ? 'rag' : 'general',
      useRag: isDocSelected ? true : useRag,
      documentIds: isDocSelected ? [selectedDocId] : null,
      selectedDocumentId: isDocSelected ? selectedDocId : null,
      selectedVersionId: isDocSelected ? (selectedVersionId || 'latest') : null,
      confirmAction,
    });
    if (newId && newId !== activeConversationId) {
      setActiveConversationId(newId);
    }
  };

  const handleRegenerate = () => {
    const lastUser = [...messages].reverse().find((m) => m.role === 'user');
    if (!lastUser) return;
    handleSendUnified(lastUser.content, false);
  };

  const handleQuickSelectDocument = (doc, versionId = 'latest') => {
    setSelectedDocId(doc.id);
    setSelectedVersionId(versionId || 'latest');
    setActiveTab('chat');
  };

  const activeJobCount = jobs.filter((j) =>
    ['uploading', 'processing', 'extracting', 'chunking', 'embedding', 'indexing', 'awaiting_decision'].includes(
      j.status
    )
  ).length;

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-gradient-to-br from-slate-50 via-white to-indigo-50/30 dark:from-slate-950 dark:via-slate-950 dark:to-indigo-950/15 text-slate-900 dark:text-slate-100">
      <Sidebar
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        conversations={conversations}
        documents={documents}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        activeConversationId={activeConversationId}
        onSelectConversation={handleSelectConversation}
        onRenameConversation={handleRenameConversation}
        onNewChat={handleNewChat}
        onRequestDeleteConversation={(conv) => setDeleteConvTarget(conv)}
        onQuickSelectDocument={(doc) => handleQuickSelectDocument(doc, 'latest')}
        activeJobCount={activeJobCount}
        theme={theme}
        onToggleTheme={toggleTheme}
        health={health}
      />

      <main className="flex-1 overflow-y-auto relative">
        <AnimatePresence mode="wait">
          <motion.div
            key={activeTab}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.14 }}
            className="h-full"
          >
            {activeTab === 'chat' && (
              <ChatView
                messages={messages}
                isStreaming={isStreaming}
                statusMessage={statusMessage}
                activeTools={activeTools}
                error={error}
                documents={documents}
                selectedDocId={selectedDocId}
                onSelectDocId={setSelectedDocId}
                selectedVersionId={selectedVersionId}
                onSelectVersionId={setSelectedVersionId}
                useRag={useRag}
                onToggleRag={setUseRag}
                onSendMessage={(text) => handleSendUnified(text, false)}
                onStopGeneration={stopGeneration}
                onConfirmAction={(pendingQuery) => handleSendUnified(pendingQuery, true)}
                onRegenerate={handleRegenerate}
                onUploadFile={handleUploadFile}
                activeJobs={jobs}
                onRetryJob={handleRetryJob}
                onCancelJob={handleCancelJob}
                onDismissJob={handleDismissJob}
                onReviewDecision={(j) => setDecisionJob(j)}
                onOpenReference={(target) => setPreviewTarget(target)}
              />
            )}

            {activeTab === 'knowledge' && (
              <KnowledgeBaseView
                documents={documents}
                onDocumentsChanged={loadDocuments}
                onUploadFile={handleUploadFile}
                jobs={jobs}
                onRetryJob={handleRetryJob}
                onCancelJob={handleCancelJob}
                onDismissJob={handleDismissJob}
                onReviewDecision={(j) => setDecisionJob(j)}
                onOpenReference={(target) => setPreviewTarget(target)}
                onAskDocumentInChat={handleQuickSelectDocument}
                onStartOcrRetryJob={handleStartOcrRetryJob}
              />
            )}

            {activeTab === 'tasks' && <TasksView />}

            {activeTab === 'weather' && <WeatherView />}

            {activeTab === 'settings' && (
              <SettingsView
                health={health}
                onRefreshHealth={loadHealth}
                theme={theme}
                onToggleTheme={toggleTheme}
                useRag={useRag}
                onToggleRag={setUseRag}
                documentCount={documents.length}
                onOpenDocuments={() => setActiveTab('knowledge')}
              />
            )}
          </motion.div>
        </AnimatePresence>

        {/* Subtle global toast notification */}
        {toast && (
          <div className="fixed bottom-5 right-5 z-50 max-w-sm animate-fade-in">
            <div
              className={`flex items-start gap-2.5 rounded-2xl border px-4 py-3 text-xs shadow-lg backdrop-blur ${
                toast.type === 'success'
                  ? 'border-emerald-200 dark:border-emerald-800 bg-white/95 dark:bg-slate-900/95 text-emerald-800 dark:text-emerald-200'
                  : 'border-rose-200 dark:border-rose-800 bg-white/95 dark:bg-slate-900/95 text-rose-700 dark:text-rose-300'
              }`}
            >
              {toast.type === 'success' ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5 text-emerald-500" />
              ) : (
                <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-rose-500" />
              )}
              <span className="flex-1 leading-relaxed">{toast.text}</span>
              <button onClick={() => setToast(null)} className="text-slate-400 hover:text-slate-600">
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}
      </main>

      <DuplicateVersionDialog
        job={decisionJob}
        onDecide={handleDecideJob}
        onClose={() => setDecisionJob(null)}
      />

      <DocumentPreviewModal
        target={previewTarget}
        onClose={() => setPreviewTarget(null)}
        onRetryOcr={async (docId, verId) => {
          setPreviewTarget(null);
          try {
            const res = await api.retryVersionOcr(docId, verId);
            if (res?.job) handleStartOcrRetryJob(res.job);
          } catch (err) {
            showToast('error', err.message || 'Could not start scan reader retry.');
          }
        }}
      />

      <ConfirmDialog
        open={Boolean(deleteConvTarget)}
        title="Delete conversation?"
        message={`Permanently delete '${deleteConvTarget?.title}' and all its messages?`}
        confirmLabel="Delete"
        onConfirm={handleConfirmDeleteConversation}
        onCancel={() => setDeleteConvTarget(null)}
      />
    </div>
  );
}
