import React, { useState, useRef, useEffect } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import {
  ArrowUp,
  Database,
  FileText,
  Quote,
  Sparkles,
  Paperclip,
  PanelRight,
  X,
  Loader2,
  Plus,
} from 'lucide-react';
import { DocumentItem } from '../api/sourceIngestion';
import { queryKnowledge, Citation } from '../api/queryResponse';
import { extractApiError } from '../api/apiClient';
import { ChatMessage, Message } from './ChatMessage';
import { Badge } from './ui/badge';

interface QAWorkspaceProps {
  documents: DocumentItem[];
  selectedDoc: DocumentItem | null;
  onSelectDoc: (doc: DocumentItem) => void;
  onSwitchToDashboard: () => void;
  onOpenUpload: () => void;
  messages: Message[];
  onUpdateMessages: (updater: (prev: Message[]) => Message[]) => void;
}

export const QAWorkspace: React.FC<QAWorkspaceProps> = ({
  documents,
  selectedDoc,
  onSelectDoc,
  onSwitchToDashboard,
  onOpenUpload,
  messages,
  onUpdateMessages,
}) => {
  const [inputQuery, setInputQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [selectedCitation, setSelectedCitation] = useState<Citation | null>(null);
  const [topK, setTopK] = useState(5);
  const [preferredProvider, setPreferredProvider] = useState<'auto' | 'groq' | 'gemini'>('auto');
  const [showInspector, setShowInspector] = useState(false);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const completedDocs = documents.filter((d) => d.status === 'COMPLETED');

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, loading]);

  // Auto-resize textarea height
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 176)}px`;
  }, [inputQuery]);

  const executeQuery = async (queryText: string, appendUserMessage = true) => {
    const trimmed = queryText.trim();
    if (trimmed.length < 2 || !selectedDoc || loading) return;

    if (appendUserMessage) {
      const userMsg: Message = {
        id: `user-${Date.now()}`,
        sender: 'user',
        content: trimmed,
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      };
      onUpdateMessages((prev) => [...prev, userMsg]);
      setInputQuery('');
    }

    setLoading(true);

    try {
      const response = await queryKnowledge(
        selectedDoc.id,
        trimmed,
        topK,
        preferredProvider === 'auto' ? undefined : preferredProvider
      );

      const assistantMsg: Message = {
        id: `assistant-${Date.now()}`,
        sender: 'assistant',
        content: response.answer,
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        citations: response.citations,
        abstained: response.abstained,
        abstentionReason: response.abstention_reason,
        latencyMs: response.latency_ms,
        llmProvider: response.llm_provider,
        llmModel: response.llm_model,
      };

      onUpdateMessages((prev) => [...prev, assistantMsg]);
      if (response.citations && response.citations.length > 0) {
        setSelectedCitation(response.citations[0]);
      }
    } catch (err: unknown) {
      const errMsg: Message = {
        id: `assistant-err-${Date.now()}`,
        sender: 'assistant',
        content: `Error executing query: ${extractApiError(err, 'Request failed')}`,
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        abstained: true,
        abstentionReason: 'System communication failure',
        isError: true,
        retryQuery: trimmed,
      };
      onUpdateMessages((prev) => [...prev, errMsg]);
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    executeQuery(inputQuery, true);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  };

  const handleRegenerate = (assistantIdx: number) => {
    // Find the nearest preceding user message
    for (let i = assistantIdx - 1; i >= 0; i--) {
      if (messages[i].sender === 'user') {
        executeQuery(messages[i].content, false);
        return;
      }
    }
  };

  // Collect citations from latest assistant message for quick inspection
  const latestCitations =
    [...messages].reverse().find((m) => m.sender === 'assistant' && m.citations?.length)
      ?.citations || [];

  return (
    <div className="flex-1 flex h-full min-h-0 overflow-hidden bg-white dark:bg-[#0D0D0D] text-[#1D1D1F] dark:text-[#ECECEC] relative">
      {/* Main Chat Column */}
      <div className="flex-1 flex flex-col min-w-0 min-h-0 overflow-hidden">
        {/* Minimal ChatGPT-style Top Bar */}
        <header className="h-13 px-4 sm:px-6 border-b border-[#E5E5EA]/70 dark:border-white/[0.08] flex items-center justify-between gap-3 shrink-0 bg-white/80 dark:bg-[#0D0D0D]/80 backdrop-blur-sm">
          <div className="flex items-center gap-2 min-w-0">
            <select
              aria-label="Select knowledge source"
              value={selectedDoc?.id || ''}
              onChange={(e) => {
                const found = documents.find((d) => d.id === e.target.value);
                if (found) {
                  onSelectDoc(found);
                  setSelectedCitation(null);
                }
              }}
              className="px-2.5 py-1.5 rounded-xl text-xs font-medium border border-transparent hover:border-[#E5E5EA] dark:hover:border-white/15 bg-[#F4F4F5] dark:bg-[#1C1C1E] text-[#1D1D1F] dark:text-[#F5F5F7] focus:outline-none focus:border-[#0071E3] max-w-[220px] sm:max-w-xs truncate cursor-pointer transition-colors"
            >
              {completedDocs.length === 0 && <option value="">No ready sources</option>}
              {completedDocs.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.original_name}
                </option>
              ))}
            </select>

            {selectedDoc && (
              <span className="hidden sm:inline-flex text-[11px] font-mono text-[#86868B] px-2 py-0.5 rounded-md bg-black/[0.04] dark:bg-white/[0.06]">
                {selectedDoc.chunk_count} chunks
              </span>
            )}

            <button
              type="button"
              onClick={onOpenUpload}
              title="Add knowledge source"
              aria-label="Add knowledge source"
              className="p-1.5 rounded-lg text-[#6E6E73] dark:text-[#A1A1A6] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] hover:bg-black/5 dark:hover:bg-white/10 transition-colors cursor-pointer"
            >
              <Plus className="w-4 h-4" />
            </button>
          </div>

          <div className="flex items-center gap-2">
            <div className="hidden md:flex items-center gap-1.5 text-[11px] font-mono text-[#86868B] mr-1">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
              <span>pgvector</span>
            </div>

            <button
              type="button"
              onClick={() => setShowInspector((v) => !v)}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
                showInspector
                  ? 'bg-[#0071E3]/10 text-[#0071E3]'
                  : 'text-[#6E6E73] dark:text-[#A1A1A6] hover:bg-black/5 dark:hover:bg-white/10 hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7]'
              }`}
              title="Toggle Citation Inspector"
            >
              <PanelRight className="w-4 h-4" />
              <span className="hidden sm:inline">Sources</span>
              {latestCitations.length > 0 && (
                <span className="text-[10px] font-mono px-1.5 py-0.2 rounded-full bg-black/5 dark:bg-white/10">
                  {latestCitations.length}
                </span>
              )}
            </button>
          </div>
        </header>

        {/* Scrollable Message Stream */}
        <div className="flex-1 overflow-y-auto px-4 sm:px-6">
          <div className="max-w-3xl mx-auto w-full h-full flex flex-col">
            {!selectedDoc ? (
              <div className="flex-1 flex flex-col items-center justify-center text-center py-12 px-4">
                <div className="w-11 h-11 rounded-2xl bg-black/[0.04] dark:bg-white/[0.06] flex items-center justify-center mb-4">
                  <Database className="w-5 h-5 text-[#0071E3]" />
                </div>
                <h2 className="font-semibold text-lg text-[#1D1D1F] dark:text-[#F5F5F7]">
                  Select or add a knowledge source
                </h2>
                <p className="text-xs text-[#6E6E73] dark:text-[#A1A1A6] mt-1.5 mb-6 max-w-sm leading-relaxed">
                  Upload a PDF, webpage, YouTube transcript, or Git repository to start asking grounded questions.
                </p>
                <div className="flex items-center gap-2.5">
                  <button
                    type="button"
                    onClick={onOpenUpload}
                    className="px-4 py-2 rounded-full bg-[#0071E3] hover:bg-[#0077ED] text-white text-xs font-medium transition-colors cursor-pointer"
                  >
                    Add Source
                  </button>
                  <button
                    type="button"
                    onClick={onSwitchToDashboard}
                    className="px-4 py-2 rounded-full border border-[#E5E5EA] dark:border-white/15 text-xs font-medium text-[#1D1D1F] dark:text-[#F5F5F7] hover:bg-black/5 dark:hover:bg-white/10 transition-colors cursor-pointer"
                  >
                    Knowledge Base
                  </button>
                </div>
              </div>
            ) : messages.length === 0 ? (
              <div className="flex-1 flex flex-col items-center justify-center text-center py-10 px-2">
                <div className="w-10 h-10 rounded-full bg-[#0071E3]/10 text-[#0071E3] flex items-center justify-center mb-4">
                  <Sparkles className="w-5 h-5" />
                </div>
                <h2 className="text-xl sm:text-2xl font-semibold tracking-tight text-[#1D1D1F] dark:text-[#F5F5F7] max-w-lg truncate">
                  {selectedDoc.original_name}
                </h2>
                <p className="text-xs text-[#6E6E73] dark:text-[#A1A1A6] mt-1.5 mb-8 max-w-md leading-relaxed">
                  Ask anything about this source. Responses are strictly grounded with verbatim citations.
                </p>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 w-full max-w-2xl text-left">
                  {[
                    'Summarize the key findings in this document.',
                    'What are the main requirements or concepts covered?',
                    'List the primary conclusions and actionable takeaways.',
                    'What technical architecture or workflows are described?',
                  ].map((prompt, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => executeQuery(prompt, true)}
                      className="p-3.5 rounded-2xl border border-[#E5E5EA] dark:border-white/10 bg-[#F9F9FB] dark:bg-[#171717] hover:bg-[#F2F2F7] dark:hover:bg-[#212121] text-xs text-[#1D1D1F] dark:text-[#ECECEC] transition-colors cursor-pointer leading-relaxed"
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="py-6 space-y-2">
                {messages.map((msg, idx) => (
                  <ChatMessage
                    key={msg.id}
                    message={msg}
                    onSelectCitation={(c) => {
                      setSelectedCitation(c);
                      setShowInspector(true);
                    }}
                    onRegenerate={
                      msg.sender === 'assistant' ? () => handleRegenerate(idx) : undefined
                    }
                    onRetry={(q) => executeQuery(q, false)}
                  />
                ))}

                {loading && (
                  <div className="flex items-start gap-3.5 py-3">
                    <div className="w-7 h-7 rounded-full border border-[#E5E5EA] dark:border-white/15 bg-white dark:bg-[#1C1C1E] shrink-0 flex items-center justify-center">
                      <Loader2 className="w-3.5 h-3.5 text-[#0071E3] animate-spin" />
                    </div>
                    <div className="text-xs text-[#6E6E73] dark:text-[#A1A1A6] pt-1.5">
                      Retrieving pgvector chunks &amp; verifying citations...
                    </div>
                  </div>
                )}
                <div ref={messagesEndRef} />
              </div>
            )}
          </div>
        </div>

        {/* Bottom-Anchored ChatGPT-Style Prompt Composer */}
        <div className="px-4 sm:px-6 pb-4 pt-2 shrink-0 bg-gradient-to-t from-white via-white to-transparent dark:from-[#0D0D0D] dark:via-[#0D0D0D]">
          <form
            onSubmit={handleSubmit}
            className="max-w-3xl mx-auto rounded-3xl border border-[#D2D2D7]/80 dark:border-white/15 bg-[#F4F4F5]/75 dark:bg-[#1E1E1E] px-4 pt-3 pb-2.5 shadow-xs focus-within:border-[#0071E3] dark:focus-within:border-[#2997FF] transition-colors"
          >
            <textarea
              ref={textareaRef}
              rows={1}
              value={inputQuery}
              onChange={(e) => setInputQuery(e.target.value)}
              onKeyDown={handleKeyDown}
              disabled={!selectedDoc || loading}
              placeholder={
                selectedDoc
                  ? `Message ${selectedDoc.original_name}...`
                  : 'Select a knowledge source first...'
              }
              className="w-full resize-none bg-transparent text-sm text-[#1D1D1F] dark:text-[#F5F5F7] placeholder-[#86868B] focus:outline-none max-h-44 leading-relaxed disabled:opacity-50"
            />

            <div className="flex items-center justify-between gap-2 pt-2 mt-1">
              {/* Left Controls: Attach + Provider + Top-K */}
              <div className="flex items-center gap-1.5 flex-wrap">
                <button
                  type="button"
                  onClick={onOpenUpload}
                  title="Attach or ingest a new source"
                  aria-label="Attach or ingest a new source"
                  className="p-1.5 rounded-full text-[#6E6E73] dark:text-[#A1A1A6] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] hover:bg-black/5 dark:hover:bg-white/10 transition-colors cursor-pointer"
                >
                  <Paperclip className="w-4 h-4" />
                </button>

                <select
                  aria-label="Preferred LLM provider"
                  value={preferredProvider}
                  onChange={(e) =>
                    setPreferredProvider(e.target.value as 'auto' | 'groq' | 'gemini')
                  }
                  className="px-2.5 py-1 rounded-full border border-[#E5E5EA] dark:border-white/10 bg-white dark:bg-[#2A2A2C] text-[11px] font-medium text-[#1D1D1F] dark:text-[#ECECEC] focus:outline-none cursor-pointer"
                >
                  <option value="auto">Model: Auto</option>
                  <option value="groq">Groq</option>
                  <option value="gemini">Gemini</option>
                </select>

                <select
                  aria-label="Top K chunks"
                  value={topK}
                  onChange={(e) => setTopK(Number(e.target.value))}
                  className="px-2.5 py-1 rounded-full border border-[#E5E5EA] dark:border-white/10 bg-white dark:bg-[#2A2A2C] text-[11px] font-mono text-[#6E6E73] dark:text-[#A1A1A6] focus:outline-none cursor-pointer"
                >
                  <option value={3}>top_k: 3</option>
                  <option value={5}>top_k: 5</option>
                  <option value={8}>top_k: 8</option>
                  <option value={10}>top_k: 10</option>
                </select>
              </div>

              {/* Right: Send Button */}
              <button
                type="submit"
                disabled={!selectedDoc || inputQuery.trim().length < 2 || loading}
                aria-label="Send message"
                title="Send (Enter)"
                className="w-8 h-8 rounded-full bg-[#1D1D1F] dark:bg-[#F5F5F7] text-white dark:text-[#1D1D1F] flex items-center justify-center transition-opacity disabled:opacity-30 cursor-pointer shrink-0"
              >
                {loading ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <ArrowUp className="w-4 h-4" />
                )}
              </button>
            </div>
          </form>
          <p className="text-center text-[10.5px] text-[#86868B] mt-2">
            Enter to send · Shift + Enter for new line · Grounded via pgvector &amp; dual guardrails
          </p>
        </div>
      </div>

      {/* Collapsible Secondary Panel: Citation & Context Inspector */}
      <AnimatePresence>
        {showInspector && (
          <motion.aside
            initial={{ opacity: 0, x: 24 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: 24 }}
            transition={{ duration: 0.18 }}
            className="fixed inset-y-0 right-0 z-40 w-80 lg:w-96 md:static bg-[#F9F9FB] dark:bg-[#141414] border-l border-[#E5E5EA] dark:border-white/10 flex flex-col shrink-0 min-w-0 overflow-hidden shadow-xl md:shadow-none"
          >
            <div className="h-13 px-4 border-b border-[#E5E5EA] dark:border-white/10 flex items-center justify-between gap-2 shrink-0">
              <div className="flex items-center gap-2">
                <Quote className="w-3.5 h-3.5 text-[#0071E3]" />
                <h4 className="font-semibold text-xs text-[#1D1D1F] dark:text-[#F5F5F7]">
                  Citation Inspector
                </h4>
              </div>
              <div className="flex items-center gap-2">
                {selectedCitation && (
                  <Badge variant="glow" className="font-mono text-[10px]">
                    {(selectedCitation.similarity * 100).toFixed(1)}%
                  </Badge>
                )}
                <button
                  type="button"
                  onClick={() => setShowInspector(false)}
                  aria-label="Close citation inspector"
                  className="p-1 rounded-lg text-[#86868B] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] hover:bg-black/5 dark:hover:bg-white/10 cursor-pointer"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            <div className="p-4 flex-1 overflow-y-auto space-y-4">
              {selectedCitation ? (
                <div className="space-y-3">
                  <div className="p-3.5 rounded-xl bg-white dark:bg-[#1E1E1E] border border-[#E5E5EA] dark:border-white/10 space-y-2 text-xs">
                    <div className="flex items-center gap-2 font-medium text-[#1D1D1F] dark:text-[#F5F5F7]">
                      <FileText className="w-3.5 h-3.5 text-[#0071E3] shrink-0" />
                      <span className="truncate">
                        {selectedCitation.file_path || selectedCitation.url || 'Source Document'}
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-[11px] font-mono text-[#86868B] pt-2 border-t border-[#E5E5EA] dark:border-white/10">
                      {selectedCitation.page_number && (
                        <div>Page: {selectedCitation.page_number}</div>
                      )}
                      {selectedCitation.line_start && !selectedCitation.page_number && (
                        <div>
                          Lines: {selectedCitation.line_start}
                          {selectedCitation.line_end ? `-${selectedCitation.line_end}` : ''}
                        </div>
                      )}
                      <div>Chunk #{selectedCitation.chunk_index}</div>
                    </div>
                  </div>

                  <div>
                    <label className="block text-[11px] font-mono uppercase tracking-wider text-[#86868B] mb-1.5">
                      Source Excerpt
                    </label>
                    <pre className="p-3.5 rounded-xl bg-white dark:bg-[#0D0D0D] border border-[#E5E5EA] dark:border-white/10 font-mono text-xs leading-relaxed text-[#1D1D1F] dark:text-[#ECECEC] whitespace-pre-wrap break-words [overflow-wrap:anywhere] overflow-x-auto">
                      {selectedCitation.content}
                    </pre>
                  </div>
                </div>
              ) : (
                <div className="text-center py-12 text-[#86868B] text-xs">
                  <Quote className="w-7 h-7 mx-auto mb-2 opacity-30" />
                  <p className="font-medium">No citation selected</p>
                  <p className="text-[11px] mt-1 max-w-xs mx-auto leading-relaxed">
                    Click any source citation inside a response to inspect its verbatim excerpt and metadata.
                  </p>
                </div>
              )}

              {latestCitations.length > 0 && (
                <div className="pt-3 border-t border-[#E5E5EA] dark:border-white/10 space-y-1.5">
                  <div className="text-[11px] font-mono uppercase tracking-wider text-[#86868B] mb-1">
                    Latest Response Citations
                  </div>
                  {latestCitations.map((c, idx) => (
                    <button
                      key={c.id || idx}
                      type="button"
                      onClick={() => setSelectedCitation(c)}
                      className={`w-full text-left px-3 py-2 rounded-lg text-xs flex items-center justify-between transition-colors cursor-pointer ${
                        selectedCitation?.id === c.id
                          ? 'bg-[#0071E3]/10 text-[#0071E3] font-medium'
                          : 'hover:bg-black/5 dark:hover:bg-white/5 text-[#6E6E73] dark:text-[#A1A1A6]'
                      }`}
                    >
                      <span className="truncate">
                        [{idx + 1}] {c.file_path || c.url || `Chunk #${c.chunk_index}`}
                      </span>
                      <span className="font-mono text-[10px] shrink-0 ml-2">
                        {(c.similarity * 100).toFixed(0)}%
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </motion.aside>
        )}
      </AnimatePresence>
    </div>
  );
};
