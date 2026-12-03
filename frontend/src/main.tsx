import React, { useEffect } from 'react';
import ReactDOM from 'react-dom/client';
import { ClerkProvider, useAuth } from '@clerk/clerk-react';
import App from './App';
import { ThemeProvider } from './components/ThemeContext';
import { ErrorBoundary } from './components/ErrorBoundary';
import { setAuthTokenGetter } from './api/apiClient';
import './index.css';

const clerkPubKey = (import.meta.env.VITE_CLERK_PUBLISHABLE_KEY || '').trim();
export const isClerkConfigured =
  (clerkPubKey.startsWith('pk_test_') || clerkPubKey.startsWith('pk_live_')) &&
  !clerkPubKey.includes('...');

// Component to bind Clerk auth token to apiClient
function ClerkAuthBridge({ children }: { children: React.ReactNode }) {
  const { getToken } = useAuth();

  useEffect(() => {
    setAuthTokenGetter(async () => {
      try {
        return await getToken();
      } catch {
        return null;
      }
    });
  }, [getToken]);

  return <>{children}</>;
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ErrorBoundary>
      <ThemeProvider>
        {isClerkConfigured ? (
          <ClerkProvider publishableKey={clerkPubKey}>
            <ClerkAuthBridge>
              <App clerkEnabled={true} />
            </ClerkAuthBridge>
          </ClerkProvider>
        ) : (
          <App clerkEnabled={false} />
        )}
      </ThemeProvider>
    </ErrorBoundary>
  </React.StrictMode>
);
