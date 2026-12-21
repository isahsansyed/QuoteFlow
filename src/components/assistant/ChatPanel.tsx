import React, { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import {
  Send,
  RotateCcw,
  Plus,
  Trash2,
  Bot,
  User,
  AlertCircle,
  Loader2,
  ShieldCheck,
} from 'lucide-react';
import { useAssistant } from '../../context/AssistantContext';
import { useDemo } from '../../context/DemoContext';
import { useIntegrationStatus } from '../../hooks/useIntegrationStatus';
import { formatTime } from '../../utils/date';

export const SUGGESTED_PROMPTS = [
  'Fetch the current rate card.',
  'Show all available services.',
  'Look up a client.',
  'Calculate a quote for SRV-02.',
  'Research current market rates.',
  'Show recent quotes.',
  'Show upcoming bookings.',
  'Book a kickoff call.',
  'Send a quote email.',
];

interface ChatPanelProps {
  compact?: boolean;
}

export function ChatPanel({ compact = false }: ChatPanelProps) {
  const {
    messages,
    isLoading,
    sendMessage,
    retryMessage,
    clearConversation,
    startNewSession,
  } = useAssistant();
  const { isDemoMode } = useDemo();
  const { gate } = useIntegrationStatus();
  const assistantGate = gate('n8n_mcp_client');
  const gmailGate = gate('gmail');
  const calendarGate = gate('google_calendar');
  const assistantUnavailable = !isDemoMode && !assistantGate.allowed;
  const [input, setInput] = useState('');
  const bottomRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const firstRenderRef = useRef(true);

  useEffect(() => {
    // Scroll only the chat pane, never the page: scrollIntoView here used
    // to yank the whole page (banner/header included) down on mobile.
    const el = scrollRef.current;
    if (!el) return;
    if (firstRenderRef.current) {
      firstRenderRef.current = false;
      el.scrollTop = el.scrollHeight;
      return;
    }
    el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
  }, [messages, isLoading]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || isLoading) return;
    const text = input;
    setInput('');
    await sendMessage(text);
  };

  const handlePromptClick = async (prompt: string) => {
    if (isLoading) return;
    await sendMessage(prompt);
  };

  return (
    <div className="flex flex-col h-full min-h-0 bg-white dark:bg-[#172033]">
      {/* Session toolbar */}
      <div className="flex items-center justify-between gap-2 border-b border-[#E2E8F0] dark:border-[#273449] px-4 py-2.5 shrink-0">
        <div className="flex items-center gap-2 min-w-0 text-xs text-[#64748B] dark:text-[#94A3B8]">
          {isDemoMode ? (
            <>
              <span className="truncate font-medium">Demo Assistant</span>
              <span aria-hidden="true">·</span>
              <span className="truncate">Local Sample Data</span>
            </>
          ) : (
            <>
              <span className="truncate font-medium">AI Assistant</span>
              <span aria-hidden="true">·</span>
              <span className="truncate">{assistantGate.status}</span>
            </>
          )}
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <button
            type="button"
            onClick={clearConversation}
            disabled={messages.length === 0 || isLoading}
            title="Clear messages"
            className="inline-flex items-center gap-1 rounded px-2 py-1 text-xs font-medium text-[#64748B] dark:text-[#94A3B8] hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-[#0F172A] dark:hover:text-[#F8FAFC] transition-colors disabled:opacity-40 whitespace-nowrap"
          >
            <Trash2 className="w-3.5 h-3.5" />
            {!compact && <span>Clear</span>}
          </button>
          <button
            type="button"
            onClick={startNewSession}
            disabled={isLoading}
            title="Start new conversation"
            className="inline-flex items-center gap-1 rounded border border-[#E2E8F0] dark:border-[#273449] px-2.5 py-1 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors disabled:opacity-40 whitespace-nowrap"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>New Chat</span>
          </button>
        </div>
      </div>

      {/* Messages scroll area */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto p-4 space-y-4">
        {messages.length === 0 ? (
          <div className="py-4 space-y-5">
            <div>
              <h3 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                QuoteFlow AI Operations Assistant
              </h3>
              <p className="mt-1 text-xs leading-relaxed text-[#64748B] dark:text-[#94A3B8]">
                {isDemoMode
                  ? 'I can answer from this workspace, draft proposals and follow-ups, and prepare bookings. Nothing is emailed or created live without your confirmation. In this demo, actions are simulated.'
                  : assistantUnavailable
                    ? `The assistant is unavailable right now. ${assistantGate.reason ?? ''} Connect it in Integrations, then try again.`
                    : 'I can answer from this workspace, draft proposals and follow-ups, and prepare bookings. Nothing is emailed or created live without your confirmation.'}
                {!isDemoMode && !assistantUnavailable && (!gmailGate.allowed || !calendarGate.allowed) && (
                  <>
                    {' '}
                    {!gmailGate.allowed && 'Gmail is not connected, so I can draft emails for preview only. '}
                    {!calendarGate.allowed &&
                      'Google Calendar is not connected, so I can prepare bookings for preview only.'}
                  </>
                )}
              </p>
            </div>

            <div className="space-y-2">
              <p className="text-xs font-medium text-[#64748B] dark:text-[#94A3B8]">
                Suggested requests
              </p>
              <div
                className={`grid gap-1.5 ${
                  compact ? 'grid-cols-1' : 'grid-cols-1 sm:grid-cols-2'
                }`}
              >
                {(compact ? SUGGESTED_PROMPTS.slice(0, 6) : SUGGESTED_PROMPTS).map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => handlePromptClick(prompt)}
                    className="text-left rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-xs text-[#0F172A] dark:text-[#F8FAFC] hover:border-[#3B82F6] dark:hover:border-[#60A5FA] transition-colors"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          </div>
        ) : (
          messages.map((msg) => {
            if (msg.role === 'user') {
              return (
                <div key={msg.id} className="flex justify-end gap-2.5">
                  <div className="max-w-[85%] rounded-lg bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-2.5 text-sm text-white">
                    <p className="whitespace-pre-wrap leading-relaxed">{msg.content}</p>
                    <p className="mt-1 text-[11px] text-blue-200/80 font-mono tabular-nums text-right">
                      {formatTime(msg.timestamp)}
                    </p>
                  </div>
                  <div className="w-7 h-7 rounded-md bg-slate-200 dark:bg-slate-800 flex items-center justify-center shrink-0 text-[#0F172A] dark:text-[#F8FAFC]">
                    <User className="w-3.5 h-3.5" />
                  </div>
                </div>
              );
            }

            if (msg.role === 'error') {
              return (
                <div key={msg.id} className="flex items-start gap-2.5">
                  <div className="w-7 h-7 rounded-md bg-red-50 dark:bg-red-950/50 flex items-center justify-center shrink-0 text-[#DC2626] dark:text-[#F87171]">
                    <AlertCircle className="w-4 h-4" />
                  </div>
                  <div className="max-w-[85%] rounded-lg border border-red-200 dark:border-red-900/60 bg-red-50/50 dark:bg-red-950/20 px-3.5 py-2.5 text-sm">
                    <p className="text-xs font-semibold text-[#DC2626] dark:text-[#F87171]">
                      Workflow Error
                    </p>
                    <p className="mt-1 text-xs text-[#0F172A] dark:text-[#F8FAFC] leading-relaxed">
                      {msg.content}
                    </p>
                    {msg.failedPrompt && (
                      <button
                        type="button"
                        onClick={() => retryMessage(msg.failedPrompt!)}
                        disabled={isLoading}
                        className="mt-2 inline-flex items-center gap-1.5 rounded border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#0B1120] px-2.5 py-1 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800"
                      >
                        <RotateCcw className="w-3 h-3" />
                        Retry request
                      </button>
                    )}
                  </div>
                </div>
              );
            }

            return (
              <div key={msg.id} className="flex items-start gap-2.5">
                <div className="w-7 h-7 rounded-md bg-blue-50 dark:bg-blue-950/60 flex items-center justify-center shrink-0 text-[#172554] dark:text-[#60A5FA]">
                  <Bot className="w-4 h-4" />
                </div>
                <div className="max-w-[88%] rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3.5 py-2.5 text-sm text-[#0F172A] dark:text-[#F8FAFC]">
                  <div className="qf-markdown leading-relaxed text-[13.5px]">
                    <ReactMarkdown>{msg.content}</ReactMarkdown>
                  </div>
                  <div className="mt-2 flex items-center gap-2 text-[11px] text-[#64748B] dark:text-[#94A3B8] font-mono tabular-nums">
                    <span>
                      {formatTime(msg.timestamp)}
                    </span>
                    {typeof msg.latency_ms === 'number' && (
                      <>
                        <span aria-hidden="true">·</span>
                        <span>{(msg.latency_ms / 1000).toFixed(1)}s</span>
                      </>
                    )}
                  </div>
                </div>
              </div>
            );
          })
        )}

        {isLoading && (
          <div className="flex items-start gap-2.5">
            <div className="w-7 h-7 rounded-md bg-blue-50 dark:bg-blue-950/60 flex items-center justify-center shrink-0 text-[#172554] dark:text-[#60A5FA]">
              <Loader2 className="w-4 h-4 animate-spin" />
            </div>
            <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3.5 py-2.5 text-xs text-[#64748B] dark:text-[#94A3B8]">
              {isDemoMode
                ? 'Reading your demo workspace...'
                : 'Waiting for the assistant to respond...'}
            </div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {/* Safety reminder + Composer */}
      <div className="border-t border-[#E2E8F0] dark:border-[#273449] p-3 shrink-0 space-y-2">
        <div className="flex items-center gap-1.5 text-[11px] text-[#64748B] dark:text-[#94A3B8]">
          <ShieldCheck className="w-3.5 h-3.5 shrink-0 text-[#3B82F6] dark:text-[#60A5FA]" />
          <span>
            {isDemoMode
              ? 'Demo simulation — no real email will be sent and no real calendar event will be created.'
              : 'Nothing is emailed or created live without your confirmation.'}
          </span>
        </div>
        <form onSubmit={handleSubmit} className="flex items-center gap-2">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={
              assistantUnavailable
                ? 'Assistant unavailable — connect n8n in Integrations'
                : 'Ask QuoteFlow AI to look up rates, calculate a quote, or check bookings...'
            }
            disabled={isLoading || assistantUnavailable}
            className="flex-1 min-w-0 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC] placeholder:text-[#64748B] dark:placeholder:text-[#94A3B8] focus:outline-none focus:ring-2 focus:ring-[#3B82F6]/40 disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={!input.trim() || isLoading || assistantUnavailable}
            className="inline-flex items-center justify-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] transition-colors disabled:opacity-50 whitespace-nowrap shrink-0"
          >
            <Send className="w-3.5 h-3.5" />
            <span>Send</span>
          </button>
        </form>
      </div>
    </div>
  );
}
