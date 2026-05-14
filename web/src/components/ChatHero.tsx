import Logo from './Logo';
import ChatComposer from './ChatComposer';

type Props = {
  value?: string;
  onChange?: (value: string) => void;
  onSubmit?: (value: string) => void;
  isLoading?: boolean;
};

export default function ChatHero({ value, onChange, onSubmit, isLoading }: Props) {
  return (
    <section className="mx-auto flex h-full max-w-content flex-col items-center justify-center px-6 py-12">
      <div className="flex w-full max-w-[720px] flex-1 flex-col items-center justify-center gap-8">
        <div className="flex flex-col items-center gap-3 text-center">
          <Logo size={48} variant="muted" />
          <h1 className="text-h1 text-ink-primary">Decision support workspace</h1>
          <p className="max-w-[560px] text-body-lg text-ink-secondary">
            Ask in natural language or paste a ticker. The pipeline pulls Yahoo Finance,
            SEC filings, CoinGecko, and Kaiko reference data, runs an MCP-backed analyst
            agent, and returns a structured, source-cited brief.
          </p>
        </div>

        <ChatComposer
          value={value}
          onChange={onChange}
          onSubmit={onSubmit}
          isLoading={isLoading}
        />
      </div>

      <p className="max-w-[520px] pt-6 text-center text-caption text-ink-tertiary">
        Outputs are model-assisted research aids, not investment advice. Validate material figures
        with your compliance workflow and primary data vendors.
      </p>
    </section>
  );
}
