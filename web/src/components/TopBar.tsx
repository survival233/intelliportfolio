import { Plus } from 'lucide-react';

type Props = {
  title?: string;
  ticker?: string;
  onNewAnalysis?: () => void;
};

export default function TopBar({ title, ticker, onNewAnalysis }: Props) {
  const hasActive = Boolean(title && title.trim().length > 0);

  return (
    <header className="flex shrink-0 items-center justify-between gap-4 border-b border-line-light bg-surface px-4 py-3 md:px-6">
      <nav aria-label="Current analysis" className="flex min-w-0 items-center gap-2 text-body-sm">
        <span className="shrink-0 text-ink-tertiary">Analysis</span>
        <span aria-hidden className="shrink-0 text-line-medium">/</span>
        {hasActive ? (
          <span className="flex min-w-0 items-center gap-2 text-left font-medium text-ink-primary">
            {ticker && (
              <span className="shrink-0 rounded-pill bg-surface-secondary px-2 py-0.5 text-caption uppercase tracking-wide text-ink-secondary">
                {ticker}
              </span>
            )}
            <span className="truncate">{title}</span>
          </span>
        ) : (
          <span className="truncate text-ink-tertiary">New analysis</span>
        )}
      </nav>

      <button
        type="button"
        onClick={onNewAnalysis}
        className="btn-ghost shrink-0 gap-2"
        aria-label="Start a new analysis"
      >
        <Plus size={14} />
        <span className="hidden sm:inline">New analysis</span>
      </button>
    </header>
  );
}
