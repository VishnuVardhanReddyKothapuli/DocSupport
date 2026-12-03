import React, { useState } from 'react';
import ReactMarkdown from 'react-markdown';
import { motion, AnimatePresence } from 'motion/react';
import { Citation } from '../api/queryResponse';
import {
  ShieldAlert,
  FileText,
  Globe,
  Video,
  ChevronDown,
  Copy,
  Check,
  Clock,
  Quote,
  RotateCcw,
  ThumbsUp,
  ThumbsDown,
} from 'lucide-react';

export interface Message {
  id: string;
  sender: 'user' | 'assistant';
  content: string;
  timestamp: string;
  citations?: Citation[];
  abstained?: boolean;
  abstentionReason?: string | null;
  latencyMs?: number;
  llmProvider?: string | null;
  llmModel?: string | null;
  isError?: boolean;
  retryQuery?: string;
}

interface ChatMessageProps {
  message: Message;
  onSelectCitation?: (citation: Citation) => void;
  onRegenerate?: () => void;
  onRetry?: (query: string) => void;
}

const CodeBlock: React.FC<{ className?: string; children?: React.ReactNode }> = ({
  className,
  children,
}) => {
  const [copiedCode, setCopiedCode] = useState(false);
  const match = /language-(\w+)/.exec(className || '');
  const language = match ? match[1] : 'code';
  const codeText = String(children ?? '').replace(/\n$/, '');
  const isInline = !className && !codeText.includes('\n');

  if (isInline) {
    return (
      <code className="px-1.5 py-0.5 rounded-md bg-black/[0.06] dark:bg-white/[0.1] text-[#1D1D1F] dark:text-[#F5F5F7] font-mono text-[12.5px]">
        {children}
      </code>
    );
  }

  const handleCopyCode = async () => {
    try {
      await navigator.clipboard.writeText(codeText);
      setCopiedCode(true);
      setTimeout(() => setCopiedCode(false), 1800);
    } catch {
      // Ignore clipboard errors in restricted contexts
    }
  };

  return (
    <div className="my-3 rounded-xl overflow-hidden border border-[#E5E5EA] dark:border-white/10 bg-[#F5F5F7] dark:bg-[#111113]">
      <div className="flex items-center justify-between px-3.5 py-1.5 bg-black/[0.03] dark:bg-white/[0.04] border-b border-[#E5E5EA] dark:border-white/10 text-[11px] font-mono text-[#6E6E73] dark:text-[#A1A1A6]">
        <span>{language}</span>
        <button
          type="button"
          onClick={handleCopyCode}
          className="inline-flex items-center gap-1 hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] transition-colors cursor-pointer"
        >
          {copiedCode ? (
            <>
              <Check className="w-3 h-3 text-emerald-500" />
              <span>Copied</span>
            </>
          ) : (
            <>
              <Copy className="w-3 h-3" />
              <span>Copy</span>
            </>
          )}
        </button>
      </div>
      <pre className="p-3.5 overflow-x-auto text-[12.5px] leading-relaxed font-mono text-[#1D1D1F] dark:text-[#F5F5F7]">
        <code>{codeText}</code>
      </pre>
    </div>
  );
};

export const ChatMessage: React.FC<ChatMessageProps> = ({
  message,
  onSelectCitation,
  onRegenerate,
  onRetry,
}) => {
  const isUser = message.sender === 'user';
  const [copied, setCopied] = useState(false);
  const [feedback, setFeedback] = useState<'up' | 'down' | null>(null);
  const [expandedCitationId, setExpandedCitationId] = useState<string | null>(null);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Ignore clipboard permission errors in restricted contexts
    }
  };

  const toggleCitation = (id: string) => {
    setExpandedCitationId((prev) => (prev === id ? null : id));
  };

  const getSourceIcon = (citation: Citation) => {
    if (citation.page_number) {
      return <FileText className="w-3.5 h-3.5 text-[#0071E3]" />;
    }
    if (citation.url?.includes('youtube') || citation.url?.includes('youtu.be')) {
      return <Video className="w-3.5 h-3.5 text-[#0071E3]" />;
    }
    if (citation.url) {
      return <Globe className="w-3.5 h-3.5 text-[#0071E3]" />;
    }
    return <FileText className="w-3.5 h-3.5 text-[#0071E3]" />;
  };

  if (isUser) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.2 }}
        className="flex justify-end w-full py-2"
      >
        <div className="max-w-[82%] sm:max-w-[75%] rounded-3xl rounded-tr-md px-4.5 py-3 bg-[#F4F4F5] dark:bg-[#27272A] text-[#1D1D1F] dark:text-[#F5F5F7] text-[14.5px] leading-relaxed">
          <p className="whitespace-pre-wrap break-words">{message.content}</p>
        </div>
      </motion.div>
    );
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.22 }}
      className="group flex items-start gap-3.5 w-full py-3"
    >
      {/* Assistant Avatar */}
      <div className="w-7 h-7 rounded-full overflow-hidden border border-[#E5E5EA] dark:border-white/15 bg-white dark:bg-[#1C1C1E] shrink-0 mt-0.5 flex items-center justify-center">
        <img
          src="/logo-icon.png"
          alt="DocSupport"
          className="w-5 h-5 object-contain"
        />
      </div>

      {/* Assistant Body (clean, cardless ChatGPT-style) */}
      <div className="flex-1 min-w-0 space-y-3">
        {/* Abstention / Guardrail Banner */}
        {message.abstained && (
          <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/25 flex items-start gap-2.5">
            <ShieldAlert className="w-4 h-4 text-amber-500 shrink-0 mt-0.5" />
            <div className="text-xs">
              <div className="font-semibold text-amber-600 dark:text-amber-400">
                Dual Guardrail: Model Abstained
              </div>
              <div className="text-[#6E6E73] dark:text-[#A1A1A6] mt-0.5 leading-relaxed">
                {message.abstentionReason ||
                  'The answer is absent or ambiguous in the provided source chunks.'}
              </div>
            </div>
          </div>
        )}

        {/* Markdown Content */}
        <div className="prose prose-sm dark:prose-invert max-w-none text-[14.5px] leading-[1.7] text-[#1D1D1F] dark:text-[#ECECEC] prose-headings:font-semibold prose-headings:tracking-tight prose-p:my-2 prose-ul:my-2 prose-ol:my-2 prose-li:my-0.5 prose-table:text-xs prose-th:px-3 prose-th:py-2 prose-td:px-3 prose-td:py-2 prose-th:border prose-td:border prose-th:border-[#E5E5EA] dark:prose-th:border-white/10 prose-td:border-[#E5E5EA] dark:prose-td:border-white/10">
          <ReactMarkdown
            components={{
              code: ({ className, children }) => (
                <CodeBlock className={className}>{children}</CodeBlock>
              ),
              pre: ({ children }) => <>{children}</>,
            }}
          >
            {message.content}
          </ReactMarkdown>
        </div>

        {/* Citations Drawer */}
        {message.citations && message.citations.length > 0 && (
          <div className="pt-2">
            <div className="text-[11px] font-mono uppercase tracking-wider text-[#86868B] flex items-center gap-1.5 mb-2">
              <Quote className="w-3 h-3 text-[#0071E3]" />
              <span>Sources ({message.citations.length})</span>
            </div>

            <div className="space-y-1.5">
              {message.citations.map((c, idx) => {
                const isExpanded = expandedCitationId === c.id;
                return (
                  <div
                    key={c.id || idx}
                    className="rounded-xl border border-[#E5E5EA] dark:border-white/10 bg-[#F9F9FB] dark:bg-[#161618] overflow-hidden text-xs"
                  >
                    <button
                      type="button"
                      aria-expanded={isExpanded}
                      onClick={() => {
                        toggleCitation(c.id);
                        onSelectCitation?.(c);
                      }}
                      className="w-full text-left flex items-center justify-between px-3 py-2 cursor-pointer hover:bg-black/[0.03] dark:hover:bg-white/[0.04] transition-colors"
                    >
                      <div className="flex items-center gap-2 overflow-hidden pr-2">
                        <span className="w-4 h-4 rounded bg-[#0071E3]/12 text-[#0071E3] font-mono font-semibold flex items-center justify-center text-[10px] shrink-0">
                          {idx + 1}
                        </span>
                        <div className="flex items-center gap-1.5 truncate text-[#1D1D1F] dark:text-[#F5F5F7] font-medium">
                          {getSourceIcon(c)}
                          <span className="truncate">
                            {c.file_path || c.url || 'Source Document'}
                          </span>
                        </div>
                        {c.page_number && (
                          <span className="text-[10px] text-[#86868B] font-mono shrink-0">
                            p.{c.page_number}
                          </span>
                        )}
                        {c.line_start && !c.page_number && (
                          <span className="text-[10px] text-[#86868B] font-mono shrink-0">
                            L{c.line_start}
                            {c.line_end ? `-${c.line_end}` : ''}
                          </span>
                        )}
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        <span className="text-[10px] font-mono text-[#6E6E73] dark:text-[#A1A1A6]">
                          {(c.similarity * 100).toFixed(1)}%
                        </span>
                        <ChevronDown
                          className={`w-3.5 h-3.5 text-[#86868B] transition-transform duration-200 ${
                            isExpanded ? 'rotate-180' : ''
                          }`}
                        />
                      </div>
                    </button>

                    <AnimatePresence>
                      {isExpanded && (
                        <motion.div
                          initial={{ opacity: 0, height: 0 }}
                          animate={{ opacity: 1, height: 'auto' }}
                          exit={{ opacity: 0, height: 0 }}
                          transition={{ duration: 0.2 }}
                          className="overflow-hidden"
                        >
                          <div className="px-3.5 py-2.5 bg-white dark:bg-[#0D0D0F] border-t border-[#E5E5EA] dark:border-white/10 font-mono text-[11px] leading-relaxed text-[#1D1D1F] dark:text-[#D4D4D8] whitespace-pre-wrap">
                            {c.content}
                          </div>
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Action & Metadata Row */}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <div className="flex items-center gap-1 text-[#86868B]">
            <button
              type="button"
              onClick={handleCopy}
              className="p-1.5 rounded-lg hover:bg-black/5 dark:hover:bg-white/10 hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] transition-colors cursor-pointer"
              title="Copy response"
              aria-label="Copy response"
            >
              {copied ? (
                <Check className="w-3.5 h-3.5 text-emerald-500" />
              ) : (
                <Copy className="w-3.5 h-3.5" />
              )}
            </button>

            {onRegenerate && !message.isError && (
              <button
                type="button"
                onClick={onRegenerate}
                className="p-1.5 rounded-lg hover:bg-black/5 dark:hover:bg-white/10 hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] transition-colors cursor-pointer"
                title="Regenerate response"
                aria-label="Regenerate response"
              >
                <RotateCcw className="w-3.5 h-3.5" />
              </button>
            )}

            {message.isError && message.retryQuery && onRetry && (
              <button
                type="button"
                onClick={() => onRetry(message.retryQuery!)}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-medium bg-rose-500/10 text-rose-600 dark:text-rose-400 hover:bg-rose-500/20 transition-colors cursor-pointer"
              >
                <RotateCcw className="w-3 h-3" />
                <span>Retry</span>
              </button>
            )}

            <button
              type="button"
              onClick={() => setFeedback((f) => (f === 'up' ? null : 'up'))}
              className={`p-1.5 rounded-lg hover:bg-black/5 dark:hover:bg-white/10 transition-colors cursor-pointer ${
                feedback === 'up'
                  ? 'text-emerald-500'
                  : 'hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7]'
              }`}
              title="Helpful response"
              aria-label="Helpful response"
            >
              <ThumbsUp className="w-3.5 h-3.5" />
            </button>

            <button
              type="button"
              onClick={() => setFeedback((f) => (f === 'down' ? null : 'down'))}
              className={`p-1.5 rounded-lg hover:bg-black/5 dark:hover:bg-white/10 transition-colors cursor-pointer ${
                feedback === 'down'
                  ? 'text-rose-500'
                  : 'hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7]'
              }`}
              title="Needs improvement"
              aria-label="Needs improvement"
            >
              <ThumbsDown className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="flex items-center gap-2 text-[10.5px] font-mono text-[#86868B]">
            {message.llmProvider && message.llmProvider !== 'unavailable' && (
              <span>
                {message.llmProvider}
                {message.llmModel ? ` · ${message.llmModel}` : ''}
              </span>
            )}
            {message.latencyMs !== undefined && message.latencyMs > 0 && (
              <span className="inline-flex items-center gap-1">
                <Clock className="w-2.5 h-2.5" />
                {message.latencyMs}ms
              </span>
            )}
          </div>
        </div>
      </div>
    </motion.div>
  );
};
