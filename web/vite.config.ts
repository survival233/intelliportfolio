import path from 'node:path';
import { fileURLToPath } from 'node:url';

import react from '@vitejs/plugin-react';
import { defineConfig, loadEnv } from 'vite';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig(({ mode, command }) => {
  const repoRoot = path.resolve(__dirname, '..');
  const env = loadEnv(mode, repoRoot, '');
  const openaiKey = env.OPENAI_API_KEY || process.env.OPENAI_API_KEY || '';
  const isServe = command === 'serve';

  return {
    plugins: [react()],
    envDir: repoRoot,
    server: {
      port: 5173,
      host: true,
      // ``vite build`` does not run a dev server — no proxy exists in static output.
      // Register ``/llm`` only during ``vite`` dev when a key is available.
      ...(isServe && openaiKey
        ? {
            proxy: {
              '/llm': {
                target: 'https://api.openai.com',
                changeOrigin: true,
                rewrite: (p) => p.replace(/^\/llm/, ''),
                configure: (proxy) => {
                  proxy.on('proxyReq', (proxyReq) => {
                    proxyReq.setHeader('Authorization', `Bearer ${openaiKey}`);
                  });
                },
              },
            },
          }
        : {}),
    },
  };
});
