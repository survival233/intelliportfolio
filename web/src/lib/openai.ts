/**
 * Optional **dev-only** path: call OpenAI through the Vite dev proxy (`/llm`).
 *
 * - Static `vite build` output has **no** proxy — do not rely on this in production.
 * - Production: use `extractTicker()` in `api.ts` (`POST /api/extract-ticker`, server key)
 *   or send only `{ message }` to `POST /api/chat` and let FastAPI extract.
 */

const proxyBase =
  (import.meta.env.VITE_LLM_PROXY_PATH as string | undefined)?.replace(/\/$/, '') ??
  '/llm';

const OPENAI_MODEL =
  (import.meta.env.VITE_OPENAI_MODEL as string | undefined) ?? 'gpt-4o-mini';

const TICKER_EXTRACTION_SYSTEM = `You map a user message to a single tradable
ticker symbol the analyst pipeline can research. Output JSON only.

Rules:
- If the user names a US-listed company, output its NYSE/Nasdaq ticker
  (Apple -> AAPL, Microsoft -> MSFT, Nvidia -> NVDA, Tesla -> TSLA, etc.).
- If the user names a major cryptocurrency, output the short ticker
  (Bitcoin -> BTC, Ethereum -> ETH, Solana -> SOL, etc.).
- If the user types a bare symbol (AAPL, BTC), echo it uppercased.
- If the message references multiple assets, pick the FIRST primary subject.
- If you cannot identify any single asset confidently, set ticker to null
  and explain in \`reason\`.

Set asset_class to 'equity', 'crypto', or 'unknown'.`;

const TICKER_SCHEMA = {
  type: 'object',
  properties: {
    ticker: { type: ['string', 'null'] },
    asset_class: { type: 'string', enum: ['equity', 'crypto', 'unknown'] },
    reason: { type: 'string' },
  },
  required: ['ticker', 'asset_class', 'reason'],
  additionalProperties: false,
} as const;

export type ClientTickerExtraction = {
  ticker: string | null;
  asset_class: 'equity' | 'crypto' | 'unknown';
  reason: string;
};

function chatCompletionsUrl(): string {
  return `${proxyBase}/v1/chat/completions`;
}

/** Browser → OpenAI via `/llm` — **development + explicit opt-in only**. */
export function shouldUseClientLlmTicker(): boolean {
  if (!import.meta.env.DEV) return false;
  if (import.meta.env.VITE_CLIENT_LLM_TICKER === '0') return false;
  return import.meta.env.VITE_CLIENT_LLM_TICKER === '1';
}

export async function extractTickerOpenAI(
  message: string,
  signal?: AbortSignal,
): Promise<ClientTickerExtraction> {
  const res = await fetch(chatCompletionsUrl(), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model: OPENAI_MODEL,
      messages: [
        { role: 'system', content: TICKER_EXTRACTION_SYSTEM },
        { role: 'user', content: message },
      ],
      response_format: {
        type: 'json_schema',
        json_schema: {
          name: 'ticker_extraction',
          strict: true,
          schema: TICKER_SCHEMA,
        },
      },
    }),
    signal,
  });

  if (!res.ok) {
    const t = await res.text().catch(() => '');
    throw new Error(`OpenAI ticker extraction failed (HTTP ${res.status}): ${t}`);
  }

  const data = (await res.json()) as {
    choices?: Array<{ message?: { content?: string | null } }>;
  };
  const raw = data.choices?.[0]?.message?.content;
  if (!raw || typeof raw !== 'string') {
    throw new Error('OpenAI response missing message content');
  }
  const parsed = JSON.parse(raw) as ClientTickerExtraction;
  const ac = parsed.asset_class;
  const asset_class: ClientTickerExtraction['asset_class'] =
    ac === 'equity' || ac === 'crypto' || ac === 'unknown' ? ac : 'unknown';
  return {
    ticker: parsed.ticker != null ? String(parsed.ticker).trim().toUpperCase() : null,
    asset_class,
    reason: parsed.reason ?? '',
  };
}
