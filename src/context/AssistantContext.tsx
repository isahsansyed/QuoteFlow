import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { api, extractApiError } from '../services/api';
import { useDemo } from './DemoContext';
import type { ChatMessage } from '../types';

const SESSION_ID_KEY = 'quoteflow_ai_session_id';
const MESSAGES_KEY = 'quoteflow_ai_messages';

function createSessionId(): string {
  const rand =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID().slice(0, 12)
      : Math.random().toString(36).slice(2, 12);
  return `qf-sess-${Date.now()}-${rand}`;
}

interface AssistantContextValue {
  sessionId: string;
  messages: ChatMessage[];
  isLoading: boolean;
  drawerOpen: boolean;
  setDrawerOpen: (open: boolean) => void;
  sendMessage: (prompt: string) => Promise<void>;
  retryMessage: (failedPrompt: string) => Promise<void>;
  clearConversation: () => void;
  startNewSession: () => void;
}

const AssistantContext = createContext<AssistantContextValue | null>(null);

export function AssistantProvider({ children }: { children: React.ReactNode }) {
  const { isDemoMode, getSnapshotForAssistant, registerAssistantReset } = useDemo();
  const [sessionId, setSessionId] = useState<string>(() => {
    try {
      const existing = sessionStorage.getItem(SESSION_ID_KEY);
      if (existing) return existing;
      const fresh = createSessionId();
      sessionStorage.setItem(SESSION_ID_KEY, fresh);
      return fresh;
    } catch {
      return createSessionId();
    }
  });

  const [messages, setMessages] = useState<ChatMessage[]>(() => {
    try {
      const saved = sessionStorage.getItem(MESSAGES_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed)) return parsed;
      }
    } catch {
      // ignore
    }
    return [];
  });

  const [isLoading, setIsLoading] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    try {
      sessionStorage.setItem(SESSION_ID_KEY, sessionId);
      sessionStorage.setItem(MESSAGES_KEY, JSON.stringify(messages.slice(-60)));
    } catch {
      // ignore
    }
  }, [sessionId, messages]);

  const sendMessage = useCallback(
    async (rawPrompt: string) => {
      const trimmed = rawPrompt.trim();
      if (!trimmed || isLoading) return;

      const userMsg: ChatMessage = {
        id: `usr_${Date.now()}`,
        role: 'user',
        content: trimmed,
        timestamp: new Date().toISOString(),
      };

      setMessages((prev) => [...prev, userMsg]);
      setIsLoading(true);

      try {
        const res = await api.post('/agent', {
          session_id: sessionId,
          message: trimmed,
          ...(isDemoMode ? { demo_snapshot: getSnapshotForAssistant() } : {}),
        });

        const replyText = res.data?.reply;
        if (!replyText) {
          throw new Error('Assistant responded without message content.');
        }

        const aiMsg: ChatMessage = {
          id: `ai_${Date.now()}`,
          role: 'assistant',
          content: replyText,
          timestamp: new Date().toISOString(),
          latency_ms: res.data?.latency_ms,
        };
        setMessages((prev) => [...prev, aiMsg]);
      } catch (err) {
        const errText = extractApiError(
          err,
          'The assistant is unavailable right now. Check its connection in Integrations and try again.'
        );
        const errMsg: ChatMessage = {
          id: `err_${Date.now()}`,
          role: 'error',
          content: errText,
          timestamp: new Date().toISOString(),
          failedPrompt: trimmed,
        };
        setMessages((prev) => [...prev, errMsg]);
      } finally {
        setIsLoading(false);
      }
    },
    [sessionId, isLoading, isDemoMode, getSnapshotForAssistant]
  );

  const retryMessage = useCallback(
    async (failedPrompt: string) => {
      await sendMessage(failedPrompt);
    },
    [sendMessage]
  );

  const clearConversation = useCallback(() => {
    setMessages([]);
  }, []);

  const startNewSession = useCallback(() => {
    const fresh = createSessionId();
    setSessionId(fresh);
    setMessages([]);
  }, []);

  useEffect(() => {
    registerAssistantReset(startNewSession);
  }, [registerAssistantReset, startNewSession]);

  return (
    <AssistantContext.Provider
      value={{
        sessionId,
        messages,
        isLoading,
        drawerOpen,
        setDrawerOpen,
        sendMessage,
        retryMessage,
        clearConversation,
        startNewSession,
      }}
    >
      {children}
    </AssistantContext.Provider>
  );
}

export function useAssistant(): AssistantContextValue {
  const ctx = useContext(AssistantContext);
  if (!ctx) throw new Error('useAssistant must be used within AssistantProvider');
  return ctx;
}
