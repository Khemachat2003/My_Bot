"""sr_zone_backfill — คำนวณ PA/S-R zone ย้อนหลังให้ setup_signals เดิม (M5)

ใช้เมื่อ deploy ครั้งแรกแล้วยังไม่มีตัวอย่าง PA บนกราฟ:
- คำนวณ `_check_pa_confirmation_history` (zone proximity) ณ แท่งสัญญาณย้อนหลัง
- เก็บผลไว้ที่ conditions_log_json["_pa_zone"] (ไม่แก้ c6_pa เดิม/คะแนน)
- ถ้า PA ผ่าน → บันทึกโซนลงตาราง `sr_zones` (idempotent ต่อ signal_id)

Usage:
  python -m backend.sr_zone_backfill --symbols frxXAUUSD --limit 30
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from backend import setup_scorer as sc
from backend.db import connection as _conn
from backend.db import sr_zones as sr_db
from backend.ema200_lab.backfill import load_m1_from_db
from backend.ema200_lab.detector import build_bars_from_m1


def backfill(
    symbols: list[str], limit: int = 30, db_path: str | None = None, dry_run: bool = False
):
    path = str(Path(db_path) if db_path else Path(_conn.DB_PATH))
    cfg = sc.load_config() or {}
    lookback = int(cfg.get("pa_history_max_bars", 1000) or 1000)
    tol_atr = float(cfg.get("pa_zone_tol_atr", 0.5))
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    out: list[dict] = []
    try:
        for sym in symbols:
            m1 = load_m1_from_db(sym, db_path=path, exclude_forming=False)
            if m1.empty:
                continue
            m5 = build_bars_from_m1(m1, "M5")
            if m5.empty:
                continue
            atr_series = sc._calc_atr(m5["high"], m5["low"], m5["close"], 14)
            rows = conn.execute(
                "SELECT id, signal_time, symbol, timeframe, direction, conditions_log_json "
                "FROM setup_signals WHERE symbol = ? AND timeframe = 'M5' "
                "ORDER BY id DESC LIMIT ?",
                (sym, int(limit)),
            ).fetchall()
            for r in rows:
                try:
                    sig_ts = pd.Timestamp(r["signal_time"])
                    if sig_ts.tzinfo is None:
                        sig_ts = sig_ts.tz_localize("UTC")
                    flush = sig_ts.floor("5min")
                    bar_open = flush - pd.Timedelta(minutes=5)
                    hist = m5.loc[:bar_open]
                    if hist.empty or hist.index[-1] != bar_open:
                        continue
                    direction = str(r["direction"] or "").upper()
                    if direction not in ("CALL", "PUT"):
                        continue
                    bar = hist.iloc[-1]
                    zlo, zhi = sc._sr_zone_for_bar(bar, direction)
                    atr = float(atr_series.loc[bar_open])
                    res = sc._check_pa_confirmation_history(
                        hist,
                        direction,
                        zone_lo=zlo,
                        zone_hi=zhi,
                        atr=atr,
                        tol_atr=tol_atr,
                        lookback=lookback,
                    )
                    res["computed_backfill_at"] = datetime.now(timezone.utc).isoformat()
                    try:
                        log = json.loads(r["conditions_log_json"] or "{}")
                    except Exception:
                        log = {}
                    log["_pa_zone"] = res
                    if not dry_run:
                        conn.execute(
                            "UPDATE setup_signals SET conditions_log_json=? WHERE id=?",
                            (json.dumps(log, ensure_ascii=False, default=str), int(r["id"])),
                        )
                        conn.commit()
                    if not dry_run and res.get("pass") and res.get("sr_zone_low") is not None:
                        exists = conn.execute(
                            "SELECT id FROM sr_zones WHERE signal_id=?", (int(r["id"]),)
                        ).fetchone()
                        if not exists:
                            sr_db.insert_sr_zone(
                                signal_id=int(r["id"]),
                                symbol=sym,
                                timeframe="M5",
                                direction=direction,
                                signal_time=r["signal_time"],
                                zone_low=float(res["sr_zone_low"]),
                                zone_high=float(res["sr_zone_high"]),
                                pa_type=res.get("pa_type"),
                                pa_bar_time=res.get("pa_bar"),
                                pa_zone_low=res.get("pa_zone_low"),
                                pa_zone_high=res.get("pa_zone_high"),
                                pa_bars_back=res.get("pa_bars_back"),
                            )
                    out.append(
                        {
                            "id": int(r["id"]),
                            "signal_time": r["signal_time"],
                            "symbol": sym,
                            "direction": direction,
                            "bar_open": str(bar_open),
                            "pass": bool(res.get("pass")),
                            "pa_type": res.get("pa_type"),
                            "pa_bar": res.get("pa_bar"),
                            "pa_bars_back": res.get("pa_bars_back"),
                            "sr_zone_low": res.get("sr_zone_low"),
                            "sr_zone_high": res.get("sr_zone_high"),
                            "note": res.get("note"),
                        }
                    )
                except Exception as e:
                    print(f"[sr_zone_backfill] signal #{r['id']} error: {e}")
    finally:
        conn.close()
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill PA/S-R zone for old setup signals")
    parser.add_argument("--symbols", default="frxXAUUSD")
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--db")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    prev = _conn.DB_PATH
    if args.db:
        _conn.DB_PATH = Path(args.db)
    try:
        res = backfill(
            [s.strip() for s in args.symbols.split(",") if s.strip()],
            limit=args.limit,
            db_path=args.db,
            dry_run=args.dry_run,
        )
    finally:
        _conn.DB_PATH = prev
    passed = [x for x in res if x["pass"]]
    print(f"[sr_zone_backfill] scanned={len(res)} pa_pass={len(passed)}")
    for x in passed[:10]:
        print(
            f"  #{x['id']} {x['signal_time']} {x['direction']} PA={x['pa_type']} "
            f"bars_back={x['pa_bars_back']} zone={x['sr_zone_low']}–{x['sr_zone_high']} "
            f"pa_bar={x['pa_bar']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
