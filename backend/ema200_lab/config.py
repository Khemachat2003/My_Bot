"""ema200_lab.config — single versioned config file for the EMA200 research observer."""

from __future__ import annotations

import json
import os
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"
_cache = {"mtime": 0.0, "data": None}


def load_config(path: str | os.PathLike | None = None) -> dict:
    p = Path(path) if path else CONFIG_PATH
    try:
        mtime = os.stat(p).st_mtime
        if path is None and _cache["data"] is not None and _cache["mtime"] == mtime:
            return _cache["data"]
        with open(p, encoding="utf-8") as f:
            cfg = json.load(f)
        if path is None:
            _cache.update(mtime=mtime, data=cfg)
        return cfg
    except Exception:
        if path is None and _cache["data"] is not None:
            return _cache["data"]
        raise


def live_enabled(cfg: dict | None = None) -> bool:
    """Env override EMA200_LAB_ENABLED=0/1/false/true > config live_enabled."""
    raw = os.getenv("EMA200_LAB_ENABLED")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in ("1", "true", "yes", "on")
    cfg = cfg if cfg is not None else load_config()
    return bool(cfg.get("live_enabled", True))


def horizons_for_tf(cfg: dict, tf: str) -> list[int]:
    # legacy override: config ที่ยังระบุ "horizons" + "label_horizon_bars" ตรง ๆ
    if cfg.get("horizons"):
        return sorted({int(x) for x in cfg["horizons"] if int(x) > 0})
    key = str(tf or "").upper()
    by_tf = cfg.get("horizons_by_tf") or {}
    raw = by_tf.get(key) or [5, 10, 20, 40]
    return sorted({int(x) for x in raw if int(x) > 0})


def primary_horizon_for_tf(cfg: dict, tf: str) -> int:
    if cfg.get("horizons"):
        return int(cfg.get("label_horizon_bars", 20))
    key = str(tf or "").upper()
    by_tf = cfg.get("primary_horizon_by_tf") or {}
    if key in by_tf and by_tf[key]:
        return int(by_tf[key])
    return int(cfg.get("label_horizon_bars", 20))


def signal_enabled(cfg: dict | None = None) -> bool:
    """Phase 4 feature flag (default OFF): ส่ง retest_hold เข้าท่อ setup_signals เดิม.

    Env override EMA200_LAB_SIGNAL_ENABLED=1/0 > config retest_signal_enabled (default false).
    """
    raw = os.getenv("EMA200_LAB_SIGNAL_ENABLED")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in ("1", "true", "yes", "on")
    cfg = cfg if cfg is not None else load_config()
    return bool(cfg.get("retest_signal_enabled", False))
