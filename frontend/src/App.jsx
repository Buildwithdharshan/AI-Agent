import { useCallback, useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { api } from './lib/api';
import { useTheme } from './hooks/useTheme';
import { useChatStream } from './hooks/useChatStream';
import { Sidebar } from './components/Sidebar';
import { DashboardView } from './components/DashboardView';
import { ChatView } from './components/ChatView';
import { RagChatView } from './components/RagChatView';
import { KnowledgeBaseView } from './components/KnowledgeBaseView';
import { TasksView } from './components/TasksView';
import { WeatherView } from './components/WeatherCard';
import { SettingsView } from './components/SettingsView';
import { ConfirmDialog } from './components/ConfirmDialog';

export default function App() {
  const { theme, toggleTheme } = useTheme();
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [activeTab, setActiveTab] = useState('dashboard');
  const [historyTab, setHistoryTab] = useState('general');
  const [searchQuery, setSearchQuery] = useState('');

  const [health, setHealth] = useState(null);
  const [generalConversations, setGeneralConversations] = useState([]);
  const [ragConversations, setRagConversations] = useState([]);
  const [activeConversationId, setActiveConversationId] = useState(null);
  const [selectedDocIds, setSelectedDocIds] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [useRag, setUseRag] = useState(true);
  const [deleteConvTarget, setDeleteConvTarget] = useState(null);

  const loadHealth = useCallback(async () => {
    try {
      const data = await api.getHealth();
      setHealth(data);
    } catch {
      setHealth(null);
    }
  }, []);

  const loadConversations = useCallback(async (q = searchQuery) => {
    try {
      const [gen, rag] = await Promise.all([
        api.listConversations('general', q),
        api.listRagConversations(q),
      ]);
      setGeneralConversations(gen || []);
      setRagConversations(rag || []);
    } catch {
      // ignore if backend offline
    }
  }, [searchQuery]);

  const loadDocuments = useCallback(async () => {
    try {
      const data = await api.listDocuments();
      setDocuments(data || []);
    } catch {
      // ignore if backend offline
    }
  }, []);

  useEffect(() => {
    loadHealth();
    loadDocuments();
  }, [loadHealth, loadDocuments]);

  useEffect(() => {
    const timer = setTimeout(() => loadConversations(searchQuery), 180);
    return () => clearTimeout(timer);
  }, [searchQuery, loadConversations]);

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

  const handleNewChat = (type = 'general') => {
    stopGeneration();
    setActiveConversationId(null);
    resetMessages([]);
    if (type === 'rag') {
      setActiveTab('rag_chat');
      setHistoryTab('rag');
    } else {
      setActiveTab('chat');
      setHistoryTab('general');
    }
  };

  const handleSelectConversation = async (convId, chatType = 'general') => {
    stopGeneration();
    const isRag = chatType === 'rag';
    setActiveTab(isRag ? 'rag_chat' : 'chat');
    setHistoryTab(isRag ? 'rag' : 'general');
    setActiveConversationId(convId);
    try {
      const detail = isRag
        ? await api.getRagConversation(convId)
        : await api.getConversation(convId);
      resetMessages(detail.messages || []);
      if (isRag && Array.isArray(detail.document_ids_json)) {
        setSelectedDocIds(detail.document_ids_json);
      }
    } catch {
      resetMessages([]);
    }
  };

  const handleRenameConversation = async (conv, newTitle) => {
    try {
      if (conv.chat_type === 'rag') {
        await api.renameRagConversation(conv.id, newTitle);
      } else {
        await api.renameConversation(conv.id, newTitle);
      }
      loadConversations(searchQuery);
    } catch (err) {
      console.error(err);
    }
  };

  const handleConfirmDeleteConversation = async () => {
    if (!deleteConvTarget) return;
    const { id, chat_type } = deleteConvTarget;
    try {
      if (chat_type === 'rag') {
        await api.deleteRagConversation(id);
      } else {
        await api.deleteConversation(id);
      }
      if (activeConversationId === id) {
        setActiveConversationId(null);
        resetMessages([]);
      }
      loadConversations(searchQuery);
    } catch (err) {
      console.error(err);
    } finally {
      setDeleteConvTarget(null);
    }
  };

  const handleSendGeneral = async (text, confirmAction = false) => {
    const newId = await sendMessage({
      text,
      conversationId: activeConversationId,
      chatType: 'general',
      useRag,
      confirmAction,
    });
    if (newId && newId !== activeConversationId) {
      setActiveConversationId(newId);
    }
  };

  const handleSendRag = async (text) => {
    const forcedQuestion = text.trim();
    const newId = await sendMessage({
      text: forcedQuestion,
      conversationId: activeConversationId,
      chatType: 'rag',
      useRag: true,
      documentIds: selectedDocIds.length ? selectedDocIds : null,
    });
    if (newId && newId !== activeConversationId) {
      setActiveConversationId(newId);
    }
  };

  const handleRegenerate = () => {
    const lastUser = [...messages].reverse().find((m) => m.role === 'user');
    if (!lastUser) return;
    if (activeTab === 'rag_chat') {
      handleSendRag(lastUser.content);
    } else {
      handleSendGeneral(lastUser.content, false);
    }
  };

  const handleQuickPrompt = (prompt) => {
    handleNewChat('general');
    setTimeout(() => handleSendGeneral(prompt, false), 40);
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-gradient-to-br from-slate-50 via-white to-indigo-50/40 dark:from-slate-950 dark:via-slate-950 dark:to-indigo-950/20 text-slate-900 dark:text-slate-100">
      <Sidebar
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        activeTab={activeTab}
        onSelectTab={(tab) => {
          setActiveTab(tab);
          if (tab === 'rag_chat') setHistoryTab('rag');
          if (tab === 'chat') setHistoryTab('general');
        }}
        generalConversations={generalConversations}
        ragConversations={ragConversations}
        historyTab={historyTab}
        onChangeHistoryTab={setHistoryTab}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        activeConversationId={activeConversationId}
        onSelectConversation={handleSelectConversation}
        onRenameConversation={handleRenameConversation}
        onNewChat={handleNewChat}
        onRequestDeleteConversation={(conv) => setDeleteConvTarget(conv)}
        theme={theme}
        onToggleTheme={toggleTheme}
        health={health}
      />

      <main className="flex-1 overflow-y-auto">
        <AnimatePresence mode="wait">
          <motion.div
            key={activeTab}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.16 }}
            className="h-full"
          >
            {activeTab === 'dashboard' && (
              <DashboardView
                onNavigate={setActiveTab}
                onSelectConversation={handleSelectConversation}
                onQuickPrompt={handleQuickPrompt}
              />
            )}

            {activeTab === 'chat' && (
              <ChatView
                messages={messages}
                isStreaming={isStreaming}
                statusMessage={statusMessage}
                activeTools={activeTools}
                error={error}
                useRag={useRag}
                onToggleRag={setUseRag}
                onSendMessage={(text) => handleSendGeneral(text, false)}
                onStopGeneration={stopGeneration}
                onConfirmAction={(pendingQuery) => handleSendGeneral(pendingQuery, true)}
                onRegenerate={handleRegenerate}
                documentCount={documents.length}
              />
            )}

            {activeTab === 'rag_chat' && (
              <RagChatView
                documents={documents}
                messages={messages}
                conversationId={activeConversationId}
                selectedDocIds={selectedDocIds}
                onChangeSelectedDocIds={setSelectedDocIds}
                isStreaming={isStreaming}
                statusMessage={statusMessage}
                error={error}
                onSendRagMessage={handleSendRag}
                onStopGeneration={stopGeneration}
                onDocumentsChanged={loadDocuments}
                onRegenerate={handleRegenerate}
              />
            )}

            {activeTab === 'knowledge' && (
              <KnowledgeBaseView documents={documents} onDocumentsChanged={loadDocuments} />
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
      </main>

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
