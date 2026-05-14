import { Search, Plus, MessageSquare, Trash2 } from 'lucide-react';
import { useMemo, useState } from 'react';
import Logo from './Logo';
import { groupSessionsByDate, type ChatSession, type UseChatsResult } from '../lib/chats';

type Props = {
  chats: UseChatsResult;
};

export default function Sidebar({ chats }: Props) {
  const [query, setQuery] = useState('');

  const filtered = useMemo(() => {
    if (!query.trim()) return chats.sessions;
    const q = query.trim().toLowerCase();
    return chats.sessions.filter((s) => {
      if (s.title.toLowerCase().includes(q)) return true;
      if (s.ticker && s.ticker.toLowerCase().includes(q)) return true;
      return s.messages.some(
        (m) => m.kind === 'user' && m.text.toLowerCase().includes(q),
      );
    });
  }, [chats.sessions, query]);

  const groups = useMemo(() => groupSessionsByDate(filtered), [filtered]);

  return (
    <aside className="hidden md:flex h-screen w-sidebar shrink-0 flex-col border-r border-line-light bg-surface">
      <div className="flex items-center justify-between px-3 pt-4 pb-3">
        <Logo size={32} />
      </div>

      <div className="px-3">
        <div className="relative">
          <Search
            size={16}
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-tertiary"
          />
          <input
            className="input-search"
            placeholder="Search past analyses…"
            aria-label="Search past analyses"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      </div>

      <div className="px-3 pt-3">
        <button
          type="button"
          onClick={() => chats.startNewSession()}
          className="nav-item w-full text-brand hover:bg-surface-secondary hover:text-brand-dark"
        >
          <Plus size={16} className="text-brand" />
          <span className="font-medium">New analysis</span>
        </button>
      </div>

      <nav className="mt-1 flex-1 overflow-y-auto px-3 pb-3" aria-label="Past analyses">
        {chats.sessions.length === 0 && (
          <p className="px-3 pt-6 text-body-sm text-ink-tertiary">
            No analyses yet. Start one above — try{' '}
            <span className="text-ink-secondary">“Tell me about Apple stocks”</span> or just{' '}
            <span className="text-ink-secondary">AAPL</span>.
          </p>
        )}

        {chats.sessions.length > 0 && groups.length === 0 && (
          <p className="px-3 pt-6 text-body-sm text-ink-tertiary">
            No matches for “{query}”.
          </p>
        )}

        {groups.map((group, gi) => (
          <div key={group.label} className={gi === 0 ? 'mt-1' : 'mt-5'}>
            <div className="px-3 pb-2 text-caption uppercase tracking-wide text-ink-tertiary">
              {group.label}
            </div>
            <ul className="flex flex-col gap-[2px]">
              {group.sessions.map((session) => (
                <SessionRow
                  key={session.id}
                  session={session}
                  isActive={chats.activeSession?.id === session.id}
                  onSelect={() => chats.selectSession(session.id)}
                  onDelete={() => chats.deleteSession(session.id)}
                />
              ))}
            </ul>
          </div>
        ))}
      </nav>
    </aside>
  );
}

type RowProps = {
  session: ChatSession;
  isActive: boolean;
  onSelect: () => void;
  onDelete: () => void;
};

function SessionRow({ session, isActive, onSelect, onDelete }: RowProps) {
  const className =
    'nav-item group w-full text-left ' +
    (isActive
      ? 'bg-surface-secondary text-ink-primary'
      : 'text-ink-secondary hover:text-ink-primary');
  return (
    <li className="flex items-center">
      <button type="button" onClick={onSelect} className={className}>
        <MessageSquare
          size={16}
          className={isActive ? 'text-brand' : 'text-ink-tertiary group-hover:text-ink-secondary'}
        />
        <span className="truncate">{session.title || 'New analysis'}</span>
      </button>
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          if (window.confirm(`Delete "${session.title}"?`)) onDelete();
        }}
        aria-label={`Delete ${session.title}`}
        className="ml-1 hidden h-6 w-6 shrink-0 items-center justify-center rounded-md text-ink-tertiary hover:bg-surface-secondary hover:text-danger group-hover:flex"
      >
        <Trash2 size={14} />
      </button>
    </li>
  );
}
