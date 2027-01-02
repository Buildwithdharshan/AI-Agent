import { useCallback, useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { AlertCircle, CheckCircle2, Menu, X } from 'lucide-react';
import { abortAllPendingApiRequests, api } from './lib/api';
import { getActiveUserId, getSessionEpoch, saasApi } from './lib/saasApi';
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
import { LandingPage } from './components/LandingPage';
import { AuthPage } from './components/AuthPage';
import { OrgAdminView } from './components/OrgAdminView';
import { ForcePasswordChangeScreen } from './components/ForcePasswordChangeScreen';
import { ProfileModal } from './components/ProfileModal';
import { useAuth } from './context/AuthContext';
import { getUploadConfig, uploadFileResumable } from './lib/chunkUploader';

const ALLOWED_EXTENSIONS = ['.pdf', '.docx', '.txt'];

export default function App() {
  const {
    user,
    isAuthenticated,
    loading: authLoading,
    orgVersion,
    isAdmin,
    activeOrg,
    activeOrgId,
    registerSessionCleanup,
  } = useAuth();
  const [assignedDoc, setAssignedDoc] = useState(null);
  const [assignedDocs, setAssignedDocs] = useState([]);
  const [greeting, setGreeting] = useState(null);
  const [greetingUserName, setGreetingUserName] = useState(null);
  const [profileOpen, setProfileOpen] = useState(false);
  const [uploadConfig, setUploadConfig] = useState({ max_file_size_mb: 500, chunk_size_mb: 5 });
  const { theme, toggleTheme } = useTheme();
  const [showLanding, setShowLanding] = useState(() => {
    try {
      return sessionStorage.getItem('nexora_entered_app') !== 'true';
    } catch {
      return true;
    }
  });
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [activeTab, setActiveTab] = useState('chat');
  const [searchQuery, setSearchQuery] = useState('');

  const [health, setHealth] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [activeConversationId, setActiveConversationId] = useState(null);
  const [selectedDocId, setSelectedDocId] = useState(null);
  const [selectedVersionId, setSelectedVersionId] = useState('latest');
  const [documents, setDocuments] = useState([]);
  const [availableModels, setAvailableModels] = useState([]);
  const [selectedModelKey, setSelectedModelKey] = useState('');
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
      if (!isAuthenticated || !user?.id) {
        setConversations([]);
        return;
      }
      const epochAtStart = getSessionEpoch();
      const userIdAtStart = user.id;
      try {
        const list = await api.listConversations(null, q);
        if (getSessionEpoch() !== epochAtStart || getActiveUserId() !== userIdAtStart) return;
        setConversations(list || []);
      } catch {
        // ignore if aborted or backend offline
      }
    },
    [searchQuery, isAuthenticated, user?.id]
  );

  const loadDocuments = useCallback(async () => {
    if (!isAuthenticated || !user?.id) {
      setDocuments([]);
      return;
    }
    const epochAtStart = getSessionEpoch();
    const userIdAtStart = user.id;
    try {
      const data = await api.listDocuments();
      if (getSessionEpoch() !== epochAtStart || getActiveUserId() !== userIdAtStart) return;
      setDocuments(data || []);
    } catch {
      // ignore if aborted or backend offline
    }
  }, [isAuthenticated, user?.id]);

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
    return () => {
      Object.values(eventSourcesRef.current).forEach((close) => close?.());
      eventSourcesRef.current = {};
    };
  }, [loadHealth]);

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

  // Centralized logout / user-switch / org-switch cleanup:
  // cancels all in-flight API requests, SSE streams, XHR uploads, and wipes all user-scoped state.
  const clearAllWorkspaceState = useCallback(
    (reason = 'logout') => {
      abortAllPendingApiRequests();
      stopGeneration();
      resetMessages([]);

      Object.values(eventSourcesRef.current).forEach((close) => close?.());
      eventSourcesRef.current = {};
      Object.values(cancelXhrMapRef.current).forEach((ref) => {
        try {
          ref?.current?.();
        } catch {
          // ignore
        }
      });
      cancelXhrMapRef.current = {};
      fileMapRef.current = {};

      setConversations([]);
      setActiveConversationId(null);
      setDocuments([]);
      setAssignedDoc(null);
      setGreeting(null);
      setGreetingUserName(null);
      setSelectedDocId(null);
      setSelectedVersionId('latest');
      setSearchQuery('');
      setJobs([]);
      setDecisionJob(null);
      setPreviewTarget(null);
      setDeleteConvTarget(null);
      setToast(null);
      setProfileOpen(false);
      if (reason !== 'org_switch') {
        setActiveTab('chat');
      }
    },
    [stopGeneration, resetMessages]
  );

  useEffect(() => {
    return registerSessionCleanup(clearAllWorkspaceState);
  }, [registerSessionCleanup, clearAllWorkspaceState]);

  const prevUserIdRef = useRef(user?.id || null);
  useEffect(() => {
    const prevUserId = prevUserIdRef.current;
    const currUserId = user?.id || null;
    if (prevUserId !== currUserId) {
      prevUserIdRef.current = currUserId;
      clearAllWorkspaceState(currUserId ? 'user_switch' : 'logout');
    }

    if (!isAuthenticated || !currUserId) {
      return;
    }

    const epochAtStart = getSessionEpoch();
    loadHealth();
    loadDocuments();
    loadConversations('');

    if (isAdmin) {
      api
        .listJobs(10)
        .then((list) => {
          if (getSessionEpoch() !== epochAtStart || getActiveUserId() !== currUserId) return;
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
    }

    if (!isAdmin && activeOrgId) {
      saasApi
        .getMyAssignment(activeOrgId)
        .then((res) => {
          if (getSessionEpoch() !== epochAtStart || getActiveUserId() !== currUserId) return;
          const list = Array.isArray(res?.documents)
            ? res.documents
            : res?.document
              ? [res.document]
              : [];
          setAssignedDocs(list);
          setAssignedDoc(list[0] || null);
          const validIds = new Set(list.map((d) => d.id));
          setSelectedDocId((prev) => (prev && validIds.has(prev) ? prev : null));
        })
        .catch(() => {
          if (getSessionEpoch() !== epochAtStart || getActiveUserId() !== currUserId) return;
          setAssignedDocs([]);
          setAssignedDoc(null);
          setSelectedDocId(null);
        });
    } else {
      setAssignedDocs([]);
      setAssignedDoc(null);
    }
  }, [
    isAuthenticated,
    user?.id,
    isAdmin,
    activeOrgId,
    orgVersion,
    clearAllWorkspaceState,
    loadHealth,
    loadDocuments,
    loadConversations,
    watchJob,
  ]);

  useEffect(() => {
    const timer = setTimeout(() => {
      if (isAuthenticated) loadConversations(searchQuery);
    }, 180);
    return () => clearTimeout(timer);
  }, [searchQuery, isAuthenticated, loadConversations]);

  useEffect(() => {
    if (!isAuthenticated || !user?.id) {
      setGreeting(null);
      setGreetingUserName(null);
      return;
    }
    const epochAtStart = getSessionEpoch();
    const localHour = new Date().getHours();
    api
      .getGreeting(localHour)
      .then((res) => {
        if (getSessionEpoch() === epochAtStart) {
          if (res?.greeting) setGreeting(res.greeting);
          setGreetingUserName(res?.user_display_name || null);
        }
      })
      .catch(() => {});
  }, [
    isAuthenticated,
    user?.id,
    user?.display_name,
    user?.first_name,
    user?.full_name,
    activeOrgId,
    activeOrg?.display_name,
    activeOrg?.name,
    orgVersion,
  ]);

  const loadChatModels = useCallback(async () => {
    if (!isAuthenticated) return;
    try {
      const list = await api.listChatModels();
      if (Array.isArray(list)) {
        setAvailableModels(list);
        setSelectedModelKey((prev) => {
          // Never silently switch away from a model the user explicitly selected
          // (even if a refresh reports it temporarily unavailable).
          if (prev && list.some((m) => m.id === prev)) return prev;
          const firstAvail = list.find((m) => m.available) || list[0];
          return firstAvail ? firstAvail.id : '';
        });
      }
    } catch {
      // ignore if offline
    }
  }, [isAuthenticated]);

  useEffect(() => {
    loadChatModels();
  }, [loadChatModels]);

  useEffect(() => {
    getUploadConfig()
      .then((cfg) => {
        if (cfg?.max_file_size_mb) setUploadConfig(cfg);
      })
      .catch(() => {});
  }, []);

  const handleUploadFile = useCallback(
    async (file, replaceJobId = null) => {
      if (!file) return;
      if (!isAdmin) {
        showToast('error', 'Only organization administrators can upload documents.');
        return;
      }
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

      // Preserve real File object for retry / resume
      fileMapRef.current[tempId] = file;
      const cancelRef = { current: null };
      cancelXhrMapRef.current[tempId] = cancelRef;

      upsertJob({
        id: tempId,
        filename: file.name,
        file_size_bytes: file.size,
        file_type: lower.split('.').pop(),
        status: 'uploading',
        stage: 'preparing',
        progress_percent: 1,
        message: 'Preparing file for resumable upload...',
        stages: [],
        isLocalError: false,
      });

      try {
        const res = await uploadFileResumable(file, {
          onCancelRef: cancelRef,
          onProgress: ({ stage, percent, bytesUploaded, message }) => {
            setJobs((prev) =>
              prev.map((j) =>
                j.id === tempId
                  ? { ...j, stage, progress_percent: percent, bytes_uploaded: bytesUploaded, message }
                  : j
              )
            );
          },
        });
        delete cancelXhrMapRef.current[tempId];
        if (res?.job) {
          const realJob = { ...res.job, file_size_bytes: file.size };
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
    [isAdmin, upsertJob, watchJob, showToast]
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
    [isAdmin, upsertJob, watchJob, showToast]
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
    const epochAtStart = getSessionEpoch();
    const userIdAtStart = user?.id;
    try {
      const detail =
        chatType === 'rag'
          ? await api.getRagConversation(convId)
          : await api.getConversation(convId);
      if (getSessionEpoch() !== epochAtStart || getActiveUserId() !== userIdAtStart) return;
      resetMessages(detail.messages || []);
      const docId =
        detail.selected_document_id ||
        (Array.isArray(detail.document_ids_json) && detail.document_ids_json[0]) ||
        null;
      setSelectedDocId(docId);
      setSelectedVersionId(detail.selected_version_id || 'latest');
    } catch {
      if (getSessionEpoch() !== epochAtStart || getActiveUserId() !== userIdAtStart) return;
      resetMessages([]);
      setActiveConversationId(null);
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
    const epochAtStart = getSessionEpoch();
    const userIdAtStart = user?.id;
    const chosenModel = availableModels.find((m) => m.id === selectedModelKey) || null;
    const keySep = selectedModelKey ? selectedModelKey.indexOf(':') : -1;
    const fallbackProvider = keySep > 0 ? selectedModelKey.slice(0, keySep) : null;
    const fallbackModelId = keySep > 0 ? selectedModelKey.slice(keySep + 1) : null;
    const newId = await sendMessage({
      text,
      conversationId: activeConversationId,
      // Independent per-message classification: Auto RAG stays enabled internally; never force sticky RAG.
      chatType: 'general',
      useRag: true,
      documentIds: isDocSelected ? [selectedDocId] : null,
      selectedDocumentId: isDocSelected ? selectedDocId : null,
      selectedVersionId: isDocSelected ? (selectedVersionId || 'latest') : null,
      confirmAction,
      provider: chosenModel?.provider || fallbackProvider || null,
      model: chosenModel?.model_id || fallbackModelId || null,
    });
    if (getSessionEpoch() !== epochAtStart || getActiveUserId() !== userIdAtStart) return;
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

  const handleEnterApp = () => {
    try {
      sessionStorage.setItem('nexora_entered_app', 'true');
    } catch {
      // ignore storage errors
    }
    setShowLanding(false);
  };

  if (showLanding) {
    return (
      <LandingPage
        isAuthenticated={isAuthenticated}
        onLaunch={handleEnterApp}
      />
    );
  }

  if (authLoading) {
    return (
      <div className="flex h-screen w-screen items-center justify-center app-shell-bg text-[#01e5d4] text-sm font-medium">
        <div className="glass-card rounded-2xl px-6 py-4 flex items-center gap-3">
          <span className="h-2.5 w-2.5 rounded-full bg-[#01e5d4] animate-pulse-soft shadow-nexora-cyan" />
          <span>Loading Nexora AI workspace...</span>
        </div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return (
      <AuthPage
        onBackToLanding={() => setShowLanding(true)}
        onAuthenticated={() => setActiveTab('chat')}
      />
    );
  }

  if (user?.must_change_password) {
    return <ForcePasswordChangeScreen />;
  }

  const sessionKey = `${user?.id || 'anon'}:${activeOrgId || 'none'}:${orgVersion}`;

  return (
    <div key={sessionKey} className="relative flex h-screen w-screen overflow-hidden app-shell-bg text-slate-900 dark:text-slate-100">
      {/* Subtle ambient background glow orbs */}
      <div className="pointer-events-none fixed inset-0 overflow-hidden" aria-hidden="true">
        <div className="absolute -top-40 left-[12%] h-[460px] w-[560px] rounded-full bg-[radial-gradient(circle,rgba(1,229,212,0.085)_0%,transparent_70%)] blur-3xl dark:bg-[radial-gradient(circle,rgba(1,229,212,0.10)_0%,transparent_70%)]" />
        <div className="absolute top-[18%] -right-32 h-[500px] w-[520px] rounded-full bg-[radial-gradient(circle,rgba(139,92,246,0.08)_0%,transparent_70%)] blur-3xl dark:bg-[radial-gradient(circle,rgba(139,92,246,0.12)_0%,transparent_70%)]" />
        <div className="absolute -bottom-44 left-[38%] h-[420px] w-[620px] rounded-full bg-[radial-gradient(circle,rgba(56,189,248,0.06)_0%,transparent_70%)] blur-3xl dark:bg-[radial-gradient(circle,rgba(14,116,144,0.14)_0%,transparent_70%)]" />
      </div>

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
        onOpenLanding={() => setShowLanding(true)}
        onOpenProfile={() => setProfileOpen(true)}
        onOrgSwitched={() => {
          stopGeneration();
          setActiveConversationId(null);
          resetMessages([]);
          setSelectedDocId(null);
          setSelectedVersionId('latest');
          setDocuments([]);
          setConversations([]);
          setActiveTab('chat');
        }}
        activeJobCount={activeJobCount}
        theme={theme}
        onToggleTheme={toggleTheme}
        health={health}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
      />

      <main className="flex flex-1 flex-col overflow-hidden relative min-w-0 z-10">
        {/* Compact mobile navigation header (hidden on md+ where sidebar is persistent) */}
        <div className="flex h-14 shrink-0 items-center justify-between glass-sidebar glass-separator-bottom px-3 md:hidden">
          <button
            type="button"
            onClick={() => setMobileMenuOpen(true)}
            className="glass-icon-btn inline-flex h-9 w-9 items-center justify-center rounded-xl"
            aria-label="Open navigation menu"
          >
            <Menu className="h-5 w-5" />
          </button>
          <span className="text-sm font-bold tracking-tight text-slate-900 dark:text-white">
            Nexora <span className="nexora-gradient-text">AI</span>
          </span>
          <div className="w-9" />
        </div>
        <div className="flex-1 overflow-y-auto relative">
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
                availableModels={availableModels}
                selectedModelKey={selectedModelKey}
                onSelectModelKey={setSelectedModelKey}
                onRefreshModels={loadChatModels}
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
                isAdmin={isAdmin}
                assignedDoc={assignedDoc}
                assignedDocs={assignedDocs}
                greeting={greeting}
                userName={(
                  user?.display_name ||
                  user?.first_name ||
                  user?.full_name ||
                  greetingUserName ||
                  ''
                ).trim()}
              />
            )}

            {activeTab === 'knowledge' && (
              <KnowledgeBaseView
                documents={documents}
                onDocumentsChanged={loadDocuments}
                onUploadFile={handleUploadFile}
                maxFileSizeMb={uploadConfig?.max_file_size_mb}
                chunkSizeMb={uploadConfig?.chunk_size_mb}
                jobs={jobs}
                onRetryJob={handleRetryJob}
                onCancelJob={handleCancelJob}
                onDismissJob={handleDismissJob}
                onReviewDecision={(j) => setDecisionJob(j)}
                onOpenReference={(target) => setPreviewTarget(target)}
                onAskDocumentInChat={handleQuickSelectDocument}
                onStartOcrRetryJob={handleStartOcrRetryJob}
                isAdmin={isAdmin}
                user={user}
                activeOrgId={activeOrgId}
              />
            )}

            {activeTab === 'org_admin' && isAdmin && (
              <OrgAdminView documents={documents} />
            )}

            {activeTab === 'tasks' && <TasksView />}

            {activeTab === 'weather' && <WeatherView />}

            {activeTab === 'settings' && (
              <SettingsView
                health={health}
                onRefreshHealth={loadHealth}
                theme={theme}
                onToggleTheme={toggleTheme}
                documentCount={documents.length}
                onOpenDocuments={() => setActiveTab('knowledge')}
                onOpenProfile={() => setProfileOpen(true)}
                onOpenOrgAdmin={() => setActiveTab('org_admin')}
                isAdmin={isAdmin}
              />
            )}
          </motion.div>
        </AnimatePresence>

        {/* Subtle global toast notification */}
        {toast && (
          <div className="fixed bottom-5 right-5 z-50 max-w-sm animate-scale-in">
            <div
              className={`glass-floating flex items-start gap-2.5 rounded-2xl px-4 py-3 text-xs ${
                toast.type === 'success'
                  ? 'text-emerald-800 dark:text-emerald-200 shadow-[0_18px_40px_-14px_rgba(16,185,129,0.35)]'
                  : 'text-rose-700 dark:text-rose-200 shadow-[0_18px_40px_-14px_rgba(244,63,94,0.38)]'
              }`}
            >
              {toast.type === 'success' ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5 text-emerald-500 dark:text-emerald-400" />
              ) : (
                <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-rose-500 dark:text-rose-400" />
              )}
              <span className="flex-1 leading-relaxed break-words max-h-32 overflow-y-auto">{toast.text}</span>
              <button
                onClick={() => setToast(null)}
                className="glass-icon-btn rounded-lg p-0.5"
                aria-label="Dismiss notification"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}
        </div>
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

      <ProfileModal open={profileOpen} onClose={() => setProfileOpen(false)} />
    </div>
  );
}
