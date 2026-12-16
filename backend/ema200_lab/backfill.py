"""ema200_lab.backfill — CLI backfill EMA200 research events from existing prices (M1).

Usage:
  python -m backend.ema200_lab.backfill [--symbols frxXAUUSD,frxEURUSD]
      [--timeframes M1,M5] [--start ISO] [--end ISO] [--db PATH] [--config PATH]
Uses the same detector/feature builder as live observer. Idempotent (UNIQUE key).
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import pandas as pd

from backend.db import connection as _conn
from backend.ema200_lab.config import load_config
from backend.ema200_lab.db import (
    existing_event_keys,
    init_ema200_lab_db,
    insert_events_batch,
)
from backend.ema200_lab.detector import (
    build_bars_from_m1,
    build_event_features,
    detect_events,
    normalize_bars,
    prepare_context,
)


def _db_path(db_path: str | Path | None = None) -> Path:
    return Path(db_path) if db_path is not None else Path(_conn.DB_PATH)


def _utc_iso(value: str) -> str:
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    return ts.isoformat()


def load_m1_from_db(
    symbol: str,
    db_path: str | Path | None = None,
    start: str | None = None,
    end: str | None = None,
    exclude_forming: bool = True,
    limit: int | None = None,
) -> pd.DataFrame:
    path = _db_path(db_path)
    if not path.exists():
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    try:
        sql = "SELECT ts, open, high, low, close FROM prices WHERE symbol = ?"
        params: list = [symbol]
        if start:
            sql += " AND ts >= ?"
            params.append(_utc_iso(start))
        if end:
            sql += " AND ts <= ?"
            params.append(_utc_iso(end))
        if limit is not None and int(limit) > 0:
            # ดึงเฉพาะ N แท่งล่าสุด (index (symbol, ts DESC)) แล้วย้อนลำดับให้เก่า→ใหม่
            sql += " ORDER BY ts DESC LIMIT ?"
            params.append(int(limit))
            rows = conn.execute(sql, params).fetchall()
            rows = rows[::-1]
        else:
            sql += " ORDER BY ts"
            rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close"])
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df.set_index("ts")
    df["volume"] = 0.0
    df = normalize_bars(df)
    df = df[~df.index.duplicated(keep="last")]
    if exclude_forming:
        now_floor = pd.Timestamp.now(tz="UTC").floor("min")
        df = df[df.index < now_floor]
    return df


def backfill(
    symbols: list[str] | None = None,
    timeframes: list[str] | None = None,
    db_path: str | Path | None = None,
    start: str | None = None,
    end: str | None = None,
    cfg: dict | None = None,
    chunk_size: int = 100,
) -> dict:
    cfg = cfg or load_config()
    symbols = symbols or list(cfg.get("symbols") or [])
    timeframes = timeframes or list(cfg.get("timeframes") or ["M1", "M5"])
    init_ema200_lab_db(db_path)
    stats: dict = {}
    for symbol in symbols:
        m1 = load_m1_from_db(symbol, db_path=db_path, start=start, end=end)
        if m1.empty:
            continue
        stats[symbol] = {}
        for tf in timeframes:
            bars = build_bars_from_m1(m1, tf)
            if len(bars) <= int(cfg.get("warmup_bars", 600)):
                stats[symbol][tf] = {"detected": 0, "inserted": 0, "skipped": 0}
                continue
            prepared = prepare_context(bars, cfg)
            events = detect_events(bars, symbol, tf, cfg=cfg, prepared=prepared)
            existing = existing_event_keys(symbol, tf, db_path=db_path)
            new_events = [e for e in events if (e["event_type"], e["bar_time_utc"]) not in existing]
            inserted = skipped = 0
            for start_i in range(0, len(new_events), chunk_size):
                chunk = new_events[start_i : start_i + chunk_size]
                pairs = [
                    (
                        ev,
                        build_event_features(bars, ev, cfg=cfg, prepared=prepared),
                    )
                    for ev in chunk
                ]
                ins, skp = insert_events_batch(pairs, db_path=db_path)
                inserted += ins
                skipped += skp
            stats[symbol][tf] = {
                "detected": len(events),
                "inserted": inserted,
                "skipped": skipped + (len(events) - len(new_events)),
            }
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill EMA200 Lab events from prices table")
    parser.add_argument("--symbols", help="comma-separated symbols (default: config symbols)")
    parser.add_argument("--timeframes", help="comma-separated TFs (default: M1,M5)")
    parser.add_argument("--start", help="UTC ISO lower bound for bar open")
    parser.add_argument("--end", help="UTC ISO upper bound for bar open")
    parser.add_argument("--db", help="SQLite DB path override (default: data/bot.db)")
    parser.add_argument("--config", help="config JSON path override")
    args = parser.parse_args(argv)
    cfg = load_config(args.config) if args.config else load_config()
    symbols = [s.strip() for s in args.symbols.split(",")] if args.symbols else None
    timeframes = (
        [s.strip().upper() for s in args.timeframes.split(",")] if args.timeframes else None
    )
    print(
        f"[ema200_lab] backfill symbols={symbols or cfg.get('symbols')} tf={timeframes or cfg.get('timeframes')}"
    )
    stats = backfill(
        symbols=symbols,
        timeframes=timeframes,
        db_path=args.db,
        start=args.start,
        end=args.end,
        cfg=cfg,
    )
    for sym, by_tf in stats.items():
        for tf, s in by_tf.items():
            print(
                f"[ema200_lab] {sym} {tf}: detected={s['detected']} inserted={s['inserted']} skipped={s['skipped']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
