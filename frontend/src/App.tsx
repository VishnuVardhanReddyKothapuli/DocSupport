import React, { useState, useEffect, useCallback } from 'react';
import { Menu } from 'lucide-react';
import { Sidebar } from './components/Sidebar';
import { Dashboard } from './components/Dashboard';
import { QAWorkspace } from './components/QAWorkspace';
import { UploadModal } from './components/UploadModal';
import { LandingPage } from './components/LandingPage';
import { LoginPage } from './components/LoginPage';
import { TermsPage } from './components/TermsPage';
import { Message } from './components/ChatMessage';
import { fetchDocuments, deleteDocument, DocumentItem } from './api/sourceIngestion';
import { extractApiError } from './api/apiClient';

type Route = 'landing' | 'login' | 'terms' | 'app';

function getInitialRoute(): Route {
  if (typeof window === 'undefined') return 'landing';
  const hash = window.location.hash.toLowerCase().split('?')[0];
  if (hash === '#/login' || hash.startsWith('#/login/') || hash === '#login') return 'login';
  if (hash === '#/terms' || hash.startsWith('#/terms/') || hash === '#terms') return 'terms';
  if (hash === '#/app' || hash.startsWith('#/app/') || hash === '#app') return 'app';
  return 'landing';
}

export function App({
  clerkEnabled = false,
  onClerkSignOut,
}: {
  clerkEnabled?: boolean;
  onClerkSignOut?: () => Promise<void> | void;
}) {
  const [currentRoute, setCurrentRoute] = useState<Route>(getInitialRoute);
  const [activeTab, setActiveTab] = useState<'dashboard' | 'qa'>('dashboard');
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [selectedDoc, setSelectedDoc] = useState<DocumentItem | null>(null);
  const [messagesByDocId, setMessagesByDocId] = useState<Record<string, Message[]>>({});
  const [isUploadOpen, setIsUploadOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);
  const [toastError, setToastError] = useState<string | null>(null);

  // Sync route with window.location.hash
  const navigateTo = (route: Route) => {
    setCurrentRoute(route);
    if (route === 'landing') {
      window.location.hash = '#/';
    } else {
      window.location.hash = `#/${route}`;
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  useEffect(() => {
    const handleHashChange = () => {
      setCurrentRoute(getInitialRoute());
    };
    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  const loadDocs = useCallback(async () => {
    try {
      setLoading(true);
      const docs = await fetchDocuments();
      setDocuments(docs);

      setSelectedDoc((prevSelected) => {
        if (prevSelected) {
          const updated = docs.find((d) => d.id === prevSelected.id);
          if (updated) return updated;
        }
        return docs.find((d) => d.status === 'COMPLETED') || null;
      });
    } catch (err) {
      console.error('Failed to load documents:', err);
    } finally {
      setLoading(false);
    }
  }, []);

  // Only fetch documents when entering the authenticated workspace
  useEffect(() => {
    if (currentRoute === 'app') {
      loadDocs();
    }
  }, [currentRoute, loadDocs]);

  const hasActiveJobs = documents.some(
    (d) => d.status === 'PENDING' || d.status === 'PROCESSING'
  );

  // Poll while any document is in PENDING or PROCESSING state
  useEffect(() => {
    if (currentRoute !== 'app' || !hasActiveJobs) return;

    const interval = setInterval(() => {
      fetchDocuments()
        .then((updated) => {
          setDocuments(updated);
          setSelectedDoc((prev) =>
            prev ? updated.find((d) => d.id === prev.id) || prev : prev
          );
        })
        .catch(console.error);
    }, 3000);

    return () => clearInterval(interval);
  }, [currentRoute, hasActiveJobs]);

  const confirmDelete = async () => {
    if (!pendingDeleteId) return;
    const id = pendingDeleteId;
    setPendingDeleteId(null);
    try {
      await deleteDocument(id);
      setDocuments((prev) => prev.filter((d) => d.id !== id));
      if (selectedDoc?.id === id) {
        setSelectedDoc(null);
      }
    } catch (err) {
      setToastError(extractApiError(err, 'Failed to delete document'));
    }
  };

  const handleSelectForQA = (doc: DocumentItem) => {
    setSelectedDoc(doc);
    setActiveTab('qa');
  };

  const currentMessages = selectedDoc ? messagesByDocId[selectedDoc.id] || [] : [];
  const updateCurrentMessages = (updater: (prev: Message[]) => Message[]) => {
    if (!selectedDoc) return;
    const docId = selectedDoc.id;
    setMessagesByDocId((prev) => ({
      ...prev,
      [docId]: updater(prev[docId] || []),
    }));
  };

  // Route Views
  if (currentRoute === 'landing') {
    return <LandingPage onNavigate={navigateTo} />;
  }

  if (currentRoute === 'login') {
    return (
      <LoginPage
        onNavigate={navigateTo}
        clerkEnabled={clerkEnabled}
        onLoginSuccess={(_userId) => {
          navigateTo('app');
        }}
      />
    );
  }

  if (currentRoute === 'terms') {
    return <TermsPage onNavigate={navigateTo} />;
  }

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#FBFBFD] dark:bg-[#000000] text-[#1D1D1F] dark:text-[#F5F5F7] transition-colors duration-200">
      {/* Left Sidebar (drawer on mobile, fixed column on md+) */}
      <Sidebar
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        documentCount={documents.length}
        onNavigate={navigateTo}
        onSignOut={
          clerkEnabled && onClerkSignOut
            ? async () => {
                await onClerkSignOut();
                navigateTo('landing');
              }
            : undefined
        }
        mobileOpen={mobileSidebarOpen}
        onCloseMobile={() => setMobileSidebarOpen(false)}
        userLabel={clerkEnabled ? 'Authenticated User' : 'Local Demo'}
        sessionLabel={clerkEnabled ? 'Clerk JWT' : 'Dev Session'}
      />

      {/* Main Content Area */}
      <main className="flex-1 flex flex-col h-full min-w-0 overflow-hidden bg-white dark:bg-[#000000]">
        {/* Mobile Header */}
        <div className="md:hidden flex items-center justify-between px-4 py-3 border-b border-[#D2D2D7]/50 dark:border-white/10 bg-[#F5F5F7] dark:bg-[#161617]">
          <button
            type="button"
            onClick={() => setMobileSidebarOpen(true)}
            aria-label="Open navigation menu"
            className="p-1.5 rounded-lg text-[#1D1D1F] dark:text-[#F5F5F7] hover:bg-black/5 dark:hover:bg-white/10"
          >
            <Menu className="w-5 h-5" />
          </button>
          <span className="text-xs font-semibold">
            {activeTab === 'dashboard' ? 'Knowledge Base' : 'Q&A Workspace'}
          </span>
          <div className="w-8" />
        </div>

        {toastError && (
          <div className="mx-4 mt-3 px-4 py-2.5 rounded-xl bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-900/40 text-rose-600 dark:text-rose-400 text-xs flex items-center justify-between">
            <span>{toastError}</span>
            <button
              type="button"
              onClick={() => setToastError(null)}
              className="ml-3 font-semibold hover:underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {activeTab === 'dashboard' ? (
          <Dashboard
            documents={documents}
            loading={loading}
            onRefresh={loadDocs}
            onOpenUpload={() => setIsUploadOpen(true)}
            onDeleteDocument={(id) => setPendingDeleteId(id)}
            onSelectForQA={handleSelectForQA}
          />
        ) : (
          <QAWorkspace
            documents={documents}
            selectedDoc={selectedDoc}
            onSelectDoc={(d) => setSelectedDoc(d)}
            onSwitchToDashboard={() => setActiveTab('dashboard')}
            messages={currentMessages}
            onUpdateMessages={updateCurrentMessages}
          />
        )}
      </main>

      {/* In-app Delete Confirmation Modal */}
      {pendingDeleteId && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60 backdrop-blur-xs"
          role="dialog"
          aria-modal="true"
          aria-label="Confirm deletion"
        >
          <div className="bg-white dark:bg-[#161617] border border-[#D2D2D7]/70 dark:border-white/10 rounded-2xl max-w-sm w-full p-6 space-y-4 shadow-2xl">
            <h3 className="text-sm font-semibold">Delete Knowledge Source?</h3>
            <p className="text-xs text-[#6E6E73] dark:text-[#A1A1A6] leading-relaxed">
              All associated vector chunks and metadata will be permanently removed.
            </p>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setPendingDeleteId(null)}
                className="px-4 py-2 rounded-full text-xs font-medium text-[#6E6E73] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={confirmDelete}
                className="px-4 py-2 rounded-full text-xs font-medium bg-[#FF3B30] text-white hover:opacity-90 cursor-pointer"
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Upload Source Modal */}
      <UploadModal
        isOpen={isUploadOpen}
        onClose={() => setIsUploadOpen(false)}
        onSuccess={(newDoc) => {
          setDocuments((prev) => [newDoc, ...prev]);
          if (newDoc.status === 'COMPLETED') {
            setSelectedDoc(newDoc);
          }
        }}
      />
    </div>
  );
}

export default App;
