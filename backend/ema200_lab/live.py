"""ema200_lab.live — guarded live observer called from setup_feed when a new M1 bar arrives.

All errors are swallowed/logged so the trading engine is never affected.
"""

from __future__ import annotations

import traceback

import pandas as pd

from backend.ema200_lab.backfill import load_m1_from_db
from backend.ema200_lab.config import live_enabled, load_config
from backend.ema200_lab.db import fetch_ml_latest_snapshot, insert_event
from backend.ema200_lab.detector import (
    build_bars_from_m1,
    build_event_features,
    detect_events,
    normalize_bars,
    prepare_context,
)


def _combined_recent_m1(symbol: str, engine_buffer: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    limit = int(cfg.get("live_history_bars", 5000))
    try:
        buf = normalize_bars(engine_buffer)
        closed_buf = buf.iloc[:-1] if len(buf) > 1 else buf.iloc[0:0]
    except Exception:
        return pd.DataFrame()
    if closed_buf.empty:
        return pd.DataFrame()
    latest_closed = closed_buf.index[-1]
    # อ่านเฉพาะ N แท่งล่าสุดจาก DB (ไม่สแกน 50k แถวทุกนาที — observer ต้องไม่หน่วงระบบหลัก)
    hist = load_m1_from_db(symbol, exclude_forming=True, limit=limit)
    if not hist.empty:
        hist = hist[hist.index <= latest_closed]
    parts = [p for p in (hist, closed_buf) if p is not None and not p.empty]
    if not parts:
        return pd.DataFrame()
    combined = pd.concat(parts).sort_index()
    combined = combined[~combined.index.duplicated(keep="last")]
    return normalize_bars(combined.tail(limit))


def observe_engine(engine) -> dict:
    """Called after setup_feed detects a new bar timestamp. Never raises."""
    cfg = load_config()
    if not live_enabled(cfg):
        return {"enabled": False}
    try:
        symbol = getattr(engine, "symbol", None)
        if not symbol:
            return {"events": 0}
        if cfg.get("symbols") and symbol not in cfg["symbols"]:
            return {"events": 0, "skipped_symbol": True}
        m1 = _combined_recent_m1(symbol, engine.buffer, cfg)
        if m1.empty:
            return {"events": 0}
        now_latest = m1.index[-1]
        ml_ctx = fetch_ml_latest_snapshot()
        h1_engine = getattr(engine, "_h1_closes", None)
        inserted = 0
        resolved = 0
        tfs = [str(t).upper() for t in (cfg.get("timeframes") or ["M1", "M5"])]
        for tf in tfs:
            if tf == "M5" and now_latest.minute % 5 != 4:
                continue
            bars = build_bars_from_m1(m1, tf)
            if bars.empty:
                continue
            if len(bars) <= int(cfg.get("warmup_bars", 600)):
                continue
            prepared = prepare_context(bars, cfg)
            events = detect_events(bars, symbol, tf, cfg=cfg, prepared=prepared, only_last_bar=True)
            for ev in events:
                if ev.get("bar_index") != len(bars) - 1:
                    continue
                features = build_event_features(
                    bars,
                    ev,
                    cfg=cfg,
                    prepared=prepared,
                    ml_context=ml_ctx,
                    h1_closes=h1_engine,
                )
                event_id, ok = insert_event(ev, features)
                if ok:
                    inserted += 1
                    try:
                        from backend.ema200_lab.signal_bridge import emit_retest_signal

                        emit_retest_signal(ev, features, event_id, cfg=cfg)
                    except Exception as _se:
                        print(f"[ema200_lab] Phase4 bridge error ({symbol} {tf}): {_se}")
            try:
                from backend.ema200_lab.tracker import update_pending_live

                resolved += update_pending_live(bars, prepared, symbol, tf, cfg=cfg)
            except Exception as _te:
                print(f"[ema200_lab] tracker live error ({symbol} {tf}): {_te}")
        return {"events": inserted, "resolved": resolved}
    except Exception as e:
        print(f"[ema200_lab] live observer error ({getattr(engine, 'symbol', '?')}): {e}")
        traceback.print_exc()
        return {"events": 0, "error": str(e)}
