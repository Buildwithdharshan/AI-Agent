import { useState } from 'react';
import {
  Check,
  CloudSun,
  FileText,
  Home,
  ListTodo,
  LogOut,
  MessageSquare,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Plus,
  Search,
  Settings,
  Shield,
  Sun,
  Trash2,
  User,
  X,
} from 'lucide-react';
import { formatRelativeTime } from '../lib/format';
import { NexoraLogo } from './NexoraLogo';
import { OrganizationSwitcher } from './OrganizationSwitcher';
import { useAuth } from '../context/AuthContext';

const SECONDARY_NAV = [
  { id: 'knowledge', label: 'Documents', icon: FileText },
  { id: 'tasks', label: 'Tasks', icon: ListTodo },
  { id: 'weather', label: 'Weather', icon: CloudSun },
  { id: 'settings', label: 'Settings', icon: Settings },
];

const GROUP_ORDER = ['Today', 'Yesterday', 'Previous 7 Days', 'Previous 30 Days', 'Older'];

function groupConversationsByDate(conversations = []) {
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const dayMs = 86_400_000;
  const buckets = new Map();

  for (const conv of conversations) {
    const parsed = conv.updated_at ? new Date(conv.updated_at).getTime() : NaN;
    let label = 'Today';
    if (!Number.isNaN(parsed)) {
      const diff = startOfToday - parsed;
      if (parsed >= startOfToday) label = 'Today';
      else if (diff < dayMs) label = 'Yesterday';
      else if (diff < dayMs * 7) label = 'Previous 7 Days';
      else if (diff < dayMs * 30) label = 'Previous 30 Days';
      else label = 'Older';
    }
    if (!buckets.has(label)) buckets.set(label, []);
    buckets.get(label).push(conv);
  }

  return GROUP_ORDER.filter((label) => buckets.has(label)).map((label) => ({
    label,
    items: buckets.get(label),
  }));
}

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
  onOpenLanding,
  onOrgSwitched,
  onOpenProfile,
  activeJobCount = 0,
  theme,
  onToggleTheme,
  health,
  mobileOpen = false,
  onCloseMobile,
}) {
  const { user, isAdmin, role, logout } = useAuth();
  const [editingId, setEditingId] = useState(null);
  const [editValue, setEditValue] = useState('');

  const navItems = isAdmin
    ? [
        { id: 'org_admin', label: 'Dashboard', icon: Shield },
        ...SECONDARY_NAV,
      ]
    : SECONDARY_NAV;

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

  const handleNavSelect = (id) => {
    onSelectTab(id);
    onCloseMobile?.();
  };

  return (
    <>
      {mobileOpen && (
        <div
          className="fixed inset-0 z-40 bg-[#02081a]/65 backdrop-blur-sm md:hidden"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}
      <aside
        className={`fixed inset-y-0 left-0 z-50 flex h-full shrink-0 flex-col glass-sidebar transition-all duration-200 md:static md:z-20 ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'
        } ${collapsed ? 'md:w-[70px] w-72' : 'w-[288px]'}`}
      >
        {/* Header */}
        <div className="flex h-16 items-center justify-between px-3.5">
          {!collapsed && (
            <button
              onClick={() => onOpenLanding?.() || onSelectTab('chat')}
              className="flex items-center overflow-hidden rounded-xl p-1 -ml-1 text-left transition hover:bg-white/40 dark:hover:bg-white/[0.04]"
              title="Nexora AI Home"
            >
              <NexoraLogo size="sm" showWordmark showTagline />
            </button>
          )}
          <button
            onClick={onToggleCollapse}
            className="hidden md:inline-flex glass-icon-btn h-8 w-8 items-center justify-center rounded-xl text-slate-500 dark:text-[#8ea9d0] hover:text-teal-700 dark:hover:text-[#01e5d4] mx-auto"
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
          </button>
          <button
            onClick={onCloseMobile}
            className="md:hidden glass-icon-btn h-8 w-8 inline-flex items-center justify-center rounded-xl"
            aria-label="Close navigation menu"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Organization Switcher */}
        <div className="pt-1">
          <OrganizationSwitcher collapsed={collapsed} onSwitched={onOrgSwitched} />
        </div>

        {/* Primary New Chat button */}
        <div className="px-3 py-3">
          <button
            onClick={() => {
              onNewChat();
              onCloseMobile?.();
            }}
            className={`nexora-btn-primary flex w-full items-center justify-center gap-2 rounded-2xl px-3.5 py-2.5 text-[13px] tracking-[-0.005em] ${
              collapsed ? 'px-0' : ''
            }`}
            title="New Chat"
          >
            <Plus className="h-4 w-4 shrink-0 stroke-[2.4]" />
            {!collapsed && <span>New Chat</span>}
          </button>
        </div>

        {/* Unified Chat History */}
        {!collapsed && (
          <div className="flex flex-1 flex-col overflow-hidden">
            <div className="px-3 mb-2.5">
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400 dark:text-[#6c83a6]" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => onSearchChange(e.target.value)}
                  placeholder="Search conversations..."
                  aria-label="Search conversations"
                  className="glass-input w-full rounded-xl py-2 pl-9 pr-3 text-xs"
                />
              </div>
            </div>

            <div className="flex-1 overflow-y-auto px-2.5 pb-3">
              {conversations.length === 0 ? (
                <p className="px-3 py-8 text-xs text-slate-400 dark:text-[#6c83a6] text-center">
                  No conversations yet.
                </p>
              ) : (
                groupConversationsByDate(conversations).map(({ label, items }, groupIdx) => (
                  <div key={label} className={groupIdx === 0 ? 'pt-0.5' : 'mt-4'}>
                    <div className="px-2.5 pb-1.5 text-[10px] font-semibold uppercase tracking-[0.09em] text-slate-400 dark:text-[#6c83a6] select-none">
                      {label}
                    </div>
                    <div className="space-y-1">
                      {items.map((conv) => {
                        const isActive = activeTab === 'chat' && conv.id === activeConversationId;
                        const isEditing = editingId === conv.id;

                        return (
                          <div
                            key={conv.id}
                            title={`${conv.title} · ${formatRelativeTime(conv.updated_at)}`}
                            className={`group relative flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-[13px] cursor-pointer ${
                              isActive
                                ? 'glass-conv-item-active text-slate-900 dark:text-white font-medium'
                                : 'glass-conv-item text-slate-600 dark:text-[#b4c5e0] hover:text-slate-900 dark:hover:text-white'
                            }`}
                            onClick={() => {
                              if (!isEditing) {
                                onSelectConversation(conv.id, conv.chat_type);
                                onCloseMobile?.();
                              }
                            }}
                          >
                            {isEditing ? (
                              <div
                                className="flex w-full items-center gap-1.5"
                                onClick={(e) => e.stopPropagation()}
                              >
                                <input
                                  autoFocus
                                  value={editValue}
                                  onChange={(e) => setEditValue(e.target.value)}
                                  onKeyDown={(e) => {
                                    if (e.key === 'Enter') commitEdit(e, conv);
                                    if (e.key === 'Escape') setEditingId(null);
                                  }}
                                  aria-label="Rename conversation"
                                  className="glass-input min-w-0 flex-1 rounded-lg px-2.5 py-1 text-[12.5px] leading-5"
                                />
                                <button
                                  onClick={(e) => commitEdit(e, conv)}
                                  className="shrink-0 rounded-lg p-1 text-emerald-600 dark:text-[#01e5d4] hover:bg-emerald-500/15 transition"
                                  title="Save"
                                  aria-label="Save title"
                                >
                                  <Check className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  onClick={() => setEditingId(null)}
                                  className="shrink-0 rounded-lg p-1 text-slate-400 hover:bg-white/10 transition"
                                  title="Cancel"
                                  aria-label="Cancel rename"
                                >
                                  <X className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            ) : (
                              <>
                                <span
                                  className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-lg transition-colors ${
                                    isActive
                                      ? 'bg-[#01e5d4]/18 text-teal-700 dark:text-[#01e5d4]'
                                      : 'bg-slate-200/55 dark:bg-white/[0.04] text-slate-400 dark:text-[#6c83a6] group-hover:text-teal-600 dark:group-hover:text-[#01e5d4]'
                                  }`}
                                >
                                  <MessageSquare className="h-3.5 w-3.5" />
                                </span>

                                <div className="min-w-0 flex-1 pr-1 group-hover:pr-12 group-focus-within:pr-12 transition-[padding]">
                                  <div className="truncate text-[13px] leading-snug tracking-[-0.005em]">
                                    {conv.title}
                                  </div>
                                  <div className="truncate text-[10px] leading-tight text-slate-400 dark:text-[#6c83a6] mt-0.5">
                                    {formatRelativeTime(conv.updated_at)}
                                  </div>
                                </div>

                                <div className="pointer-events-none absolute inset-y-0 right-1.5 flex items-center gap-0.5 opacity-0 group-hover:opacity-100 group-hover:pointer-events-auto group-focus-within:opacity-100 group-focus-within:pointer-events-auto transition-opacity">
                                  <button
                                    onClick={(e) => startEdit(e, conv)}
                                    className="rounded-lg p-1.5 text-slate-500 dark:text-[#8ea9d0] hover:bg-slate-200/75 dark:hover:bg-white/10 hover:text-slate-900 dark:hover:text-white backdrop-blur-sm transition-colors"
                                    title="Rename"
                                    aria-label="Rename conversation"
                                  >
                                    <Pencil className="h-3 w-3" />
                                  </button>
                                  <button
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      onRequestDeleteConversation(conv);
                                    }}
                                    className="rounded-lg p-1.5 text-slate-500 dark:text-[#8ea9d0] hover:bg-rose-500/15 hover:text-rose-600 dark:hover:text-rose-400 backdrop-blur-sm transition-colors"
                                    title="Delete"
                                    aria-label="Delete conversation"
                                  >
                                    <Trash2 className="h-3 w-3" />
                                  </button>
                                </div>
                              </>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ))
              )}
            </div>

            {/* Document Shortcuts */}
            {documents?.length > 0 && (
              <div className="glass-separator-top px-2.5 py-2.5 space-y-1 max-h-40 overflow-y-auto">
                <div className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-[0.09em] text-slate-400 dark:text-[#6c83a6]">
                  Quick Documents
                </div>
                {documents.slice(0, 4).map((doc) => (
                  <button
                    key={doc.id}
                    onClick={() => {
                      onQuickSelectDocument?.(doc);
                      onCloseMobile?.();
                    }}
                    className="glass-nav-item flex w-full items-center gap-2.5 rounded-xl px-2.5 py-1.5 text-left text-xs text-slate-600 dark:text-[#9cb2d3] hover:text-slate-900 dark:hover:text-white"
                    title={`Ask about ${doc.document_name || doc.filename}`}
                  >
                    <FileText className="h-3.5 w-3.5 shrink-0 text-teal-600/80 dark:text-[#01e5d4]/80" />
                    <span className="truncate flex-1">{doc.document_name || doc.filename}</span>
                    <span className="rounded-md bg-[#01e5d4]/12 px-1.5 py-0.5 text-[9px] font-semibold text-teal-700 dark:text-[#5eead4]">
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
        <nav className="glass-separator-top px-2.5 py-2.5 space-y-1">
          {onOpenLanding && (
            <button
              onClick={onOpenLanding}
              title="Nexora AI Landing Page"
              className={`glass-nav-item flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs font-medium text-slate-600 dark:text-[#9cb2d3] hover:text-slate-900 dark:hover:text-[#01e5d4] ${
                collapsed ? 'justify-center px-0' : ''
              }`}
            >
              <Home className="h-4 w-4 shrink-0" />
              {!collapsed && <span className="truncate flex-1 text-left">Home</span>}
            </button>
          )}
          {navItems.map(({ id, label, icon: Icon }) => {
            const active = activeTab === id;
            return (
              <button
                key={id}
                onClick={() => handleNavSelect(id)}
                title={label}
                className={`flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs font-medium ${
                  active
                    ? 'glass-nav-item-active text-teal-700 dark:text-[#01e5d4]'
                    : 'glass-nav-item text-slate-600 dark:text-[#9cb2d3] hover:text-slate-900 dark:hover:text-white'
                } ${collapsed ? 'justify-center px-0' : ''}`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                {!collapsed && <span className="truncate flex-1 text-left">{label}</span>}
                {!collapsed && id === 'knowledge' && activeJobCount > 0 && (
                  <span className="rounded-full bg-[#01e5d4] px-1.5 py-0.5 text-[10px] font-bold text-[#02081a] shadow-nexora-cyan">
                    {activeJobCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        {/* Profile & Theme Footer */}
        <div className="glass-separator-top p-3 flex items-center justify-between gap-2">
          {!collapsed ? (
            <button
              type="button"
              onClick={() => onOpenProfile?.()}
              className="glass-nav-item flex flex-1 items-center gap-2.5 min-w-0 rounded-xl p-1.5 -ml-1 text-left"
              title="Edit profile & password"
            >
              <div className="relative flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-[#01e5d4]/20 via-[#5886c1]/20 to-[#8b5cf6]/25 text-teal-700 dark:text-[#5eead4] shadow-inner">
                <User className="h-4 w-4" />
                <span
                  className={`absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full ring-2 ring-white dark:ring-[#061233] ${
                    assistantReady ? 'bg-emerald-400' : 'bg-amber-400'
                  }`}
                />
              </div>
              <div className="truncate">
                <div className="truncate text-xs font-semibold text-slate-800 dark:text-slate-100">
                  {user?.display_name || user?.full_name || 'Personal'}
                </div>
                <div className="truncate text-[10px] text-slate-500 dark:text-[#7f98bc]">
                  {role ? `${role.toUpperCase()} · ` : ''}{assistantReady ? 'Ready' : 'Connecting...'}
                </div>
              </div>
            </button>
          ) : null}
          <div className="flex items-center gap-1.5">
            {user && !collapsed && (
              <button
                onClick={logout}
                className="glass-icon-btn-surface h-8 w-8 inline-flex items-center justify-center rounded-xl hover:text-rose-600 dark:hover:text-rose-400"
                title="Sign out"
                aria-label="Sign out"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            )}
            <button
              onClick={onToggleTheme}
              className={`glass-icon-btn-surface h-8 w-8 inline-flex items-center justify-center rounded-xl hover:text-teal-700 dark:hover:text-[#01e5d4] ${
                collapsed ? 'mx-auto' : ''
              }`}
              title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
              aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            >
              {theme === 'dark' ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}
