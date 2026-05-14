import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Loader2,
  TrendingUp,
  TrendingDown,
  HelpCircle,
} from 'lucide-react';
import ChatComposer from './ChatComposer';
import ChatHero from './ChatHero';
import { chat, type Brief } from '../lib/api';
import type {
  AssistantMessage,
  ChatMessage,
  ErrorMessage,
  UseChatsResult,
  UserMessage,
} from '../lib/chats';

type Props = {
  chats: UseChatsResult;
};

/** True if a user message appears after this assistant message (older turn). */
function assistantIsStale(msg: AssistantMessage, messages: ChatMessage[]): boolean {
  const idx = messages.findIndex((m) => m.id === msg.id && m.kind === 'assistant');
  if (idx < 0) return false;
  return messages.slice(idx + 1).some((m) => m.kind === 'user');
}

/** True if a user message appears after this error (older turn). */
function errorIsStale(msg: ErrorMessage, messages: ChatMessage[]): boolean {
  const idx = messages.findIndex((m) => m.id === msg.id && m.kind === 'error');
  if (idx < 0) return false;
  return messages.slice(idx + 1).some((m) => m.kind === 'user');
}

export default function AnalysisChat({ chats }: Props) {
  const [draft, setDraft] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  /** Stale assistant/error bubbles expanded by user click (id -> true). */
  const [userExpandedStale, setUserExpandedStale] = useState<Record<string, boolean>>({});
  const scrollAnchor = useRef<HTMLDivElement | null>(null);

  const activeSession = chats.activeSession;
  const messages: ChatMessage[] = activeSession?.messages ?? [];

  useEffect(() => {
    scrollAnchor.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages, isLoading]);

  // Clear the composer if the user switches to a different session.
  useEffect(() => {
    setDraft('');
    setUserExpandedStale({});
  }, [activeSession?.id]);

  const handleSubmit = async (raw: string) => {
    const text = raw.trim();
    if (!text || isLoading) return;
    setDraft('');
    setIsLoading(true);
    const { sessionId } = chats.appendUserMessage(text);
    // New question: collapse prior stale assistant/error bubbles (drop manual expands).
    setUserExpandedStale({});
    try {
      const response = await chat(text);
      chats.appendAssistantMessage(sessionId, response);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      chats.appendErrorMessage(sessionId, message);
    } finally {
      setIsLoading(false);
    }
  };

  if (messages.length === 0 && !isLoading) {
    return (
      <ChatHero
        value={draft}
        onChange={setDraft}
        onSubmit={handleSubmit}
        isLoading={isLoading}
      />
    );
  }

  return (
    <section className="mx-auto flex h-full max-w-content flex-col px-6 py-6">
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto pb-4">
        {messages.map((m) => {
          if (m.kind === 'user') return <UserBubble key={m.id} message={m} />;
          if (m.kind === 'error') {
            const stale = errorIsStale(m, messages);
            const expanded = !stale || userExpandedStale[m.id];
            return (
              <ErrorBubble
                key={m.id}
                message={m}
                stale={stale}
                collapsed={stale && !expanded}
                onExpand={() => setUserExpandedStale((prev) => ({ ...prev, [m.id]: true }))}
                onCollapse={() =>
                  setUserExpandedStale((prev) => {
                    const next = { ...prev };
                    delete next[m.id];
                    return next;
                  })
                }
              />
            );
          }
          const stale = assistantIsStale(m, messages);
          const expanded = !stale || userExpandedStale[m.id];
          return (
            <AssistantBubble
              key={m.id}
              message={m}
              stale={stale}
              collapsed={stale && !expanded}
              onExpand={() => setUserExpandedStale((prev) => ({ ...prev, [m.id]: true }))}
              onCollapse={() =>
                setUserExpandedStale((prev) => {
                  const next = { ...prev };
                  delete next[m.id];
                  return next;
                })
              }
            />
          );
        })}
        {isLoading && <LoadingBubble />}
        <div ref={scrollAnchor} />
      </div>

      <div className="mx-auto w-full max-w-[820px] pt-4">
        <ChatComposer
          value={draft}
          onChange={setDraft}
          onSubmit={handleSubmit}
          isLoading={isLoading}
        />
      </div>
    </section>
  );
}

function UserBubble({ message }: { message: UserMessage }) {
  return (
    <div className="ml-auto max-w-[680px] rounded-lg border border-line-light bg-surface-secondary px-4 py-3 text-body text-ink-primary shadow-raised">
      {message.text}
    </div>
  );
}

type ErrorBubbleProps = {
  message: ErrorMessage;
  stale: boolean;
  collapsed: boolean;
  onExpand: () => void;
  onCollapse: () => void;
};

function ErrorBubble({ message, stale, collapsed, onExpand, onCollapse }: ErrorBubbleProps) {
  const preview =
    message.text.replace(/\s+/g, ' ').trim().slice(0, 140) +
    (message.text.length > 140 ? '…' : '');

  if (collapsed) {
    return (
      <button
        type="button"
        onClick={onExpand}
        className="mr-auto flex w-full max-w-[680px] items-center gap-3 rounded-lg border border-danger/30 bg-danger/5 px-4 py-3 text-left shadow-raised transition-colors hover:border-danger/50 hover:bg-danger/10"
      >
        <ChevronRight size={18} className="shrink-0 text-danger" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="truncate text-body font-medium text-danger">Could not generate a brief</p>
          <p className="mt-0.5 truncate text-body-sm text-ink-secondary">{preview}</p>
          <p className="mt-1 text-caption text-ink-tertiary">Click to open full message</p>
        </div>
      </button>
    );
  }

  return (
    <article className="mr-auto flex w-full max-w-[680px] flex-col gap-3 rounded-lg border border-danger/30 bg-danger/5 p-4 text-body text-ink-primary shadow-raised">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-1 items-start gap-3">
          <AlertCircle size={18} className="mt-0.5 shrink-0 text-danger" aria-hidden />
          <p className="font-medium text-danger">Could not generate a brief</p>
        </div>
        {stale && (
          <button
            type="button"
            onClick={onCollapse}
            className="inline-flex shrink-0 items-center gap-1 text-caption font-medium text-ink-tertiary hover:text-ink-primary"
          >
            <ChevronDown size={14} className="rotate-180" aria-hidden />
            Collapse
          </button>
        )}
      </header>
      <p className="whitespace-pre-wrap text-body-sm text-ink-secondary">{message.text}</p>
    </article>
  );
}

function LoadingBubble() {
  return (
    <div className="mr-auto flex max-w-[680px] items-center gap-3 rounded-lg border border-line-light bg-surface px-4 py-3 shadow-raised">
      <Loader2 size={16} className="animate-spin text-brand" />
      <div className="flex flex-col gap-0.5">
        <span className="text-body font-medium text-ink-primary">Thinking…</span>
        <span className="text-body-sm text-ink-tertiary">Making a decision.</span>
      </div>
    </div>
  );
}

type AssistantBubbleProps = {
  message: AssistantMessage;
  stale: boolean;
  collapsed: boolean;
  onExpand: () => void;
  onCollapse: () => void;
};

function AssistantBubble({ message, stale, collapsed, onExpand, onCollapse }: AssistantBubbleProps) {
  const { ticker, asset_class, answer, brief, timings_ms, cache_hit } = message.response;
  const title = brief.company_profile?.name || ticker;
  const preview =
    answer.replace(/\s+/g, ' ').trim().slice(0, 140) + (answer.length > 140 ? '…' : '');

  if (collapsed) {
    return (
      <button
        type="button"
        onClick={onExpand}
        className="mr-auto flex w-full max-w-[820px] items-center gap-3 rounded-lg border border-line-light bg-surface-secondary px-4 py-3 text-left shadow-raised transition-colors hover:border-line-medium hover:bg-surface"
      >
        <ChevronRight size={18} className="shrink-0 text-ink-tertiary" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="truncate text-body font-medium text-ink-primary">
            {title} <span className="text-label text-ink-tertiary">({ticker})</span>
          </p>
          <p className="mt-0.5 truncate text-body-sm text-ink-secondary">{preview}</p>
          <p className="mt-1 text-caption text-ink-tertiary">Click to open full response</p>
        </div>
      </button>
    );
  }

  return (
    <article className="mr-auto w-full max-w-[820px] rounded-lg border border-line-light bg-surface p-5 shadow-raised">
      <header className="flex flex-wrap items-start justify-between gap-2 border-b border-line-light pb-3">
        <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-3">
          <h2 className="text-h3 text-ink-primary">{title}</h2>
          <span className="text-label uppercase tracking-wide text-ink-tertiary">{ticker}</span>
          <span className="rounded-pill bg-surface-secondary px-2.5 py-0.5 text-caption uppercase tracking-wide text-ink-secondary">
            {asset_class}
          </span>
        </div>
        {stale && (
          <button
            type="button"
            onClick={onCollapse}
            className="inline-flex shrink-0 items-center gap-1 text-caption font-medium text-ink-tertiary hover:text-ink-primary"
          >
            <ChevronDown size={14} className="rotate-180" aria-hidden />
            Collapse
          </button>
        )}
      </header>

      <p className="mt-4 whitespace-pre-wrap text-body text-ink-primary">{answer}</p>

      <details className="mt-5 group" open>
        <summary className="cursor-pointer text-label uppercase tracking-wide text-ink-tertiary hover:text-ink-secondary">
          Structured brief
        </summary>
        <div className="mt-3 grid gap-4 md:grid-cols-2">
          <BriefSection
            title="Quant summary"
            items={Object.entries(brief.quantitative_summary || {}) as BriefSectionItem[]}
          />
          <BriefSection
            title="Bull case"
            items={(brief.bull_case || []).map((s, i) => [`#${i + 1}`, s] as BriefSectionItem)}
            icon={<TrendingUp size={14} className="text-success" />}
          />
          <BriefSection
            title="Bear case"
            items={(brief.bear_case || []).map((s, i) => [`#${i + 1}`, s] as BriefSectionItem)}
            icon={<TrendingDown size={14} className="text-danger" />}
          />
          <BriefSection
            title="Key uncertainties"
            items={(brief.key_uncertainties || []).map(
              (s, i) => [`#${i + 1}`, s] as BriefSectionItem,
            )}
            icon={<HelpCircle size={14} className="text-ink-tertiary" />}
          />
        </div>

        {brief.recent_developments && brief.recent_developments.length > 0 && (
          <div className="mt-4">
            <p className="text-label uppercase tracking-wide text-ink-tertiary">Recent developments</p>
            <ul className="mt-2 flex flex-col gap-2 text-body-sm text-ink-secondary">
              {brief.recent_developments.slice(0, 6).map((d, i) => (
                <li key={i} className="rounded-md border border-line-light bg-surface-secondary px-3 py-2">
                  <p className="text-ink-primary">{d.headline}</p>
                  <p className="mt-1 text-ink-secondary">{d.impact}</p>
                  <p className="mt-1 text-caption text-ink-tertiary">{d.citation}</p>
                </li>
              ))}
            </ul>
          </div>
        )}

        {brief.macro_context_note && (
          <div className="mt-4">
            <p className="text-label uppercase tracking-wide text-ink-tertiary">Macro context</p>
            <p className="mt-1 text-body-sm text-ink-secondary">{brief.macro_context_note}</p>
          </div>
        )}

        <div className="mt-4">
          <p className="text-label uppercase tracking-wide text-ink-tertiary">Qualitative outlook</p>
          <p className="mt-1 text-body-sm text-ink-secondary">{brief.qualitative_outlook}</p>
        </div>

        {brief.data_gaps && brief.data_gaps.length > 0 && (
          <div className="mt-4">
            <p className="text-label uppercase tracking-wide text-ink-tertiary">Data gaps</p>
            <ul className="mt-1 list-disc pl-5 text-body-sm text-ink-secondary">
              {brief.data_gaps.map((g, i) => (
                <li key={i}>{g}</li>
              ))}
            </ul>
          </div>
        )}
      </details>

      <footer className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line-light pt-3 text-caption text-ink-tertiary">
        {cache_hit && (
          <span className="font-medium text-brand">Brief from cache (today)</span>
        )}
        <span>as of {brief.as_of}</span>
        {Object.entries(timings_ms || {}).map(([k, v]) => (
          <span key={k}>
            {k.replace(/_/g, ' ').replace(/ ms$/, '')}: {(v / 1000).toFixed(1)}s
          </span>
        ))}
      </footer>
    </article>
  );
}

type BriefSectionItem = [string, string];

function BriefSection({
  title,
  items,
  icon,
}: {
  title: string;
  items: BriefSectionItem[];
  icon?: React.ReactNode;
}) {
  if (!items || items.length === 0) return null;
  return (
    <section className="rounded-md border border-line-light bg-surface-secondary p-3">
      <p className="flex items-center gap-2 text-label uppercase tracking-wide text-ink-tertiary">
        {icon}
        <span>{title}</span>
      </p>
      <dl className="mt-2 flex flex-col gap-2 text-body-sm">
        {items.map(([label, value], i) => (
          <div key={`${label}-${i}`}>
            <dt className="font-medium text-ink-primary">{label}</dt>
            <dd className="text-ink-secondary">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

export type { Brief };
