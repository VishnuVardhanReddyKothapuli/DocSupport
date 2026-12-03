import React, { useState, useMemo, useRef } from 'react';
import {
  Database,
  MessageSquare,
  Sun,
  Moon,
  User,
  ArrowLeft,
  FileText,
  LogOut,
  X,
  SquarePen,
  Search,
  PanelLeftClose,
  PanelLeftOpen,
  Trash2,
  Pencil,
  Check,
} from 'lucide-react';
import { useTheme } from './ThemeContext';
import { Message } from './ChatMessage';

export interface ConversationThread {
  id: string;
  title: string;
  documentId: string;
  updatedAt: number;
  messages: Message[];
}

interface SidebarProps {
  activeTab: 'dashboard' | 'qa';
  setActiveTab: (tab: 'dashboard' | 'qa') => void;
  documentCount: number;
  conversations: ConversationThread[];
  activeConversationId: string | null;
  onNewChat: () => void;
  onSelectConversation: (conversationId: string) => void;
  onRenameConversation: (conversationId: string, title: string) => void;
  onDeleteConversation: (conversationId: string) => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onNavigate?: (route: 'landing' | 'login' | 'terms' | 'app') => void;
  mobileOpen?: boolean;
  onCloseMobile?: () => void;
  userLabel?: string;
  sessionLabel?: string;
  userAvatarUrl?: string;
  onSignOut?: () => void;
}

function getDateGroup(timestamp: number): 'Today' | 'Yesterday' | 'Previous 7 Days' | 'Older' {
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const oneDay = 24 * 60 * 60 * 1000;

  if (timestamp >= startOfToday) return 'Today';
  if (timestamp >= startOfToday - oneDay) return 'Yesterday';
  if (timestamp >= startOfToday - 7 * oneDay) return 'Previous 7 Days';
  return 'Older';
}

export const Sidebar: React.FC<SidebarProps> = ({
  activeTab,
  setActiveTab,
  documentCount,
  conversations,
  activeConversationId,
  onNewChat,
  onSelectConversation,
  onRenameConversation,
  onDeleteConversation,
  collapsed,
  onToggleCollapse,
  onNavigate,
  mobileOpen = false,
  onCloseMobile,
  userLabel = 'Account',
  sessionLabel = 'Active Session',
  userAvatarUrl,
  onSignOut,
}) => {
  const { theme, toggleTheme } = useTheme();
  const [searchQuery, setSearchQuery] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState('');
  const searchInputRef = useRef<HTMLInputElement>(null);

  const handleTabClick = (tab: 'dashboard' | 'qa') => {
    setActiveTab(tab);
    onCloseMobile?.();
  };

  const filteredConversations = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const sorted = [...conversations].sort((a, b) => b.updatedAt - a.updatedAt);
    if (!q) return sorted;
    return sorted.filter(
      (c) =>
        c.title.toLowerCase().includes(q) ||
        c.messages.some((m) => m.content.toLowerCase().includes(q))
    );
  }, [conversations, searchQuery]);

  const groupedConversations = useMemo(() => {
    const groups: Record<'Today' | 'Yesterday' | 'Previous 7 Days' | 'Older', ConversationThread[]> = {
      Today: [],
      Yesterday: [],
      'Previous 7 Days': [],
      Older: [],
    };
    for (const conv of filteredConversations) {
      groups[getDateGroup(conv.updatedAt)].push(conv);
    }
    return (Object.entries(groups) as Array<[keyof typeof groups, ConversationThread[]]>).filter(
      ([, items]) => items.length > 0
    );
  }, [filteredConversations]);

  const startRename = (conv: ConversationThread, e: React.MouseEvent) => {
    e.stopPropagation();
    setEditingId(conv.id);
    setEditingTitle(conv.title);
  };

  const commitRename = (id: string) => {
    const trimmed = editingTitle.trim();
    if (trimmed) {
      onRenameConversation(id, trimmed);
    }
    setEditingId(null);
  };

  return (
    <>
      {mobileOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/50 backdrop-blur-xs md:hidden"
          onClick={onCloseMobile}
        />
      )}
      <aside
        className={`fixed inset-y-0 left-0 z-50 border-r border-[#E5E5EA] dark:border-white/10 bg-[#F9F9FB] dark:bg-[#171717] flex flex-col justify-between shrink-0 select-none transition-all duration-200 md:static md:translate-x-0 ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full'
        } ${collapsed ? 'md:w-[68px] w-72' : 'w-72 md:w-64'}`}
      >
        {/* Top Section: Brand + New Chat + Search + Nav + History */}
        <div className="flex flex-col min-h-0 flex-1">
          {/* Header */}
          <div
            className={`px-3.5 py-3 flex items-center ${
              collapsed ? 'md:justify-center justify-between' : 'justify-between'
            }`}
          >
            {(!collapsed || mobileOpen) && (
              <button
                type="button"
                onClick={() => {
                  onCloseMobile?.();
                  onNavigate?.('landing');
                }}
                className="flex items-center gap-2.5 text-left focus:outline-none cursor-pointer group"
                title="Return to Product Overview"
              >
                <img
                  src="/logo-icon.png"
                  alt="DocSupport Logo"
                  className="w-7 h-7 rounded-lg object-contain border border-black/10 dark:border-white/15 shrink-0"
                />
                <div className="min-w-0">
                  <div className="font-semibold text-sm tracking-tight text-[#1D1D1F] dark:text-[#F5F5F7] truncate">
                    DocSupport
                  </div>
                </div>
              </button>
            )}

            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={onToggleCollapse}
                aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
                title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
                className="hidden md:flex p-1.5 rounded-lg text-[#6E6E73] dark:text-[#A1A1A6] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] hover:bg-black/5 dark:hover:bg-white/10 transition-colors cursor-pointer"
              >
                {collapsed ? (
                  <PanelLeftOpen className="w-4 h-4" />
                ) : (
                  <PanelLeftClose className="w-4 h-4" />
                )}
              </button>

              {onCloseMobile && (
                <button
                  type="button"
                  onClick={onCloseMobile}
                  aria-label="Close navigation menu"
                  className="md:hidden p-1.5 rounded-lg text-[#86868B] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7]"
                >
                  <X className="w-4 h-4" />
                </button>
              )}
            </div>
          </div>

          {/* Primary Actions: New Chat & Search */}
          <div className="px-2.5 pb-2 space-y-1.5">
            <button
              type="button"
              onClick={() => {
                onNewChat();
                onCloseMobile?.();
              }}
              title="New Chat"
              className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-medium bg-white dark:bg-[#242424] border border-[#E5E5EA] dark:border-white/10 text-[#1D1D1F] dark:text-[#F5F5F7] hover:bg-black/[0.02] dark:hover:bg-[#2C2C2E] transition-colors cursor-pointer ${
                collapsed ? 'md:justify-center md:px-0' : 'justify-between'
              }`}
            >
              <div className="flex items-center gap-2.5">
                <SquarePen className="w-4 h-4 text-[#0071E3] shrink-0" />
                {(!collapsed || mobileOpen) && <span>New Chat</span>}
              </div>
            </button>

            {(!collapsed || mobileOpen) ? (
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-[#86868B] absolute left-3 top-2.5" />
                <input
                  ref={searchInputRef}
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search chats..."
                  className="w-full pl-8 pr-7 py-2 rounded-xl text-xs bg-black/[0.04] dark:bg-white/[0.06] text-[#1D1D1F] dark:text-[#F5F5F7] placeholder-[#86868B] focus:outline-none focus:ring-1 focus:ring-[#0071E3] transition-colors"
                />
                {searchQuery && (
                  <button
                    type="button"
                    onClick={() => setSearchQuery('')}
                    aria-label="Clear search"
                    className="absolute right-2.5 top-2.5 text-[#86868B] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7]"
                  >
                    <X className="w-3 h-3" />
                  </button>
                )}
              </div>
            ) : (
              <button
                type="button"
                onClick={() => {
                  onToggleCollapse();
                  setTimeout(() => searchInputRef.current?.focus(), 150);
                }}
                title="Search chats"
                aria-label="Search chats"
                className="hidden md:flex w-full items-center justify-center py-2 rounded-xl text-[#6E6E73] dark:text-[#A1A1A6] hover:bg-black/5 dark:hover:bg-white/10 transition-colors cursor-pointer"
              >
                <Search className="w-4 h-4" />
              </button>
            )}
          </div>

          {/* Workspace Navigation */}
          <div className="px-2.5 py-1.5 space-y-0.5">
            <button
              type="button"
              onClick={() => handleTabClick('qa')}
              title="Q&A Workspace"
              className={`w-full flex items-center px-3 py-2 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
                collapsed ? 'md:justify-center md:px-0' : 'justify-between'
              } ${
                activeTab === 'qa'
                  ? 'bg-black/[0.06] dark:bg-white/[0.1] text-[#1D1D1F] dark:text-[#F5F5F7] font-semibold'
                  : 'text-[#6E6E73] dark:text-[#A1A1A6] hover:bg-black/[0.04] dark:hover:bg-white/[0.06] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7]'
              }`}
            >
              <div className="flex items-center gap-2.5">
                <MessageSquare
                  className={`w-4 h-4 shrink-0 ${
                    activeTab === 'qa' ? 'text-[#0071E3]' : 'text-[#86868B]'
                  }`}
                />
                {(!collapsed || mobileOpen) && <span>Chat Workspace</span>}
              </div>
            </button>

            <button
              type="button"
              onClick={() => handleTabClick('dashboard')}
              title="Knowledge Base"
              className={`w-full flex items-center px-3 py-2 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
                collapsed ? 'md:justify-center md:px-0' : 'justify-between'
              } ${
                activeTab === 'dashboard'
                  ? 'bg-black/[0.06] dark:bg-white/[0.1] text-[#1D1D1F] dark:text-[#F5F5F7] font-semibold'
                  : 'text-[#6E6E73] dark:text-[#A1A1A6] hover:bg-black/[0.04] dark:hover:bg-white/[0.06] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7]'
              }`}
            >
              <div className="flex items-center gap-2.5">
                <Database
                  className={`w-4 h-4 shrink-0 ${
                    activeTab === 'dashboard' ? 'text-[#0071E3]' : 'text-[#86868B]'
                  }`}
                />
                {(!collapsed || mobileOpen) && <span>Knowledge Base</span>}
              </div>
              {(!collapsed || mobileOpen) && (
                <span className="text-[10.5px] font-mono px-1.5 py-0.5 rounded-full bg-black/5 dark:bg-white/10 text-[#6E6E73] dark:text-[#A1A1A6]">
                  {documentCount}
                </span>
              )}
            </button>
          </div>

          {/* Conversation History (Grouped by Date) */}
          {(!collapsed || mobileOpen) && (
            <div className="flex-1 min-h-0 overflow-y-auto px-2.5 py-2 space-y-4">
              {groupedConversations.length === 0 ? (
                <div className="px-3 py-4 text-[11px] text-[#86868B]">
                  {searchQuery ? 'No matching conversations' : 'Your conversations will appear here'}
                </div>
              ) : (
                groupedConversations.map(([groupLabel, items]) => (
                  <div key={groupLabel} className="space-y-0.5">
                    <div className="px-2.5 py-1 text-[10.5px] font-medium text-[#86868B]">
                      {groupLabel}
                    </div>
                    {items.map((conv) => {
                      const isActive = activeTab === 'qa' && conv.id === activeConversationId;
                      const isEditing = editingId === conv.id;

                      return (
                        <div
                          key={conv.id}
                          onClick={() => {
                            if (!isEditing) {
                              onSelectConversation(conv.id);
                              onCloseMobile?.();
                            }
                          }}
                          className={`group relative flex items-center justify-between gap-1.5 px-2.5 py-2 rounded-lg text-xs transition-colors cursor-pointer ${
                            isActive
                              ? 'bg-black/[0.07] dark:bg-white/[0.11] text-[#1D1D1F] dark:text-[#F5F5F7] font-medium'
                              : 'text-[#6E6E73] dark:text-[#A1A1A6] hover:bg-black/[0.04] dark:hover:bg-white/[0.06] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7]'
                          }`}
                        >
                          {isEditing ? (
                            <div
                              className="flex items-center gap-1 w-full"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <input
                                type="text"
                                value={editingTitle}
                                onChange={(e) => setEditingTitle(e.target.value)}
                                onKeyDown={(e) => {
                                  if (e.key === 'Enter') commitRename(conv.id);
                                  if (e.key === 'Escape') setEditingId(null);
                                }}
                                autoFocus
                                className="flex-1 min-w-0 px-1.5 py-0.5 rounded bg-white dark:bg-[#0D0D0F] border border-[#0071E3] text-xs text-[#1D1D1F] dark:text-[#F5F5F7] focus:outline-none"
                              />
                              <button
                                type="button"
                                onClick={() => commitRename(conv.id)}
                                className="p-1 text-emerald-500 hover:bg-black/5 rounded"
                                aria-label="Save title"
                              >
                                <Check className="w-3 h-3" />
                              </button>
                            </div>
                          ) : (
                            <>
                              <span className="truncate flex-1" title={conv.title}>
                                {conv.title}
                              </span>
                              <div className="hidden group-hover:flex items-center gap-0.5 shrink-0">
                                <button
                                  type="button"
                                  onClick={(e) => startRename(conv, e)}
                                  className="p-1 rounded hover:bg-black/10 dark:hover:bg-white/10 text-[#86868B] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7]"
                                  title="Rename conversation"
                                  aria-label="Rename conversation"
                                >
                                  <Pencil className="w-3 h-3" />
                                </button>
                                <button
                                  type="button"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    onDeleteConversation(conv.id);
                                  }}
                                  className="p-1 rounded hover:bg-rose-500/15 text-[#86868B] hover:text-rose-500"
                                  title="Delete conversation"
                                  aria-label="Delete conversation"
                                >
                                  <Trash2 className="w-3 h-3" />
                                </button>
                              </div>
                            </>
                          )}
                        </div>
                      );
                    })}
                  </div>
                ))
              )}
            </div>
          )}
        </div>

        {/* Footer / Settings & Profile */}
        <div className="p-2.5 border-t border-[#E5E5EA] dark:border-white/10 space-y-1.5">
          {onNavigate && (!collapsed || mobileOpen) && (
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => {
                  onCloseMobile?.();
                  onNavigate('landing');
                }}
                className="flex-1 flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-[11px] font-medium text-[#86868B] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] hover:bg-black/5 dark:hover:bg-white/5 transition-colors cursor-pointer"
              >
                <ArrowLeft className="w-3 h-3" />
                <span>Overview</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  onCloseMobile?.();
                  onNavigate('terms');
                }}
                className="flex-1 flex items-center justify-end gap-1.5 px-2.5 py-1.5 rounded-lg text-[11px] font-medium text-[#86868B] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] hover:bg-black/5 dark:hover:bg-white/5 transition-colors cursor-pointer"
              >
                <FileText className="w-3 h-3" />
                <span>Terms</span>
              </button>
            </div>
          )}

          {/* Theme Toggle */}
          <button
            type="button"
            onClick={toggleTheme}
            title={theme === 'dark' ? 'Switch to Light Theme' : 'Switch to Dark Theme'}
            className={`w-full flex items-center px-2.5 py-2 rounded-lg text-xs font-medium text-[#6E6E73] dark:text-[#A1A1A6] hover:bg-black/5 dark:hover:bg-white/10 hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] transition-colors cursor-pointer ${
              collapsed ? 'md:justify-center md:px-0' : 'justify-between'
            }`}
          >
            <div className="flex items-center gap-2">
              {theme === 'dark' ? (
                <Moon className="w-3.5 h-3.5 text-[#2997FF] shrink-0" />
              ) : (
                <Sun className="w-3.5 h-3.5 text-[#FF9500] shrink-0" />
              )}
              {(!collapsed || mobileOpen) && (
                <span>{theme === 'dark' ? 'Dark Mode' : 'Light Mode'}</span>
              )}
            </div>
          </button>

          {/* User Profile Card */}
          <div
            className={`flex items-center px-2.5 py-2 rounded-xl bg-white dark:bg-[#212121] border border-[#E5E5EA] dark:border-white/10 ${
              collapsed ? 'md:justify-center md:px-1.5' : 'justify-between'
            }`}
          >
            <div className="flex items-center gap-2.5 overflow-hidden">
              {userAvatarUrl ? (
                <img
                  src={userAvatarUrl}
                  alt={userLabel}
                  className="w-7 h-7 rounded-full object-cover border border-black/10 dark:border-white/15 shrink-0"
                />
              ) : (
                <div className="w-7 h-7 rounded-full bg-black/5 dark:bg-white/10 text-[#1D1D1F] dark:text-[#F5F5F7] flex items-center justify-center shrink-0">
                  <User className="w-3.5 h-3.5" />
                </div>
              )}
              {(!collapsed || mobileOpen) && (
                <div className="overflow-hidden">
                  <div className="text-xs font-semibold text-[#1D1D1F] dark:text-[#F5F5F7] truncate">
                    {userLabel}
                  </div>
                  <div className="text-[10px] text-[#86868B] font-mono truncate">
                    {sessionLabel}
                  </div>
                </div>
              )}
            </div>
            {(!collapsed || mobileOpen) && (onSignOut || onNavigate) && (
              <button
                type="button"
                onClick={() => (onSignOut ? onSignOut() : onNavigate?.('login'))}
                className="text-[#86868B] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] p-1.5 rounded-lg hover:bg-black/5 dark:hover:bg-white/10 transition-colors cursor-pointer"
                title="Sign Out / Switch Account"
                aria-label="Sign Out / Switch Account"
              >
                <LogOut className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        </div>
      </aside>
    </>
  );
};
