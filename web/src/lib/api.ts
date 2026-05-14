// Typed client for the analyst HTTP API (scripts/api_server.py).
//
// Override the base URL by setting VITE_API_BASE_URL when running Vite
// (defaults to http://127.0.0.1:8001).
//
// Ticker extraction uses the **server** OpenAI key via:
// - ``POST /api/chat`` with ``{ message }`` (default), or
// - ``extractTicker()`` → ``POST /api/extract-ticker`` (BFF, safe for static builds), or
// - optional bare-symbol shortcut + ``ticker`` on ``POST /api/chat`` to skip one LLM round.
//
// Dev-only: ``VITE_CLIENT_LLM_TICKER=1`` + Vite ``/llm`` proxy → browser OpenAI (see openai.ts).

import { extractTickerOpenAI, shouldUseClientLlmTicker } from './openai';

const API_BASE_URL =
  (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? 'http://127.0.0.1:8001';

function tryExtractTickerFast(message: string): {
  ticker: string;
  asset_class: 'equity' | 'crypto' | 'unknown';
  reason: string;
} | null {
  const s = message.trim();
  if (/^[A-Za-z]{1,5}$/.test(s)) {
    return { ticker: s.toUpperCase(), asset_class: 'unknown', reason: 'bare symbol' };
  }
  return null;
}

/** Same-origin BFF: natural language → ticker (server ``OPENAI_API_KEY``). */
export type TickerExtraction = {
  ticker: string | null;
  asset_class: 'equity' | 'crypto' | 'unknown';
  reason: string;
  extract_ms: number;
};

export async function extractTicker(
  message: string,
  signal?: AbortSignal,
): Promise<TickerExtraction> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}/api/extract-ticker`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message }),
      signal,
    });
  } catch (err) {
    const reason = err instanceof Error ? err.message : String(err);
    throw new ApiError(
      0,
      `Could not reach the analyst API at ${API_BASE_URL}. (${reason})`,
    );
  }

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (body && typeof body.detail === 'string') {
        detail = body.detail;
      } else if (body && body.detail) {
        detail = JSON.stringify(body.detail);
      }
    } catch {
      // ignore
    }
    throw new ApiError(res.status, detail);
  }

  const data = (await res.json()) as TickerExtraction;
  const ac = data.asset_class;
  const asset_class: TickerExtraction['asset_class'] =
    ac === 'equity' || ac === 'crypto' || ac === 'unknown' ? ac : 'unknown';
  return {
    ticker: data.ticker != null ? String(data.ticker).trim().toUpperCase() : null,
    asset_class,
    reason: data.reason ?? '',
    extract_ms: typeof data.extract_ms === 'number' ? data.extract_ms : 0,
  };
}

function shouldPrefetchTickerViaBff(): boolean {
  return import.meta.env.VITE_PREFETCH_TICKER_VIA_API === '1';
}

export type AssetClass = 'equity' | 'crypto';

export type RecentDevelopment = {
  headline: string;
  impact: string;
  citation: string;
};

export type Brief = {
  ticker: string;
  as_of: string;
  company_profile: {
    name: string;
    sector: string;
    industry: string;
    business_summary_1line: string;
  };
  quantitative_summary: {
    valuation: string;
    profitability: string;
    growth: string;
    balance_sheet: string;
    performance_1y: string;
  };
  recent_developments: RecentDevelopment[];
  bull_case: string[];
  bear_case: string[];
  key_uncertainties: string[];
  macro_context_note: string;
  qualitative_outlook: string;
  data_gaps: string[];
};

export type ChatResponse = {
  ticker: string;
  asset_class: AssetClass;
  answer: string;
  brief: Brief;
  timings_ms: Record<string, number>;
  /** True when today's saved brief was reused (no MCP agent run). */
  cache_hit?: boolean;
};

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
    this.name = 'ApiError';
  }
}

export async function chat(message: string, signal?: AbortSignal): Promise<ChatResponse> {
  const fast = tryExtractTickerFast(message);
  let tickerBody: { ticker?: string; asset_class?: string } = {};
  if (fast) {
    tickerBody = { ticker: fast.ticker, asset_class: fast.asset_class };
  } else if (shouldUseClientLlmTicker()) {
    try {
      const ex = await extractTickerOpenAI(message, signal);
      if (ex.ticker) {
        tickerBody = { ticker: ex.ticker, asset_class: ex.asset_class };
      }
    } catch {
      // Fall back: server extracts inside /api/chat
    }
  } else if (shouldPrefetchTickerViaBff()) {
    try {
      const ex = await extractTicker(message, signal);
      if (ex.ticker) {
        tickerBody = { ticker: ex.ticker, asset_class: ex.asset_class };
      }
    } catch {
      // Fall back: server extracts inside /api/chat
    }
  }

  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, ...tickerBody }),
      signal,
    });
  } catch (err) {
    const reason = err instanceof Error ? err.message : String(err);
    throw new ApiError(
      0,
      `Could not reach the analyst API at ${API_BASE_URL}. ` +
        `Start it with: python scripts/api_server.py  (${reason})`,
    );
  }

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (body && typeof body.detail === 'string') {
        detail = body.detail;
      } else if (body && body.detail) {
        detail = JSON.stringify(body.detail);
      }
    } catch {
      // fall through to status-only message
    }
    throw new ApiError(res.status, detail);
  }

  return (await res.json()) as ChatResponse;
}

export async function health(): Promise<{
  ok: boolean;
  mcp_url: string;
  model: string;
  openai_key_present: boolean;
  langchain_agent?: boolean;
  chroma?: { enabled: boolean; host: string; collection: string };
}> {
  const res = await fetch(`${API_BASE_URL}/api/health`);
  if (!res.ok) throw new ApiError(res.status, `health check failed (HTTP ${res.status})`);
  return res.json();
}
