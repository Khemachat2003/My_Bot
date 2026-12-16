"""tick_touch_research — multi-horizon outcome resolver for Tick Touch Research.

- live: เรียกจาก setup_feed._resolve_pending_signals (ทุกแท่ง M1 ใหม่) — ใช้ last_price จริง
- backfill: CLI `python -m backend.tick_touch_research` — คำนวณจาก prices (M1 close)
  แบบ causal: ใช้ close ของแท่ง M1 ที่ปิดแล้ว ณ/ก่อน target_time เท่านั้น

กติกา: primary outcome (M1=15 นาที, M5=30 นาที) เขียนลง tick_touch_log.result/exit_price/
exit_time/horizon_min (เพื่อให้ API/หน้าเว็บเดิมใช้ต่อ) และทุก horizon เก็บใน tick_touch_outcomes
"""

from __future__ import annotations

import argparse
from bisect import bisect_right

import pandas as pd

from backend import db
from backend.tick_touch_config import (
    horizon_minutes_for_tf,
    load_config,
    primary_minutes_for_tf,
)


def _result_for(direction: str, entry: float, exit_price: float) -> str:
    d = str(direction or "CALL").upper()
    if d == "CALL":
        return "WIN" if exit_price > entry else ("LOSE" if exit_price < entry else "DRAW")
    return "WIN" if exit_price < entry else ("LOSE" if exit_price > entry else "DRAW")


def _parse_ts(value: str) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    return ts


def resolve_live(
    symbol: str,
    last_price: float,
    now: pd.Timestamp,
    cfg: dict | None = None,
) -> int:
    """ประเมิน horizon ที่ครบกำหนด ณ ตอนนี้จาก last_price (idempotent)."""
    if last_price is None or last_price <= 0:
        return 0
    cfg = cfg or load_config()
    now_ts = _parse_ts(now.isoformat()) if not isinstance(now, pd.Timestamp) else now
    if now_ts.tzinfo is None:
        now_ts = now_ts.tz_localize("UTC")
    else:
        now_ts = now_ts.tz_convert("UTC")
    # ดึงเฉพาะแถวที่ยังมี horizon ค้าง: ช่วง max horizon + 5 นาที หรือยัง PENDING
    max_hz = max(max(horizon_minutes_for_tf(cfg, tf)) for tf in ("M1", "M5"))
    since = (now_ts - pd.Timedelta(minutes=max_hz + 5)).isoformat()
    try:
        rows = db.fetch_tick_touch_active(symbol=symbol, since_iso=since)
    except Exception:
        rows = []
    if not rows:
        return 0
    outcomes = db.fetch_tick_touch_outcomes([int(r["id"]) for r in rows])
    changed = 0
    for r in rows:
        log_id = int(r["id"])
        tf = str(r.get("tf") or "M1").upper()
        try:
            sig_ts = _parse_ts(r["signal_time"])
        except Exception:
            continue
        elapsed_min = (now_ts - sig_ts).total_seconds() / 60.0
        hz_mins = horizon_minutes_for_tf(cfg, tf)
        primary_min = primary_minutes_for_tf(cfg, tf)
        existing = outcomes.get(log_id, {})
        for hmin in hz_mins:
            if hmin in existing:
                continue
            if elapsed_min + 1e-6 < hmin:
                continue
            res = _result_for(
                r.get("direction") or "CALL", float(r["entry_price"]), float(last_price)
            )
            db.upsert_tick_touch_outcome(
                log_id, hmin, float(last_price), res, now_ts.isoformat(), src="live"
            )
            existing[hmin] = {
                "horizon_min": hmin,
                "result": res,
                "exit_price": round(float(last_price), 5),
                "exit_time": now_ts.isoformat(),
            }
            changed += 1
        p = existing.get(primary_min)
        if p and (r.get("result") == "PENDING" or int(r.get("horizon_min") or 0) != primary_min):
            target = (sig_ts + pd.Timedelta(minutes=primary_min)).isoformat()
            db.update_tick_touch_primary(
                log_id,
                primary_min,
                float(p["exit_price"]),
                str(p["result"]),
                str(p["exit_time"]),
                target_time=target,
            )
    return changed


def _load_prices(symbol: str, db_path: str | None = None) -> tuple[list, list]:
    import sqlite3

    from backend.db import connection as _conn

    path = db_path or str(_conn.DB_PATH)
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    try:
        rows = conn.execute(
            "SELECT ts, close FROM prices WHERE symbol = ? ORDER BY ts ASC", (symbol,)
        ).fetchall()
    finally:
        conn.close()
    ts_list = []
    close_list = []
    for ts, close in rows:
        try:
            t = _parse_ts(ts)
        except Exception:
            continue
        if close is None:
            continue
        ts_list.append(t)
        close_list.append(float(close))
    return ts_list, close_list


def _exit_at_horizon(
    ts_list: list, close_list: list, sig_ts: pd.Timestamp, horizon_min: int
) -> tuple[float, str] | None:
    """causal: close ของแท่ง M1 ที่ปิดแล้ว ณ/ก่อน target time (<= target - 1 นาที)."""
    target_close_cutoff = sig_ts + pd.Timedelta(minutes=horizon_min) - pd.Timedelta(minutes=1)
    idx = bisect_right(ts_list, target_close_cutoff) - 1
    if idx < 0 or idx >= len(ts_list):
        return None
    return close_list[idx], ts_list[idx].isoformat()


def recompute_all(
    db_path: str | None = None,
    symbol: str | None = None,
    cfg: dict | None = None,
    verbose: bool = True,
) -> dict:
    from pathlib import Path

    from backend.db import connection as _conn

    prev = _conn.DB_PATH
    if db_path is not None:
        _conn.DB_PATH = Path(db_path)
    try:
        return _recompute_all_body(db_path=db_path, symbol=symbol, cfg=cfg, verbose=verbose)
    finally:
        _conn.DB_PATH = prev


def _recompute_all_body(
    db_path: str | None = None,
    symbol: str | None = None,
    cfg: dict | None = None,
    verbose: bool = True,
) -> dict:
    """คำนวณ outcomes ทุก horizon จาก prices ย้อนหลังสำหรับ tick_touch_log ที่มีอยู่."""
    cfg = cfg or load_config()
    try:
        db.init_db()
    except Exception:
        pass
    rows = db.fetch_all_tick_touch(symbol=symbol)
    if not rows:
        return {"rows": 0, "outcomes": 0, "primary_updated": 0, "missing": 0}
    now_ts = pd.Timestamp.now(tz="UTC")
    sym_rows: dict[str, list[dict]] = {}
    for r in rows:
        sym_rows.setdefault(r["symbol"], []).append(r)
    total_out = 0
    total_primary = 0
    missing = 0
    for sym, srows in sym_rows.items():
        ts_list, close_list = _load_prices(sym, db_path=db_path)
        if not ts_list:
            missing += len(srows)
            continue
        outcomes_existing = db.fetch_tick_touch_outcomes([int(r["id"]) for r in srows])
        for r in srows:
            log_id = int(r["id"])
            tf = str(r.get("tf") or "M1").upper()
            try:
                sig_ts = _parse_ts(r["signal_time"])
            except Exception:
                continue
            entry = float(r["entry_price"])
            direction = r.get("direction") or "CALL"
            hz_mins = horizon_minutes_for_tf(cfg, tf)
            primary_min = primary_minutes_for_tf(cfg, tf)
            existing = outcomes_existing.get(log_id, {})
            primary_exit = None
            for hmin in hz_mins:
                if hmin in existing:
                    if hmin == primary_min:
                        primary_exit = existing[hmin]
                    continue
                target = sig_ts + pd.Timedelta(minutes=hmin)
                if target > now_ts:
                    continue
                res = _exit_at_horizon(ts_list, close_list, sig_ts, hmin)
                if res is None:
                    # ยังไม่มีแท่งที่ปิด ณ target (เช่นข้อมูลราคาไม่พอ) — ถ้าเลยเวลาแล้วข้าม
                    if target <= now_ts:
                        missing += 1
                    continue
                exit_price, exit_time = res
                outcome = _result_for(direction, entry, exit_price)
                db.upsert_tick_touch_outcome(
                    log_id, hmin, exit_price, outcome, exit_time, src="backfill"
                )
                total_out += 1
                if hmin == primary_min:
                    primary_exit = {
                        "exit_price": exit_price,
                        "result": outcome,
                        "exit_time": exit_time,
                    }
            if primary_exit and (
                r.get("result") == "PENDING"
                or int(r.get("horizon_min") or 0) != primary_min
                or r.get("exit_price") != round(float(primary_exit["exit_price"]), 5)
                or r.get("result") != primary_exit["result"]
            ):
                target_iso = (sig_ts + pd.Timedelta(minutes=primary_min)).isoformat()
                db.update_tick_touch_primary(
                    log_id,
                    primary_min,
                    float(primary_exit["exit_price"]),
                    str(primary_exit["result"]),
                    str(primary_exit["exit_time"]),
                    target_time=target_iso,
                )
                total_primary += 1
    out = {
        "rows": len(rows),
        "outcomes": total_out,
        "primary_updated": total_primary,
        "missing": missing,
    }
    if verbose:
        print(f"[tick_touch_research] recompute {out} version={cfg.get('version')}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tick Touch Research multi-horizon backfill")
    parser.add_argument("--symbol", help="symbol only (default all)")
    parser.add_argument("--db", help="SQLite DB path override")
    parser.add_argument("--config", help="config JSON path override")
    args = parser.parse_args(argv)
    cfg = load_config(args.config) if args.config else load_config()
    recompute_all(db_path=args.db, symbol=args.symbol, cfg=cfg, verbose=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
