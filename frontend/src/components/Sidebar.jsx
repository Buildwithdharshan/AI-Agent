import { useState } from 'react';
import {
  Bot,
  Check,
  CloudSun,
  FileText,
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
  User,
  X,
} from 'lucide-react';
import { formatRelativeTime } from '../lib/format';

const SECONDARY_NAV = [
  { id: 'knowledge', label: 'Documents', icon: FileText },
  { id: 'tasks', label: 'Tasks', icon: ListTodo },
  { id: 'weather', label: 'Weather', icon: CloudSun },
  { id: 'settings', label: 'Settings', icon: Settings },
];

export function Sidebar({
  collapsed,
  onToggleCollapse,
  activeTab,
  onSelectTab,
  conversations,
  documents,
  searchQuery,
  onSearchChange,
  activeConversationId,
  onSelectConversation,
  onRenameConversation,
  onNewChat,
  onRequestDeleteConversation,
  onQuickSelectDocument,
  activeJobCount = 0,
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
          <button
            onClick={() => onSelectTab('chat')}
            className="flex items-center gap-2.5 overflow-hidden text-left"
          >
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 via-violet-500 to-cyan-500 text-white shadow-sm">
              <Bot className="h-4 w-4" />
            </div>
            <div className="truncate">
              <div className="truncate text-sm font-bold text-slate-900 dark:text-white">
                AI Assistant
              </div>
              <div className="truncate text-[10px] text-slate-500 dark:text-slate-400">
                Personal Workspace
              </div>
            </div>
          </button>
        )}
        <button
          onClick={onToggleCollapse}
          className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:hover:bg-slate-800 dark:hover:text-slate-200 transition mx-auto"
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        >
          {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
        </button>
      </div>

      {/* Primary New Chat button */}
      <div className="p-2.5">
        <button
          onClick={() => onNewChat()}
          className={`flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-3 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 transition ${
            collapsed ? 'px-0' : ''
          }`}
          title="New Chat"
        >
          <Plus className="h-4 w-4 shrink-0" />
          {!collapsed && <span>New Chat</span>}
        </button>
      </div>

      {/* Unified Chat History */}
      {!collapsed && (
        <div className="flex flex-1 flex-col overflow-hidden">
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

          <div className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            Conversations
          </div>
          <div className="flex-1 overflow-y-auto px-2 space-y-0.5 pb-2">
            {conversations.length === 0 ? (
              <p className="px-2 py-4 text-[11px] text-slate-400 text-center">
                Start a conversation to see history here.
              </p>
            ) : (
              conversations.map((conv) => {
                const isActive = activeTab === 'chat' && conv.id === activeConversationId;
                const isEditing = editingId === conv.id;

                return (
                  <div
                    key={conv.id}
                    className={`group flex items-start gap-2 rounded-xl px-2.5 py-2 text-xs transition cursor-pointer ${
                      isActive
                        ? 'bg-indigo-50 dark:bg-indigo-950/50 text-indigo-900 dark:text-indigo-100 font-medium'
                        : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100/80 dark:hover:bg-slate-800/60'
                    }`}
                    onClick={() => !isEditing && onSelectConversation(conv.id, conv.chat_type)}
                  >
                    <MessageSquare className="mt-0.5 h-3.5 w-3.5 shrink-0 opacity-60" />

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
                          <div className="text-[10px] font-normal text-slate-400">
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

          {/* Document Shortcuts */}
          {documents?.length > 0 && (
            <div className="border-t border-slate-200 dark:border-slate-800 px-2 py-2 space-y-0.5 max-h-36 overflow-y-auto">
              <div className="px-1.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Quick Documents
              </div>
              {documents.slice(0, 4).map((doc) => (
                <button
                  key={doc.id}
                  onClick={() => onQuickSelectDocument?.(doc)}
                  className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[11px] text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 transition"
                  title={`Ask about ${doc.document_name || doc.filename}`}
                >
                  <FileText className="h-3.5 w-3.5 shrink-0 text-indigo-500/80" />
                  <span className="truncate flex-1">{doc.document_name || doc.filename}</span>
                  <span className="rounded bg-slate-100 dark:bg-slate-800 px-1 py-0.5 text-[9px] font-semibold text-slate-500 dark:text-slate-400">
                    V{doc.latest_version_number || 1}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {collapsed && <div className="flex-1" />}

      {/* Secondary Panels Navigation */}
      <nav className="border-t border-slate-200 dark:border-slate-800 px-2 py-2 space-y-0.5">
        {SECONDARY_NAV.map(({ id, label, icon: Icon }) => {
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
              {!collapsed && <span className="truncate flex-1 text-left">{label}</span>}
              {!collapsed && id === 'knowledge' && activeJobCount > 0 && (
                <span className="rounded-full bg-indigo-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                  {activeJobCount}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      {/* Profile & Theme Footer */}
      <div className="border-t border-slate-200 dark:border-slate-800 p-2.5 flex items-center justify-between gap-2">
        {!collapsed ? (
          <div className="flex items-center gap-2 min-w-0">
            <div className="relative flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-slate-200">
              <User className="h-3.5 w-3.5" />
              <span
                className={`absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-white dark:border-slate-900 ${
                  assistantReady ? 'bg-emerald-500' : 'bg-amber-500'
                }`}
              />
            </div>
            <div className="truncate">
              <div className="truncate text-xs font-medium text-slate-800 dark:text-slate-100">Personal</div>
              <div className="truncate text-[10px] text-slate-400">
                {assistantReady ? 'Ready' : 'Connecting...'}
              </div>
            </div>
          </div>
        ) : null}
        <button
          onClick={onToggleTheme}
          className={`rounded-lg border border-slate-200 dark:border-slate-700 p-1.5 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition ${
            collapsed ? 'mx-auto' : ''
          }`}
          title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
        >
          {theme === 'dark' ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
        </button>
      </div>
    </aside>
  );
}
