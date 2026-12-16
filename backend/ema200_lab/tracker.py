"""ema200_lab.tracker — Phase 2 outcome tracker + labels for EMA200 events.

Causal: outcomes at horizon h use only bars after event bar up to i+h.
Labels:
  break_down/up: false_break = close back on original side within fake_window_bars (10);
                 true_break  = no reclaim in that window AND mfe(20b) >= cont_atr; else inconclusive
  retest_hold_long/short: success = +R touched before -R within label_horizon_bars (20);
                          fail = -R before +R; else timeout
Tie rule (+R and -R touched in same bar) counts as -1R first (conservative).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from backend.ema200_lab.backfill import build_bars_from_m1, load_m1_from_db
from backend.ema200_lab.config import load_config
from backend.ema200_lab.db import (
    fetch_pending_events,
    init_ema200_lab_db,
    save_outcomes_batch,
)
from backend.ema200_lab.detector import prepare_context


def _event_index(bars: pd.DataFrame, event: dict) -> int | None:
    if event.get("bar_index") is not None:
        try:
            idx = int(event["bar_index"])
            if 0 <= idx < len(bars):
                return idx
        except Exception:
            pass
    ts_raw = event.get("bar_open_utc")
    if not ts_raw:
        return None
    ts = pd.Timestamp(ts_raw)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    try:
        pos = bars.index.get_indexer([ts], method="pad")[0]
    except Exception:
        return None
    if pos < 0 or bars.index[pos] != ts:
        return None
    return int(pos)


def _first_touch_winner(
    high: np.ndarray,
    low: np.ndarray,
    start: int,
    steps: int,
    entry: float,
    atr: float,
    sign: int,
    r_atr: float,
) -> tuple[str | None, int | None]:
    """คืน (winner, step) โดย winner = '+1R_first'/'-1R_first'; tie same bar = -1R_first."""
    plus_level = entry + sign * r_atr * atr
    minus_level = entry - sign * r_atr * atr
    plus_step = None
    minus_step = None
    for step in range(1, steps + 1):
        j = start + step - 1
        if sign > 0:
            plus_hit = high[j] >= plus_level
            minus_hit = low[j] <= minus_level
        else:
            plus_hit = low[j] <= plus_level
            minus_hit = high[j] >= minus_level
        if plus_hit and plus_step is None:
            plus_step = step
        if minus_hit and minus_step is None:
            minus_step = step
        if plus_step is not None or minus_step is not None:
            break
    if plus_step is None and minus_step is None:
        return None, None
    if plus_step is not None and minus_step is not None and plus_step == minus_step:
        return "-1R_first", minus_step
    if minus_step is None or (plus_step is not None and plus_step < minus_step):
        return "+1R_first", plus_step
    return "-1R_first", minus_step


def compute_outcomes(
    bars: pd.DataFrame,
    event: dict,
    cfg: dict | None = None,
    prepared: dict | None = None,
) -> tuple[list[dict], str, str] | None:
    """คืน (outcomes, label, label_params_version) หรือ None ถ้าแท่งอนาคตยังไม่พอ."""
    cfg = cfg or load_config()
    ctx = prepared if prepared is not None else prepare_context(bars, cfg)
    df = ctx["bars"]
    i = _event_index(df, event)
    if i is None:
        return None
    horizons = [int(h) for h in (cfg.get("horizons") or [5, 10, 20, 40])]
    label_h = int(cfg.get("label_horizon_bars", 20))
    needed = max(max(horizons), label_h)
    if i + needed >= len(df):
        return None

    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    ema200 = ctx["ema200"].to_numpy(dtype=float)
    entry = float(
        event.get("reference_price") if event.get("reference_price") is not None else close[i]
    )
    atr_val = event.get("atr")
    atr_val = float(atr_val) if atr_val is not None else float(ctx["atr"].iloc[i])
    if not np.isfinite(atr_val) or atr_val <= 0:
        return None
    direction = str(event.get("direction") or "CALL").upper()
    sign = 1 if direction == "CALL" else -1
    event_type = str(event.get("event_type") or "")
    r_atr = float(cfg.get("r_atr", 1.0))
    fake_window = int(cfg.get("fake_window_bars", 10))
    cont_atr = float(cfg.get("cont_atr", 1.0))

    original_side = "above" if event_type in ("retest_hold_long", "break_down") else "below"
    # first reclaim step relative to original side of EMA200 (future bars only)
    reclaim_step = None
    for step in range(1, needed + 1):
        j = i + step
        ok = close[j] > ema200[j] if original_side == "above" else close[j] < ema200[j]
        if ok:
            reclaim_step = step
            break

    winner, winner_step = _first_touch_winner(high, low, i + 1, needed, entry, atr_val, sign, r_atr)
    params_version = str(cfg.get("version", "unversioned"))

    outcomes: list[dict] = []
    for h in horizons:
        lo = i + 1
        hi = i + h + 1
        if sign > 0:
            mfe = max(0.0, float(np.max(high[lo:hi]) - entry) / atr_val)
            mae = max(0.0, float(entry - np.min(low[lo:hi])) / atr_val)
        else:
            mfe = max(0.0, float(entry - np.min(low[lo:hi])) / atr_val)
            mae = max(0.0, float(np.max(high[lo:hi]) - entry) / atr_val)
        close_ret = sign * (float(close[i + h]) - entry) / atr_val
        reclaimed = bool(reclaim_step is not None and reclaim_step <= h)
        bars_to_reclaim = int(reclaim_step) if reclaimed else None
        if winner is not None and winner_step is not None and winner_step <= h:
            first_touch = winner
        else:
            first_touch = "timeout"
        outcomes.append(
            {
                "horizon": h,
                "mfe_atr": round(mfe, 6),
                "mae_atr": round(mae, 6),
                "close_ret_atr": round(close_ret, 6),
                "reclaimed": 1 if reclaimed else 0,
                "bars_to_reclaim": bars_to_reclaim,
                "first_touch": first_touch,
                "params_version": params_version,
            }
        )

    # outcome label (fixed label window from config)
    if event_type in ("retest_hold_long", "retest_hold_short"):
        if winner is not None and winner_step is not None and winner_step <= label_h:
            label = "success" if winner == "+1R_first" else "fail"
        else:
            label = "timeout"
    else:
        # break events
        if reclaim_step is not None and reclaim_step <= fake_window:
            label = "false_break"
        else:
            # mfe over label_h bars in event direction
            if sign > 0:
                mfe_label = max(0.0, float(np.max(high[i + 1 : i + label_h + 1]) - entry) / atr_val)
            else:
                mfe_label = max(0.0, float(entry - np.min(low[i + 1 : i + label_h + 1])) / atr_val)
            label = "true_break" if mfe_label >= cont_atr else "inconclusive"
    return outcomes, label, params_version


def resolve_events(
    db_path: str | None = None,
    symbol: str | None = None,
    tf: str | None = None,
    cfg: dict | None = None,
    verbose: bool = True,
) -> dict:
    """แก้ pending events ทั้งหมดใน DB (idempotent; รันซ้ำได้)."""
    cfg = cfg or load_config()
    init_ema200_lab_db(db_path)
    pending = fetch_pending_events(db_path=db_path, symbol=symbol, tf=tf)
    if not pending:
        return {"pending": 0, "resolved": 0, "insufficient": 0}
    now = datetime.now(timezone.utc).isoformat()
    resolved = 0
    insufficient = 0
    groups: dict[tuple[str, str], list[dict]] = {}
    for ev in pending:
        groups.setdefault((ev["symbol"], ev["tf"]), []).append(ev)
    for (sym, tf_label), evs in groups.items():
        m1 = load_m1_from_db(sym, db_path=db_path, exclude_forming=False)
        if m1.empty:
            insufficient += len(evs)
            continue
        bars = build_bars_from_m1(m1, tf_label)
        if bars.empty:
            insufficient += len(evs)
            continue
        prepared = prepare_context(bars, cfg)
        batch: list[tuple[int, list[dict], str, str, str]] = []
        for ev in evs:
            res = compute_outcomes(bars, ev, cfg=cfg, prepared=prepared)
            if res is None:
                insufficient += 1
                continue
            outcomes, label, pv = res
            batch.append((int(ev["id"]), outcomes, label, pv, now))
        if batch:
            resolved += save_outcomes_batch(batch, db_path=db_path)
            if verbose:
                print(
                    f"[ema200_lab] resolved {sym} {tf_label}: {len(batch)} "
                    f"(insufficient={len(evs) - len(batch)})"
                )
    if verbose:
        print(
            f"[ema200_lab] tracker done pending={len(pending)} resolved={resolved} "
            f"insufficient={insufficient}"
        )
    return {"pending": len(pending), "resolved": resolved, "insufficient": insufficient}


def update_pending_live(
    bars: pd.DataFrame,
    prepared: dict,
    symbol: str,
    tf: str,
    cfg: dict | None = None,
    db_path: str | None = None,
) -> int:
    """เรียกจาก live observer หลังมีแท่งใหม่: resolve pending ที่มีแท่งอนาคตครบ."""
    cfg = cfg or load_config()
    try:
        pending = fetch_pending_events(db_path=db_path, symbol=symbol, tf=tf)
    except Exception:
        return 0
    if not pending:
        return 0
    now = datetime.now(timezone.utc).isoformat()
    batch: list[tuple[int, list[dict], str, str, str]] = []
    for ev in pending:
        res = compute_outcomes(bars, ev, cfg=cfg, prepared=prepared)
        if res is None:
            continue
        outcomes, label, pv = res
        batch.append((int(ev["id"]), outcomes, label, pv, now))
    if batch:
        save_outcomes_batch(batch, db_path=db_path)
    return len(batch)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resolve EMA200 Lab pending events")
    parser.add_argument("--symbols", help="comma-separated symbols")
    parser.add_argument("--timeframes", help="comma-separated TFs")
    parser.add_argument("--db", help="SQLite DB path override")
    parser.add_argument("--config", help="config JSON path override")
    args = parser.parse_args(argv)
    cfg = load_config(args.config) if args.config else load_config()
    symbols = [s.strip() for s in args.symbols.split(",")] if args.symbols else [None]
    tfs = [s.strip().upper() for s in args.timeframes.split(",")] if args.timeframes else [None]
    total = 0
    for sym in symbols:
        for tf in tfs:
            res = resolve_events(db_path=args.db, symbol=sym, tf=tf, cfg=cfg, verbose=True)
            total += res["resolved"]
    print(f"[ema200_lab] tracker total resolved={total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
