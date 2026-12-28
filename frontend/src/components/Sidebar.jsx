import { useState } from 'react';
import {
  BookOpen,
  Bot,
  Check,
  CloudSun,
  FileText,
  Home,
  ListTodo,
  MessageSquare,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Plus,
  Search,
  Settings,
  Sun,
  Trash2,
  X,
} from 'lucide-react';
import { formatRelativeTime } from '../lib/format';

const NAV_ITEMS = [
  { id: 'dashboard', label: 'Home', icon: Home },
  { id: 'chat', label: 'Chat', icon: MessageSquare },
  { id: 'rag_chat', label: 'Document Chat', icon: BookOpen },
  { id: 'knowledge', label: 'My Documents', icon: FileText },
  { id: 'tasks', label: 'My Tasks', icon: ListTodo },
  { id: 'weather', label: 'Weather', icon: CloudSun },
  { id: 'settings', label: 'Settings', icon: Settings },
];

export function Sidebar({
  collapsed,
  onToggleCollapse,
  activeTab,
  onSelectTab,
  generalConversations,
  ragConversations,
  historyTab,
  onChangeHistoryTab,
  searchQuery,
  onSearchChange,
  activeConversationId,
  onSelectConversation,
  onRenameConversation,
  onNewChat,
  onRequestDeleteConversation,
  theme,
  onToggleTheme,
  health,
}) {
  const [editingId, setEditingId] = useState(null);
  const [editValue, setEditValue] = useState('');

  const assistantReady = Boolean(
    health?.database?.connected &&
    health?.ollama?.reachable &&
    health?.ollama?.model_available
  );
  const visibleList = historyTab === 'rag' ? ragConversations : generalConversations;

  const startEdit = (e, conv) => {
    e.stopPropagation();
    setEditingId(conv.id);
    setEditValue(conv.title);
  };

  const commitEdit = async (e, conv) => {
    e?.stopPropagation();
    const trimmed = editValue.trim();
    if (trimmed && trimmed !== conv.title) {
      await onRenameConversation?.(conv, trimmed);
    }
    setEditingId(null);
  };

  return (
    <aside
      className={`flex h-full shrink-0 flex-col border-r border-slate-200 dark:border-slate-800 bg-white/95 dark:bg-slate-900/95 backdrop-blur transition-all duration-200 ${
        collapsed ? 'w-16' : 'w-72'
      }`}
    >
      {/* Header */}
      <div className="flex h-14 items-center justify-between border-b border-slate-200 dark:border-slate-800 px-3">
        {!collapsed && (
          <div className="flex items-center gap-2.5 overflow-hidden">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 via-violet-500 to-cyan-500 text-white shadow-sm">
              <Bot className="h-4 w-4" />
            </div>
            <div className="truncate">
              <div className="truncate text-sm font-bold text-slate-900 dark:text-white">
                AI Assistant
              </div>
              <div className="truncate text-[10px] text-slate-500 dark:text-slate-400">
                Your Personal Assistant
              </div>
            </div>
          </div>
        )}
        <button
          onClick={onToggleCollapse}
          className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:hover:bg-slate-800 dark:hover:text-slate-200 transition mx-auto"
          title={collapsed ? 'Expand menu' : 'Collapse menu'}
        >
          {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
        </button>
      </div>

      {/* New Chat buttons */}
      <div className="p-2.5 flex gap-1.5">
        <button
          onClick={() => onNewChat('general')}
          className={`flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-indigo-600 px-2.5 py-2 text-xs font-medium text-white shadow-sm hover:bg-indigo-700 transition ${
            collapsed ? 'px-0' : ''
          }`}
          title="New Chat"
        >
          <Plus className="h-4 w-4 shrink-0" />
          {!collapsed && <span>New Chat</span>}
        </button>
        {!collapsed && (
          <button
            onClick={() => onNewChat('rag')}
            className="inline-flex items-center justify-center gap-1 rounded-xl border border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/50 px-2.5 py-2 text-xs font-medium text-emerald-700 dark:text-emerald-300 hover:bg-emerald-100 dark:hover:bg-emerald-900/50 transition"
            title="New Document Chat"
          >
            <BookOpen className="h-3.5 w-3.5" />
            <span>Docs</span>
          </button>
        )}
      </div>

      {/* Navigation */}
      <nav className="space-y-0.5 px-2">
        {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
          const active = activeTab === id;
          return (
            <button
              key={id}
              onClick={() => onSelectTab(id)}
              title={label}
              className={`flex w-full items-center gap-2.5 rounded-xl px-2.5 py-1.5 text-xs font-medium transition ${
                active
                  ? 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300'
                  : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-slate-900 dark:hover:text-slate-100'
              } ${collapsed ? 'justify-center py-2' : ''}`}
            >
              <Icon className="h-4 w-4 shrink-0" />
              {!collapsed && <span className="truncate">{label}</span>}
            </button>
          );
        })}
      </nav>

      {/* Separate Chat History / Document Chat History */}
      {!collapsed && (
        <div className="mt-3 flex flex-1 flex-col overflow-hidden border-t border-slate-200 dark:border-slate-800 pt-2.5">
          <div className="px-2.5 mb-2 flex gap-1">
            <button
              onClick={() => onChangeHistoryTab('general')}
              className={`flex-1 rounded-lg py-1 text-[10px] font-semibold transition ${
                historyTab === 'general'
                  ? 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300'
                  : 'text-slate-400 hover:text-slate-600 dark:hover:text-slate-200'
              }`}
            >
              Chat History ({generalConversations.length})
            </button>
            <button
              onClick={() => onChangeHistoryTab('rag')}
              className={`flex-1 rounded-lg py-1 text-[10px] font-semibold transition ${
                historyTab === 'rag'
                  ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300'
                  : 'text-slate-400 hover:text-slate-600 dark:hover:text-slate-200'
              }`}
            >
              Documents ({ragConversations.length})
            </button>
          </div>

          <div className="px-2.5 mb-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => onSearchChange(e.target.value)}
                placeholder="Search conversations..."
                className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 py-1.5 pl-8 pr-2 text-[11px] outline-none focus:border-indigo-500"
              />
            </div>
          </div>

          <div className="flex-1 overflow-y-auto px-2 space-y-0.5 pb-2">
            {visibleList.length === 0 ? (
              <p className="px-2 py-4 text-[11px] text-slate-400 text-center">
                No conversations yet.
              </p>
            ) : (
              visibleList.map((conv) => {
                const isActive =
                  (activeTab === 'chat' || activeTab === 'rag_chat') &&
                  conv.id === activeConversationId;
                const isEditing = editingId === conv.id;

                return (
                  <div
                    key={conv.id}
                    className={`group flex items-start gap-1.5 rounded-xl px-2.5 py-2 text-xs transition cursor-pointer ${
                      isActive
                        ? 'bg-slate-100 dark:bg-slate-800 text-slate-900 dark:text-white font-medium'
                        : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100/70 dark:hover:bg-slate-800/60'
                    }`}
                    onClick={() => !isEditing && onSelectConversation(conv.id, conv.chat_type)}
                  >
                    {historyTab === 'rag' ? (
                      <BookOpen className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-500 opacity-80" />
                    ) : (
                      <MessageSquare className="mt-0.5 h-3.5 w-3.5 shrink-0 opacity-60" />
                    )}

                    <div className="min-w-0 flex-1">
                      {isEditing ? (
                        <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                          <input
                            autoFocus
                            value={editValue}
                            onChange={(e) => setEditValue(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') commitEdit(e, conv);
                              if (e.key === 'Escape') setEditingId(null);
                            }}
                            className="w-full rounded border border-indigo-400 bg-white dark:bg-slate-950 px-1.5 py-0.5 text-[11px] outline-none"
                          />
                          <button onClick={(e) => commitEdit(e, conv)} className="text-emerald-500" title="Save">
                            <Check className="h-3.5 w-3.5" />
                          </button>
                          <button onClick={() => setEditingId(null)} className="text-slate-400" title="Cancel">
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ) : (
                        <>
                          <div className="truncate">{conv.title}</div>
                          {conv.last_message_preview && (
                            <div className="truncate text-[10px] font-normal text-slate-400">
                              {conv.last_message_preview}
                            </div>
                          )}
                          <div className="text-[9px] font-normal text-slate-400/80">
                            {formatRelativeTime(conv.updated_at)}
                          </div>
                        </>
                      )}
                    </div>

                    {!isEditing && (
                      <div className="flex shrink-0 items-center opacity-0 group-hover:opacity-100 transition">
                        <button
                          onClick={(e) => startEdit(e, conv)}
                          className="rounded-md p-1 text-slate-400 hover:bg-slate-200 hover:text-slate-700 dark:hover:bg-slate-700 dark:hover:text-slate-100"
                          title="Rename"
                        >
                          <Pencil className="h-3 w-3" />
                        </button>
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            onRequestDeleteConversation(conv);
                          }}
                          className="rounded-md p-1 text-slate-400 hover:bg-rose-100 hover:text-rose-600 dark:hover:bg-rose-950/60 dark:hover:text-rose-400"
                          title="Delete"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}

      {collapsed && <div className="flex-1" />}

      {/* Footer status & theme toggle */}
      <div className="border-t border-slate-200 dark:border-slate-800 p-2.5 space-y-2">
        {!collapsed && health && (
          <div className="flex items-center gap-2 px-1.5 text-[11px] text-slate-500 dark:text-slate-400">
            <span className={`h-2 w-2 rounded-full ${assistantReady ? 'bg-emerald-500' : 'bg-amber-500'}`} />
            <span>{assistantReady ? 'Assistant Ready' : 'Connecting...'}</span>
          </div>
        )}
        <button
          onClick={onToggleTheme}
          className={`flex w-full items-center gap-2 rounded-xl border border-slate-200 dark:border-slate-700 px-2.5 py-2 text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition ${
            collapsed ? 'justify-center px-0' : 'justify-center'
          }`}
          title="Switch theme"
        >
          {theme === 'dark' ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
          {!collapsed && <span>{theme === 'dark' ? 'Light Mode' : 'Dark Mode'}</span>}
        </button>
      </div>
    </aside>
  );
}
