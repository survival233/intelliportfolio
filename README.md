# IntelliPortfolio

Decision-support for portfolio managers and analysts: a **React + Tailwind** dashboard in `web/`, plus a **Python research pipeline** in `scripts/` (ingest, RAG index, MCP tools, analyst agent, evaluation).

## Repository layout

| Path | Purpose |
|------|---------|
| [`web/`](web/) | Vite + React + TypeScript UI (`npm run dev` from repo root). |
| [`scripts/`](scripts/) | Application pipeline: market data, ingestion, embeddings, MCP server, agent, eval. |
| [`.env.example`](.env.example) | Copy to `.env` at **repository root** (used by all Python entrypoints). |
| `data/` | Created at runtime by `ingest.py` — per-ticker artifacts (gitignored). |
| `briefs/` | Created at runtime by `analyst_agent.py` (gitignored). |

## Quick start

### Dashboard (frontend)

```bash
npm install
npm run dev
```

Opens the Vite app (default [http://localhost:5173](http://localhost:5173)).

### Research pipeline (Python)

From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r scripts/requirements.txt
cp .env.example .env
```

Then follow the end-to-end commands in [`scripts/README.md`](scripts/README.md) (ingest → build index → MCP server → analyst agent → eval).

All scripts resolve `data/` and `briefs/` to the **repo root** regardless of your current working directory.

## Requirements

- **Node.js** 18+ (for `web/`)
- **Python** 3.10+ (3.11+ recommended for `scripts/`)

## Publish to GitHub

This folder is already a git repository with an initial commit on branch `main`.

1. On [GitHub](https://github.com/new), create a **new empty repository** (no README, no `.gitignore` template—avoids merge conflicts).
2. Point your local `main` at that remote and push:

```bash
cd /path/to/intelliportfolio
git remote add origin https://github.com/<your-username>/<repo-name>.git
git push -u origin main
```

Use SSH instead if you prefer: `git@github.com:<your-username>/<repo-name>.git`.

If you use the [GitHub CLI](https://cli.github.com/): `brew install gh && gh auth login`, then from this directory run `gh repo create <repo-name> --private --source=. --remote=origin --push` (add `--public` if you want a public repo).

## Run on another machine

```bash
git clone https://github.com/<your-username>/<repo-name>.git
cd <repo-name>
npm install && npm run dev
```

For the Python pipeline on that machine, use the **Research pipeline** steps above and copy `.env` from `.env.example` (never commit real API keys).
