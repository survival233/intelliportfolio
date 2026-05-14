/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string;
  /** OpenAI model for optional dev-only browser ticker calls (``VITE_CLIENT_LLM_TICKER=1``). */
  readonly VITE_OPENAI_MODEL?: string;
  /** Base path for dev OpenAI proxy (default ``/llm``). Only active during ``vite`` dev with ``OPENAI_API_KEY`` in env. */
  readonly VITE_LLM_PROXY_PATH?: string;
  /**
   * Dev-only: ``1`` = call OpenAI from the browser via the Vite ``/llm`` proxy.
   * Production / ``vite build`` never uses this path (no proxy; no key in the bundle).
   */
  readonly VITE_CLIENT_LLM_TICKER?: string;
  /**
   * ``1`` = before ``/api/chat``, call ``POST /api/extract-ticker`` so the chat handler skips
   * its extraction LLM (same OpenAI key on the server; two HTTP round-trips).
   */
  readonly VITE_PREFETCH_TICKER_VIA_API?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
