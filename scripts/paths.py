"""Repository-root paths for CLI scripts (works from any cwd)."""

from __future__ import annotations

from pathlib import Path

# scripts/paths.py -> scripts/ -> repo root
REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
BRIEFS_DIR = REPO_ROOT / "briefs"
