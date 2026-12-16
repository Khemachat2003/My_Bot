"""tick_touch_config — single versioned config for Tick Touch Research (time horizons).

โหมดเทรดหลัก:
- M1 (1 TF): จบหลักที่ 15 นาที (15 แท่ง) — แต่เก็บผลที่ 1/2/3/5/10/15/20/30/40 นาทีด้วย
- M5 (5 TF): จบหลักที่ 30 นาที (6 แท่ง) — เก็บผลที่ 5/10/15/25/30/50/100/200 นาที
ใช้ config เดียวกันทั้ง live (setup_feed) และ backfill/recompute
"""

from __future__ import annotations

import json
import os
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent / "tick_touch_config.json"
_DEFAULT = {
    "version": "tick_touch_research_v2",
    "cooldown_min": 30,
    "horizons_by_tf": {
        "M1": [1, 2, 3, 5, 10, 15, 20, 30, 40],
        "M5": [1, 2, 3, 5, 6, 10, 20, 40],
    },
    "primary_horizon_by_tf": {"M1": 15, "M5": 6},
}
_cache: dict = {"mtime": 0.0, "data": None}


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
        return _DEFAULT


def tf_minutes(tf: str) -> int:
    key = str(tf or "M1").upper()
    if key.startswith("M") and key[1:].isdigit():
        return max(1, int(key[1:]))
    return 1


def horizons_for_tf(cfg: dict, tf: str) -> list[int]:
    """Horizons เป็นจำนวนแท่งของ TF นั้น."""
    cfg = cfg or load_config()
    key = str(tf or "M1").upper()
    by_tf = cfg.get("horizons_by_tf") or {}
    raw = by_tf.get(key) or cfg.get("horizons") or [1, 2, 3, 5, 10, 15, 20, 30, 40]
    return sorted({int(x) for x in raw if int(x) > 0})


def horizon_minutes_for_tf(cfg: dict, tf: str) -> list[int]:
    """Horizons เป็น minutos จริง (แท่ง × ความยาว TF)."""
    cfg = cfg or load_config()
    step = tf_minutes(tf)
    return sorted({int(h) * step for h in horizons_for_tf(cfg, tf)})


def primary_horizon_for_tf(cfg: dict, tf: str) -> int:
    """Primary horizon เป็นจำนวนแท่ง."""
    cfg = cfg or load_config()
    key = str(tf or "M1").upper()
    by_tf = cfg.get("primary_horizon_by_tf") or {}
    if key in by_tf and by_tf[key]:
        return int(by_tf[key])
    return 15 if key == "M1" else 6


def primary_minutes_for_tf(cfg: dict, tf: str) -> int:
    """Primary horizon เป็นนาที: M1=15 นาที, M5=30 นาที."""
    return primary_horizon_for_tf(cfg, tf) * tf_minutes(tf)


def cooldown_minutes(cfg: dict | None = None) -> int:
    cfg = cfg or load_config()
    return int(cfg.get("cooldown_min", 30))
