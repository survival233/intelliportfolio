// Persistent chat-session store for the Analysis workspace.
//
// Sessions live in localStorage (no backend required for history). The hook
// re-saves the whole list on every mutation, which is fine for the message
// volumes a single analyst will produce.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ChatResponse } from './api';

export type UserMessage = { id: string; kind: 'user'; text: string; at: number };
export type AssistantMessage = {
  id: string;
  kind: 'assistant';
  response: ChatResponse;
  at: number;
};
export type ErrorMessage = { id: string; kind: 'error'; text: string; at: number };
export type ChatMessage = UserMessage | AssistantMessage | ErrorMessage;

export type ChatSession = {
  id: string;
  title: string;
  ticker?: string;
  createdAt: number;
  updatedAt: number;
  messages: ChatMessage[];
};

const STORAGE_KEY = 'intelliportfolio.chats.v1';
const MAX_TITLE_CHARS = 56;

export function uid(): string {
  return Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
}

function readFromStorage(): ChatSession[] {
  if (typeof window === 'undefined') return [];
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((s): s is ChatSession =>
      s && typeof s.id === 'string' && Array.isArray(s.messages),
    );
  } catch {
    return [];
  }
}

function writeToStorage(sessions: ChatSession[]): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(sessions));
  } catch {
    // quota / private mode — fail silently
  }
}

function truncateTitle(text: string, max = MAX_TITLE_CHARS): string {
  const single = text.replace(/\s+/g, ' ').trim();
  if (single.length <= max) return single;
  return single.slice(0, max - 1).trimEnd() + '…';
}

export function deriveTitle(firstUserMessage: string, ticker?: string): string {
  const trimmedMsg = truncateTitle(firstUserMessage, MAX_TITLE_CHARS);
  if (!ticker) return trimmedMsg || 'New analysis';
  const remaining = MAX_TITLE_CHARS - (ticker.length + 3); // "TKR — "
  const tail = truncateTitle(firstUserMessage, Math.max(20, remaining));
  return `${ticker} — ${tail}`;
}

export type SessionGroup = { label: string; sessions: ChatSession[] };

export function groupSessionsByDate(sessions: ChatSession[]): SessionGroup[] {
  const now = new Date();
  const startOfToday = new Date(
    now.getFullYear(), now.getMonth(), now.getDate(),
  ).getTime();
  const oneDayMs = 24 * 60 * 60 * 1000;

  const groups: Record<string, ChatSession[]> = {
    Today: [],
    Yesterday: [],
    'Earlier this week': [],
    Older: [],
  };
  const sorted = [...sessions].sort((a, b) => b.updatedAt - a.updatedAt);
  for (const s of sorted) {
    if (s.updatedAt >= startOfToday) groups.Today.push(s);
    else if (s.updatedAt >= startOfToday - oneDayMs) groups.Yesterday.push(s);
    else if (s.updatedAt >= startOfToday - 7 * oneDayMs) groups['Earlier this week'].push(s);
    else groups.Older.push(s);
  }
  return Object.entries(groups)
    .filter(([, list]) => list.length > 0)
    .map(([label, list]) => ({ label, sessions: list }));
}

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

export type UseChatsResult = {
  sessions: ChatSession[];
  activeSession: ChatSession | null;
  selectSession: (id: string | null) => void;
  startNewSession: () => string; // returns the new session id
  deleteSession: (id: string) => void;
  appendUserMessage: (text: string) => { sessionId: string; messageId: string };
  appendAssistantMessage: (sessionId: string, response: ChatResponse) => void;
  appendErrorMessage: (sessionId: string, text: string) => void;
};

export function useChats(): UseChatsResult {
  const [sessions, setSessions] = useState<ChatSession[]>(() => readFromStorage());
  const [activeId, setActiveId] = useState<string | null>(() => {
    const stored = readFromStorage();
    if (stored.length === 0) return null;
    return [...stored].sort((a, b) => b.updatedAt - a.updatedAt)[0]?.id ?? null;
  });

  // Persist whenever sessions change.
  const isFirstRender = useRef(true);
  useEffect(() => {
    if (isFirstRender.current) {
      isFirstRender.current = false;
      return;
    }
    writeToStorage(sessions);
  }, [sessions]);

  const activeSession = useMemo(
    () => sessions.find((s) => s.id === activeId) ?? null,
    [sessions, activeId],
  );

  const selectSession = useCallback((id: string | null) => {
    setActiveId(id);
  }, []);

  const startNewSession = useCallback((): string => {
    const id = uid();
    const now = Date.now();
    const fresh: ChatSession = {
      id,
      title: 'New analysis',
      createdAt: now,
      updatedAt: now,
      messages: [],
    };
    setSessions((prev) => [fresh, ...prev]);
    setActiveId(id);
    return id;
  }, []);

  const deleteSession = useCallback((id: string) => {
    setSessions((prev) => prev.filter((s) => s.id !== id));
    setActiveId((curr) => (curr === id ? null : curr));
  }, []);

  const appendUserMessage = useCallback(
    (text: string): { sessionId: string; messageId: string } => {
      const messageId = uid();
      const at = Date.now();
      let sessionId: string;
      setSessions((prev) => {
        let target = activeId ? prev.find((s) => s.id === activeId) ?? null : null;
        const next: ChatSession[] = [];
        let inserted = false;

        if (!target) {
          target = {
            id: uid(),
            title: deriveTitle(text),
            createdAt: at,
            updatedAt: at,
            messages: [{ id: messageId, kind: 'user', text, at }],
          };
          sessionId = target.id;
          next.push(target);
          inserted = true;
          for (const s of prev) next.push(s);
        } else {
          sessionId = target.id;
          for (const s of prev) {
            if (s.id !== target.id) {
              next.push(s);
              continue;
            }
            const updated: ChatSession = {
              ...s,
              messages: [...s.messages, { id: messageId, kind: 'user', text, at }],
              updatedAt: at,
              title:
                s.messages.length === 0 ? deriveTitle(text, s.ticker) : s.title,
            };
            next.push(updated);
            inserted = true;
          }
        }
        return inserted ? next : prev;
      });
      // If we just created a new session, make sure activeId tracks it.
      setActiveId((curr) => (curr ? curr : sessionId!));
      return { sessionId: sessionId!, messageId };
    },
    [activeId],
  );

  const appendAssistantMessage = useCallback(
    (sessionId: string, response: ChatResponse) => {
      const at = Date.now();
      setSessions((prev) =>
        prev.map((s) => {
          if (s.id !== sessionId) return s;
          const firstUser = s.messages.find((m) => m.kind === 'user');
          const firstUserText = firstUser?.kind === 'user' ? firstUser.text : '';
          const title =
            !s.ticker && response.ticker
              ? deriveTitle(firstUserText || s.title, response.ticker)
              : s.title;
          return {
            ...s,
            ticker: s.ticker ?? response.ticker,
            title,
            updatedAt: at,
            messages: [
              ...s.messages,
              { id: uid(), kind: 'assistant', response, at },
            ],
          };
        }),
      );
    },
    [],
  );

  const appendErrorMessage = useCallback((sessionId: string, text: string) => {
    const at = Date.now();
    setSessions((prev) =>
      prev.map((s) =>
        s.id === sessionId
          ? {
              ...s,
              updatedAt: at,
              messages: [
                ...s.messages,
                { id: uid(), kind: 'error', text, at },
              ],
            }
          : s,
      ),
    );
  }, []);

  return {
    sessions,
    activeSession,
    selectSession,
    startNewSession,
    deleteSession,
    appendUserMessage,
    appendAssistantMessage,
    appendErrorMessage,
  };
}
