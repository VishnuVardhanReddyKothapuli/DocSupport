import React, { useState, useEffect } from 'react';
import { motion } from 'motion/react';
import { SignIn, useAuth } from '@clerk/clerk-react';
import {
  ArrowRight,
  ArrowLeft,
  ShieldCheck,
  Terminal,
} from 'lucide-react';
import { Navbar } from './Navbar';
import { Footer } from './Footer';
import { AmbientGlow, FloatingGridPattern } from './ui/ambient-glow';
import { MotionButton } from './ui/button';

interface LoginPageProps {
  onNavigate: (route: 'landing' | 'login' | 'terms' | 'app') => void;
  onLoginSuccess: (userId: string) => void;
  clerkEnabled?: boolean;
}

function ClerkSignInPanel({ onSignedIn }: { onSignedIn: () => void }) {
  const { isLoaded, isSignedIn } = useAuth();

  useEffect(() => {
    if (isLoaded && isSignedIn) {
      onSignedIn();
    }
  }, [isLoaded, isSignedIn, onSignedIn]);

  if (!isLoaded || isSignedIn) {
    return (
      <div className="py-12 text-xs text-[#86868B]">
        {isSignedIn ? 'Redirecting to workspace...' : 'Loading sign-in...'}
      </div>
    );
  }

  const appRedirectUrl = `${window.location.origin}/#/app`;
  return (
    <div className="flex justify-center">
      <SignIn
        routing="hash"
        forceRedirectUrl={appRedirectUrl}
        fallbackRedirectUrl={appRedirectUrl}
        signUpForceRedirectUrl={appRedirectUrl}
        signUpFallbackRedirectUrl={appRedirectUrl}
      />
    </div>
  );
}

export const LoginPage: React.FC<LoginPageProps> = ({
  onNavigate,
  onLoginSuccess,
  clerkEnabled = false,
}) => {
  const [demoWorkspaceId, setDemoWorkspaceId] = useState('user_enterprise_demo');

  const handleDemoLogin = (e: React.FormEvent) => {
    e.preventDefault();
    const id = demoWorkspaceId.trim() || 'user_enterprise_demo';
    onLoginSuccess(id);
    onNavigate('app');
  };

  return (
    <div className="relative min-h-screen bg-[#FBFBFD] dark:bg-[#000000] text-[#1D1D1F] dark:text-[#F5F5F7] transition-colors duration-200 flex flex-col justify-between overflow-x-hidden">
      <AmbientGlow />
      <FloatingGridPattern />

      <Navbar currentRoute="login" onNavigate={onNavigate} />

      <main className="flex-1 flex items-center justify-center px-6 py-16 md:py-24 relative z-10">
        <motion.div
          initial={{ opacity: 0, y: 20, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
          className="w-full max-w-[440px] mx-auto text-center"
        >
          {/* Subtle Brand Identifier */}
          <div className="mb-8">
            <motion.button
              whileHover={{ x: -3 }}
              onClick={() => onNavigate('landing')}
              className="inline-flex items-center gap-1.5 text-xs text-[#86868B] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] transition-colors mb-6 group cursor-pointer"
            >
              <ArrowLeft className="w-3.5 h-3.5 group-hover:-translate-x-0.5 transition-transform" />
              <span>Back to Overview</span>
            </motion.button>

            <motion.img
              initial={{ scale: 0.8, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              transition={{ delay: 0.1, duration: 0.4 }}
              src="/logo-icon.png"
              alt="DocSupport Logo"
              className="w-12 h-12 rounded-2xl object-contain mx-auto mb-4 shadow-subtle border border-black/10 dark:border-white/15"
            />

            <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-[#1D1D1F] dark:text-[#F5F5F7]">
              {clerkEnabled ? 'Sign in to DocSupport' : 'Local Demo Workspace'}
            </h1>
            <p className="mt-2 text-xs sm:text-sm text-[#6E6E73] dark:text-[#A1A1A6]">
              {clerkEnabled
                ? 'Authenticate with your Clerk account to access your tenant-isolated knowledge base.'
                : 'Clerk is not configured in this local environment. Launch with a local development workspace ID.'}
            </p>
          </div>

          {clerkEnabled ? (
            <ClerkSignInPanel onSignedIn={() => onNavigate('app')} />
          ) : (
            <div className="bg-[#FFFFFF] dark:bg-[#161617] border border-[#D2D2D7]/70 dark:border-white/10 rounded-2xl sm:rounded-3xl p-7 md:p-8 shadow-elevated text-left">
              <div className="mb-5 p-3.5 rounded-xl bg-[#0071E3]/10 border border-[#0071E3]/20 text-xs flex items-start gap-2.5 text-[#1D1D1F] dark:text-[#F5F5F7]">
                <Terminal className="w-4 h-4 text-[#0071E3] shrink-0 mt-0.5" />
                <div>
                  <span className="font-semibold">Development Mode:</span> Ensure{' '}
                  <code className="font-mono text-[11px]">ALLOW_DEMO_AUTH=true</code> is set in your backend{' '}
                  <code className="font-mono text-[11px]">.env</code>.
                </div>
              </div>

              <form onSubmit={handleDemoLogin} className="space-y-4">
                <div>
                  <label
                    htmlFor="demo-workspace-id"
                    className="block text-xs font-semibold text-[#1D1D1F] dark:text-[#F5F5F7] mb-1.5"
                  >
                    Local Workspace User ID
                  </label>
                  <input
                    id="demo-workspace-id"
                    type="text"
                    value={demoWorkspaceId}
                    onChange={(e) => setDemoWorkspaceId(e.target.value)}
                    placeholder="user_enterprise_demo"
                    className="w-full px-3.5 py-2.5 rounded-xl border border-[#D2D2D7] dark:border-white/15 bg-[#FBFBFD] dark:bg-[#111112] text-sm font-mono text-[#1D1D1F] dark:text-[#F5F5F7] placeholder-[#86868B] focus:outline-none focus:border-[#0071E3] transition-colors"
                  />
                </div>

                <MotionButton
                  type="submit"
                  variant="default"
                  size="pill"
                  className="w-full py-3 text-xs font-medium gap-2 shadow-sm"
                >
                  <ShieldCheck className="w-4 h-4" />
                  <span>Enter Local Workspace</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </MotionButton>
              </form>
            </div>
          )}

          {/* Legal Footnote */}
          <p className="mt-8 text-[11px] text-[#86868B] dark:text-[#A1A1A6] leading-relaxed">
            By continuing, you agree to our{' '}
            <button
              onClick={() => onNavigate('terms')}
              className="text-[#0071E3] hover:underline cursor-pointer"
            >
              Terms &amp; Conditions
            </button>
            . Your uploaded documents and vector embeddings are protected under strict tenant isolation.
          </p>
        </motion.div>
      </main>

      <Footer onNavigate={onNavigate} />
    </div>
  );
};
