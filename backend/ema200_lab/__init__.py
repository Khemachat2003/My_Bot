"""ema200_lab — EMA200 retest-hold / break event research observer (read-only to trading).

Phase 1: config + detector + SQLite storage + backfill CLI + guarded live hook.
Does not modify Rule-Based/ML signal logic and never sends orders/signals.
"""

from __future__ import annotations

from backend.ema200_lab.config import load_config
from backend.ema200_lab.db import init_ema200_lab_db

__all__ = ["init_ema200_lab_db", "load_config"]
