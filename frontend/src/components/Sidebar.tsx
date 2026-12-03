import React from 'react';
import { motion } from 'motion/react';
import { 
  Database, 
  MessageSquare, 
  Sun, 
  Moon, 
  User, 
  ArrowLeft, 
  FileText, 
  LogOut,
  X
} from 'lucide-react';
import { useTheme } from './ThemeContext';

interface SidebarProps {
  activeTab: 'dashboard' | 'qa';
  setActiveTab: (tab: 'dashboard' | 'qa') => void;
  documentCount: number;
  onNavigate?: (route: 'landing' | 'login' | 'terms' | 'app') => void;
  mobileOpen?: boolean;
  onCloseMobile?: () => void;
  userLabel?: string;
  sessionLabel?: string;
  onSignOut?: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({
  activeTab,
  setActiveTab,
  documentCount,
  onNavigate,
  mobileOpen = false,
  onCloseMobile,
  userLabel = 'Account',
  sessionLabel = 'Active Session',
  onSignOut,
}) => {
  const { theme, toggleTheme } = useTheme();

  const handleTabClick = (tab: 'dashboard' | 'qa') => {
    setActiveTab(tab);
    onCloseMobile?.();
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
        className={`fixed inset-y-0 left-0 z-50 w-64 border-r border-[#D2D2D7]/50 dark:border-white/10 bg-[#F5F5F7] dark:bg-[#161617] flex flex-col justify-between shrink-0 select-none transition-transform duration-200 md:static md:translate-x-0 ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        {/* Brand & Navigation */}
        <div>
          <div className="p-5 border-b border-[#D2D2D7]/50 dark:border-white/10 flex items-center justify-between">
            <motion.button
              whileHover={{ scale: 1.02 }}
              whileTap={{ scale: 0.98 }}
              onClick={() => {
                onCloseMobile?.();
                onNavigate?.('landing');
              }}
              className="flex items-center gap-2.5 group text-left focus:outline-none cursor-pointer"
              title="Return to Product Overview"
            >
              <img
                src="/logo-icon.png"
                alt="DocSupport Logo"
                className="w-7 h-7 rounded-lg object-contain shadow-xs border border-black/10 dark:border-white/15"
              />
              <div>
                <h1 className="font-semibold text-sm tracking-tight text-[#1D1D1F] dark:text-[#F5F5F7]">
                  DocSupport
                </h1>
                <p className="text-[11px] text-[#86868B]">Enterprise Knowledge Base</p>
              </div>
            </motion.button>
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

          {/* Navigation items */}
          <div className="p-3 space-y-1">
            {onNavigate && (
              <motion.button
                whileHover={{ x: -2 }}
                onClick={() => {
                  onCloseMobile?.();
                  onNavigate('landing');
                }}
                className="w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium text-[#6E6E73] dark:text-[#A1A1A6] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] hover:bg-black/5 dark:hover:bg-white/5 transition-colors cursor-pointer"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                <span>Back to Overview</span>
              </motion.button>
            )}

            <div className="pt-1 pb-1">
              <div className="h-px bg-[#D2D2D7]/40 dark:bg-white/5 mx-2" />
            </div>

            <button
              onClick={() => handleTabClick('dashboard')}
              className={`relative w-full flex items-center justify-between px-3 py-2.5 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
                activeTab === 'dashboard'
                  ? 'text-[#1D1D1F] dark:text-[#F5F5F7] font-semibold'
                  : 'text-[#6E6E73] dark:text-[#A1A1A6] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7]'
              }`}
            >
              {activeTab === 'dashboard' && (
                <motion.div
                  layoutId="sidebarActivePill"
                  transition={{ type: 'spring', stiffness: 450, damping: 32 }}
                  className="absolute inset-0 bg-white dark:bg-[#2C2C2E] rounded-lg shadow-sm -z-10 border border-black/5 dark:border-white/10"
                />
              )}
              <div className="flex items-center gap-2.5 relative z-10">
                <Database className={`w-4 h-4 ${activeTab === 'dashboard' ? 'text-[#0071E3]' : 'text-[#86868B]'}`} />
                <span>Knowledge Base</span>
              </div>
              <span className="relative z-10 text-[11px] font-mono px-2 py-0.5 rounded-full bg-black/5 dark:bg-white/10 text-[#6E6E73] dark:text-[#A1A1A6]">
                {documentCount}
              </span>
            </button>

            <button
              onClick={() => handleTabClick('qa')}
              className={`relative w-full flex items-center justify-between px-3 py-2.5 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
                activeTab === 'qa'
                  ? 'text-[#1D1D1F] dark:text-[#F5F5F7] font-semibold'
                  : 'text-[#6E6E73] dark:text-[#A1A1A6] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7]'
              }`}
            >
              {activeTab === 'qa' && (
                <motion.div
                  layoutId="sidebarActivePill"
                  transition={{ type: 'spring', stiffness: 450, damping: 32 }}
                  className="absolute inset-0 bg-white dark:bg-[#2C2C2E] rounded-lg shadow-sm -z-10 border border-black/5 dark:border-white/10"
                />
              )}
              <div className="flex items-center gap-2.5 relative z-10">
                <MessageSquare className={`w-4 h-4 ${activeTab === 'qa' ? 'text-[#0071E3]' : 'text-[#86868B]'}`} />
                <span>Q&amp;A Workspace</span>
              </div>
            </button>
          </div>
        </div>

        {/* Footer / Controls */}
        <div className="p-3 border-t border-[#D2D2D7]/50 dark:border-white/10 space-y-2">
          {onNavigate && (
            <button
              onClick={() => {
                onCloseMobile?.();
                onNavigate('terms');
              }}
              className="w-full flex items-center justify-between px-3 py-1.5 rounded-lg text-[11px] font-medium text-[#86868B] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] hover:bg-black/5 dark:hover:bg-white/5 transition-colors cursor-pointer"
            >
              <div className="flex items-center gap-2">
                <FileText className="w-3.5 h-3.5" />
                <span>Terms &amp; Policies</span>
              </div>
            </button>
          )}

          {/* Theme Toggle Button */}
          <motion.button
            whileHover={{ scale: 1.01 }}
            whileTap={{ scale: 0.98 }}
            onClick={toggleTheme}
            className="w-full flex items-center justify-between px-3 py-2 rounded-lg text-xs font-medium border border-[#D2D2D7]/50 dark:border-white/10 bg-white dark:bg-[#1D1D1F] text-[#1D1D1F] dark:text-[#F5F5F7] hover:bg-[#FBFBFD] dark:hover:bg-[#2C2C2E] transition-all cursor-pointer shadow-xs"
          >
            <div className="flex items-center gap-2">
              {theme === 'dark' ? <Moon className="w-3.5 h-3.5 text-[#2997FF]" /> : <Sun className="w-3.5 h-3.5 text-[#FF9500]" />}
              <span>{theme === 'dark' ? 'Dark Theme' : 'Light Theme'}</span>
            </div>
            <span className="text-[10px] text-[#86868B] capitalize">{theme}</span>
          </motion.button>

          {/* User Card */}
          <div className="flex items-center justify-between px-3 py-2 rounded-xl bg-white dark:bg-[#1D1D1F] border border-[#D2D2D7]/50 dark:border-white/10 shadow-xs">
            <div className="flex items-center gap-2.5 overflow-hidden">
              <div className="w-7 h-7 rounded-lg bg-black/5 dark:bg-white/10 text-[#1D1D1F] dark:text-[#F5F5F7] flex items-center justify-center font-bold text-xs shrink-0">
                <User className="w-3.5 h-3.5" />
              </div>
              <div className="overflow-hidden">
                <div className="text-xs font-semibold text-[#1D1D1F] dark:text-[#F5F5F7] truncate">
                  {userLabel}
                </div>
                <div className="text-[10px] text-[#86868B] font-mono truncate">
                  {sessionLabel}
                </div>
              </div>
            </div>
            {(onSignOut || onNavigate) && (
              <motion.button
                whileHover={{ scale: 1.1 }}
                whileTap={{ scale: 0.9 }}
                onClick={() => (onSignOut ? onSignOut() : onNavigate?.('login'))}
                className="text-[#86868B] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] p-1 rounded-md transition-colors cursor-pointer"
                title="Sign Out / Switch Account"
              >
                <LogOut className="w-3.5 h-3.5" />
              </motion.button>
            )}
          </div>
        </div>
      </aside>
    </>
  );
};
