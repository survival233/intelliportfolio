import { useState, type KeyboardEvent } from 'react';
import { Database, Plus, ChevronDown, ArrowUp, Loader2 } from 'lucide-react';

type Props = {
  value?: string;
  onChange?: (value: string) => void;
  onSubmit?: (value: string) => void;
  isLoading?: boolean;
  placeholder?: string;
};

export default function ChatComposer({
  value: valueProp,
  onChange,
  onSubmit,
  isLoading = false,
  placeholder = 'e.g. Tell me about Apple stocks, or AAPL vs MSFT margins',
}: Props) {
  const isControlled = valueProp !== undefined;
  const [internalValue, setInternalValue] = useState('');
  const value = isControlled ? valueProp! : internalValue;

  const setValue = (next: string) => {
    if (!isControlled) setInternalValue(next);
    onChange?.(next);
  };

  const canSend = value.trim().length > 0 && !isLoading;

  const handleSubmit = () => {
    if (!canSend) return;
    onSubmit?.(value.trim());
    if (!isControlled) setInternalValue('');
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  };

  return (
    <div className="w-full">
      <div className="overflow-hidden rounded-lg border border-line-light bg-surface shadow-raised transition-shadow hover:shadow-elevated focus-within:border-line-medium focus-within:shadow-elevated">
        {/* Data & model context */}
        <div className="flex flex-col gap-2 border-b border-line-light bg-surface-secondary px-4 py-2 sm:flex-row sm:items-center sm:justify-between sm:gap-3 text-body-sm">
          <div className="flex items-start gap-2 text-ink-secondary sm:items-center">
            <Database size={14} className="mt-0.5 shrink-0 text-brand sm:mt-0" />
            <span>
              Connected: <span className="text-ink-primary">Yahoo Finance</span>,{' '}
              <span className="text-ink-primary">SEC EDGAR</span>,{' '}
              <span className="text-ink-primary">CoinGecko</span>,{' '}
              <span className="text-ink-primary">Kaiko reference</span>.
            </span>
          </div>
          <button
            type="button"
            className="shrink-0 self-start text-left font-medium text-brand transition-colors hover:text-brand-dark sm:self-auto sm:text-right"
          >
            Manage entitlements
          </button>
        </div>

        {/* Input area */}
        <div className="px-4 pt-3">
          <textarea
            value={value}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={isLoading}
            rows={3}
            placeholder={placeholder}
            className="block w-full resize-none border-0 bg-transparent p-0 text-body-lg text-ink-primary placeholder:text-ink-tertiary focus:outline-none disabled:opacity-60"
            aria-label="Ask about tickers, portfolio names, or investment questions"
          />
        </div>

        {/* Toolbar */}
        <div className="flex items-center justify-between gap-2 px-3 pb-3 pt-2">
          <div className="flex min-w-0 items-center gap-1">
            <button className="btn-icon shrink-0" type="button" aria-label="Attach context">
              <Plus size={16} />
            </button>
            <button type="button" className="btn-ghost h-9 max-w-[200px] gap-2 truncate px-3 sm:max-w-none">
              <span className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-sm bg-ink-primary text-[8px] font-semibold text-ink-inverse">
                IP
              </span>
              <span className="truncate">Outlook synthesis</span>
              <ChevronDown size={14} className="shrink-0 text-ink-tertiary" />
            </button>
          </div>

          <button
            type="button"
            onClick={handleSubmit}
            disabled={!canSend}
            aria-label={isLoading ? 'Generating analysis' : 'Run analysis'}
            className={
              'flex h-8 w-8 shrink-0 items-center justify-center rounded-md transition-colors ' +
              (canSend
                ? 'bg-brand text-ink-inverse hover:bg-success active:bg-brand-dark'
                : 'cursor-not-allowed bg-line-light text-ink-tertiary')
            }
          >
            {isLoading ? <Loader2 size={16} className="animate-spin" /> : <ArrowUp size={16} />}
          </button>
        </div>
      </div>
    </div>
  );
}
