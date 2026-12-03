import React, { useEffect } from 'react';
import ReactDOM from 'react-dom/client';
import { ClerkProvider, useAuth, useUser } from '@clerk/clerk-react';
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
function ClerkAuthBridge() {
  const { getToken, signOut, isSignedIn, userId } = useAuth();
  const { user } = useUser();

  useEffect(() => {
    setAuthTokenGetter(async () => {
      try {
        return await getToken();
      } catch {
        return null;
      }
    });
  }, [getToken]);

  const userLabel = isSignedIn
    ? user?.fullName ||
      user?.username ||
      user?.firstName ||
      user?.primaryEmailAddress?.emailAddress ||
      userId ||
      'Signed In User'
    : 'Guest Mode';

  const sessionLabel = isSignedIn
    ? user?.primaryEmailAddress?.emailAddress || user?.id || userId || 'Clerk Session'
    : 'Not signed in';

  return (
    <App
      clerkEnabled={true}
      userLabel={userLabel}
      sessionLabel={sessionLabel}
      userAvatarUrl={isSignedIn ? user?.imageUrl : undefined}
      onClerkSignOut={() => signOut()}
    />
  );
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ErrorBoundary>
      <ThemeProvider>
        {isClerkConfigured ? (
          <ClerkProvider publishableKey={clerkPubKey}>
            <ClerkAuthBridge />
          </ClerkProvider>
        ) : (
          <App clerkEnabled={false} />
        )}
      </ThemeProvider>
    </ErrorBoundary>
  </React.StrictMode>
);
