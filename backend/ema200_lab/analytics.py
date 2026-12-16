"""ema200_lab.analytics — Phase 2/3 analytics, event queries, status, CSV export.

All reports separate success vs non-success, flag n < min_group_n as ข้อมูลน้อย,
and split by time (first 70% train-gauge / last 30% test) — never tune on all data.
"""

from __future__ import annotations

import csv
import io
import math
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from backend import setup_scorer as _sc
from backend.db import connection as _conn
from backend.db.stats import wilson_ci
from backend.ema200_lab.backfill import build_bars_from_m1, load_m1_from_db
from backend.ema200_lab.config import (
    horizons_for_tf,
    load_config,
    primary_horizon_for_tf,
)
from backend.ema200_lab.db import connect, init_ema200_lab_db
from backend.ema200_lab.detector import prepare_context, tf_minutes
from backend.market_hours import get_session

_BASELINE_CACHE: dict[tuple, tuple[float, dict]] = {}
_BASELINE_GROUP_CACHE: dict[tuple, tuple[float, tuple]] = {}
_BARS_CACHE: dict[tuple, tuple[float, dict]] = {}
_FIT_CACHE: dict[tuple, tuple[float, dict]] = {}
_RESP_CACHE: dict[tuple, tuple[float, object]] = {}
_RESP_TTL = 25.0
_BASELINE_TTL = 300.0
_BARS_TTL = 300.0
_FIT_TTL = 300.0


def _resolve_db_path(db_path: str | None = None) -> str:
    if db_path is not None:
        return str(db_path)
    return str(_conn.DB_PATH)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _utc_bound(value: str | None, end: bool = False) -> str | None:
    if not value:
        return None
    raw = str(value).strip()
    ts = pd.Timestamp(raw)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    if end and len(raw) <= 10:
        ts = ts + pd.Timedelta(days=1)
    return ts.isoformat()


def _parse_iso_ts(value: str) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    return ts


def _session_of(bar_time_utc: str) -> str:
    dt = datetime.fromisoformat(bar_time_utc.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return get_session(dt.astimezone(timezone.utc))


def _is_success(event_type: str, label: str | None) -> bool | None:
    if label is None:
        return None
    if event_type.startswith("retest_hold"):
        return label == "success"
    if event_type.startswith("break_"):
        return label == "true_break"
    return None


def _num_or_none(v):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except Exception:
        return None


def _pct(values, q: float):
    vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    if not vals:
        return None
    return round(float(np.percentile(vals, q)), 4)


def _stats_dict(values) -> dict:
    vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    if not vals:
        return {
            "n": 0,
            "min": None,
            "p10": None,
            "p25": None,
            "median": None,
            "mean": None,
            "p75": None,
            "p90": None,
        }
    arr = np.array(vals, dtype=float)
    return {
        "n": int(len(arr)),
        "min": round(float(np.min(arr)), 4),
        "p10": round(float(np.percentile(arr, 10)), 4),
        "p25": round(float(np.percentile(arr, 25)), 4),
        "median": round(float(np.median(arr)), 4),
        "mean": round(float(np.mean(arr)), 4),
        "p75": round(float(np.percentile(arr, 75)), 4),
        "p90": round(float(np.percentile(arr, 90)), 4),
    }


def _build_event_query(
    tf: str | None = None,
    event_type: str | None = None,
    symbol: str | None = None,
    start: str | None = None,
    end: str | None = None,
    status: str | None = None,
    include_duplicates: bool = False,
) -> tuple[str, list]:
    clauses = []
    params: list = []
    if tf and str(tf).upper() != "ALL":
        clauses.append("e.tf = ?")
        params.append(str(tf).upper())
    if event_type and str(event_type).lower() != "all":
        clauses.append("e.event_type = ?")
        params.append(str(event_type))
    if symbol and str(symbol).lower() != "all":
        clauses.append("e.symbol = ?")
        params.append(str(symbol))
    st = _utc_bound(start)
    en = _utc_bound(end, end=True)
    if st:
        clauses.append("e.bar_time_utc >= ?")
        params.append(st)
    if en:
        clauses.append("e.bar_time_utc < ?")
        params.append(en)
    if status:
        clauses.append("e.status = ?")
        params.append(status)
    if not include_duplicates:
        clauses.append("COALESCE(e.duplicate_flag, 0) = 0")
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


def _query_events(
    db_path: str | None = None,
    with_outcome_horizon: int | None = None,
    **filters,
) -> list[dict]:
    init_ema200_lab_db(db_path)
    session = filters.pop("session", None)
    conn = connect(db_path)
    try:
        where, params = _build_event_query(**filters)
        if with_outcome_horizon is not None:
            sql = (
                "SELECT e.*, o.mfe_atr, o.mae_atr, o.close_ret_atr, o.reclaimed, "
                "o.bars_to_reclaim, o.first_touch FROM ema200_events e "
                "LEFT JOIN ema200_event_outcomes o ON o.event_id = e.id AND o.horizon = ?" + where
            )
            full_params = [int(with_outcome_horizon)] + params
            rows = conn.execute(sql, full_params).fetchall()
        else:
            rows = conn.execute("SELECT e.* FROM ema200_events e" + where, params).fetchall()
        out = [dict(r) for r in rows]
    finally:
        conn.close()
    if session:
        out = _attach_session_and_filter(out, session)
    return out


def _attach_session_and_filter(rows: list[dict], session: str | None) -> list[dict]:
    out = []
    for r in rows:
        r["session"] = _session_of(r["bar_time_utc"])
        if session and str(session).lower() != "all" and r["session"] != session:
            continue
        out.append(r)
    return out


def _split_info(times: list[pd.Timestamp], ratio: float) -> tuple[pd.Timestamp | None, int]:
    if not times:
        return None, 0
    sorted_times = sorted(times)
    idx = int(len(sorted_times) * float(ratio))
    if idx <= 0:
        idx = 1
    if idx >= len(sorted_times):
        idx = len(sorted_times) - 1
    if len(sorted_times) == 1:
        return None, 0
    return sorted_times[idx], idx


# ── baseline: random/general-bar entry in same direction + period/session ────
# แคช OHLC/ATR ต่อ (DB, TF) เพื่อให้เรียกหลาย horizon (1..40) ต่อครั้งได้เร็ว
def _baseline_bars(path: str, tf: str, cfg: dict) -> dict:
    key = (path, tf, cfg.get("version"))
    now = time.monotonic()
    cached = _BARS_CACHE.get(key)
    if cached and now - cached[0] < _BARS_TTL:
        return cached[1]
    out: dict = {}
    for sym in list(cfg.get("symbols") or []):
        m1 = load_m1_from_db(sym, db_path=path, exclude_forming=True)
        if m1.empty:
            continue
        bars = build_bars_from_m1(m1, tf)
        if len(bars) <= 30:
            continue
        atr_series = _sc._calc_atr(
            bars["high"], bars["low"], bars["close"], int(cfg.get("atr_period", 14))
        )
        out[sym] = (
            bars["high"].to_numpy(dtype=float),
            bars["low"].to_numpy(dtype=float),
            bars["close"].to_numpy(dtype=float),
            atr_series.to_numpy(dtype=float),
            bars.index,
        )
    _BARS_CACHE[key] = (now, out)
    return out


# คืนทั้ง 2 มุมมองต่อแท่งสุ่ม: forex (+1R ก่อน -1R ใน h แท่ง) และ option (ราคาปิด h ถูกทิศ)
def _baseline_samples(tf: str, horizon: int, cfg: dict, db_path: str | None = None) -> dict:
    path = _resolve_db_path(db_path)
    h = max(1, int(horizon))
    key = (path, tf, h, cfg.get("version"))
    now = time.monotonic()
    cached = _BASELINE_CACHE.get(key)
    if cached and now - cached[0] < _BASELINE_TTL:
        return cached[1]
    r_atr = float(cfg.get("r_atr", 1.0))
    stride = max(1, int(cfg.get("baseline_stride_bars", 30)))
    tf_min = tf_minutes(tf)
    out: dict = {}
    for sym, (high, low, close, atr, idx_ts) in _baseline_bars(path, tf, cfg).items():
        if len(close) <= h + 30:
            continue
        rows = []
        for i in range(20, len(close) - h, stride):
            a = float(atr[i])
            c = float(close[i])
            if not np.isfinite(a) or a <= 0 or not np.isfinite(c):
                continue
            up_lvl = c + r_atr * a
            dn_lvl = c - r_atr * a
            up_step = None
            dn_step = None
            for step in range(1, h + 1):
                j = i + step
                if up_step is None and high[j] >= up_lvl:
                    up_step = step
                if dn_step is None and low[j] <= dn_lvl:
                    dn_step = step
                if up_step is not None and dn_step is not None:
                    break
            if up_step is None and dn_step is None:
                call_ok = False
                put_ok = False
            elif up_step is not None and dn_step is not None and up_step == dn_step:
                call_ok = False
                put_ok = False
            elif dn_step is None or (up_step is not None and up_step < dn_step):
                call_ok = True
                put_ok = False
            else:
                call_ok = False
                put_ok = True
            c_h = float(close[i + h])
            call_dir = c_h > c
            put_dir = c_h < c
            close_t = idx_ts[i] + pd.Timedelta(minutes=tf_min)
            rows.append(
                (
                    float(close_t.timestamp()),
                    _session_of(close_t.isoformat()),
                    call_ok,
                    put_ok,
                    call_dir,
                    put_dir,
                )
            )
        out[sym] = rows
    _BASELINE_CACHE[key] = (now, out)
    return out


def _baseline_for_group(
    samples: dict,
    symbols: list[str],
    tf: str,
    direction: str,
    session: str | None,
    split_ts: pd.Timestamp | None,
    period: str,
    start: str | None,
    end: str | None,
    mode: str = "forex",
    cfg: dict | None = None,
    db_path: str | None = None,
    horizon: int | None = None,
) -> tuple[float | None, int]:
    gkey = None
    if cfg is not None and horizon is not None:
        gkey = (
            _resolve_db_path(db_path),
            tf,
            horizon,
            direction,
            session,
            split_ts.isoformat() if split_ts is not None else None,
            period,
            start,
            end,
            mode,
            tuple(sorted(symbols)),
            cfg.get("version"),
        )
        cached = _BASELINE_GROUP_CACHE.get(gkey)
        now = time.monotonic()
        if cached and now - cached[0] < _BASELINE_TTL:
            return cached[1]
    start_ts = _parse_iso_ts(_utc_bound(start)).timestamp() if start else None
    end_bound = _utc_bound(end, end=True)
    end_ts = _parse_iso_ts(end_bound).timestamp() if end_bound else None
    split_epoch = split_ts.timestamp() if split_ts is not None else None
    use_call = direction == "CALL"
    n = 0
    wins = 0
    for sym in symbols:
        for t_epoch, sess, call_ok, put_ok, call_dir, put_dir in samples.get(sym, []):
            if session and str(session).lower() != "all" and sess != session:
                continue
            if start_ts is not None and t_epoch < start_ts:
                continue
            if end_ts is not None and t_epoch >= end_ts:
                continue
            if period == "train" and split_epoch is not None and t_epoch >= split_epoch:
                continue
            if period == "test" and split_epoch is not None and t_epoch < split_epoch:
                continue
            n += 1
            if mode == "option":
                ok = call_dir if use_call else put_dir
            else:
                ok = call_ok if use_call else put_ok
            if ok:
                wins += 1
    if n == 0:
        out = (None, 0)
    else:
        out = (round(wins / n * 100, 2), n)
    if gkey is not None:
        _BASELINE_GROUP_CACHE[gkey] = (now, out)
    return out


def _baseline_weighted(
    samples: dict,
    symbols: list[str],
    tf: str,
    direction: str,
    sessions: list[str],
    split_ts: pd.Timestamp | None,
    period: str,
    start: str | None,
    end: str | None,
    mode: str,
    cfg: dict | None = None,
    db_path: str | None = None,
    horizon: int | None = None,
) -> tuple[float | None, int]:
    total_n = 0
    weighted = 0.0
    for sess in sessions or [None]:
        rate, n = _baseline_for_group(
            samples,
            symbols,
            tf,
            direction,
            sess,
            split_ts,
            period,
            start,
            end,
            mode=mode,
            cfg=cfg,
            db_path=db_path,
            horizon=horizon,
        )
        if rate is not None and n:
            weighted += rate * n
            total_n += n
    if total_n == 0:
        return None, 0
    return round(weighted / total_n, 2), total_n


def _outcomes_for_events(
    path: str,
    rows: list[dict],
    horizons: list[int],
    primary_only_cfg: dict | None = None,
) -> dict[int, dict[int, dict]]:
    """โหลด outcomes ของ event ids ที่ระบุ (chunked เลี่ยง SQLite variable limit)."""
    if not rows or not horizons:
        return {}
    init_ema200_lab_db(path)
    conn = connect(path)
    out: dict[int, dict[int, dict]] = {}
    try:
        ids = [int(r["id"]) for r in rows]
        hz = sorted({int(h) for h in horizons})
        hph = ",".join(["?"] * len(hz))
        for i in range(0, len(ids), 350):
            chunk = ids[i : i + 350]
            ph = ",".join(["?"] * len(chunk))
            res = conn.execute(
                "SELECT event_id, horizon, horizon_min, close_price, direction_win, "
                "mfe_atr, mae_atr, close_ret_atr, reclaimed, bars_to_reclaim, first_touch "
                f"FROM ema200_event_outcomes WHERE event_id IN ({ph}) AND horizon IN ({hph})",
                chunk + hz,
            ).fetchall()
            for rr in res:
                eid = int(rr["event_id"])
                out.setdefault(eid, {})[int(rr["horizon"])] = dict(rr)
    finally:
        conn.close()
    return out


# ── profile fit (train 70% success group only, n_success >= min_group_n) ─────
def _fit_model_for_group(
    group_key: tuple[str, str, str], cfg: dict, db_path: str | None = None
) -> dict:
    path = _resolve_db_path(db_path)
    key = (path, group_key, cfg.get("version"))
    now = time.monotonic()
    cached = _FIT_CACHE.get(key)
    if cached and now - cached[0] < _FIT_TTL:
        return cached[1]
    event_type, tf, session = group_key
    rows = _query_events(
        db_path=path,
        tf=tf,
        event_type=event_type,
        session=None,
        status="resolved",
        include_duplicates=False,
    )
    # _query_events ignores session filter; apply session ourselves
    rows = [r for r in rows if _session_of(r["bar_time_utc"]) == session]
    rows.sort(key=lambda r: r["bar_time_utc"])
    ratio = float(cfg.get("train_ratio", 0.7))
    min_n = int(cfg.get("min_group_n", 30))
    split_ts, cut_idx = _split_info([_parse_iso_ts(r["bar_time_utc"]) for r in rows], ratio)
    train_rows = rows[:cut_idx] if split_ts is not None else rows
    success_ids = [
        int(r["id"]) for r in train_rows if _is_success(event_type, r.get("label")) is True
    ]
    result = {
        "sufficient": len(success_ids) >= min_n,
        "success_n": len(success_ids),
        "min_group_n": min_n,
        "split_time_utc": split_ts.isoformat() if split_ts is not None else None,
        "intervals": {},
        "n_keys": 0,
    }
    if result["sufficient"]:
        conn = connect(path)
        feat_rows = []
        try:
            for i in range(0, len(success_ids), 500):
                chunk = success_ids[i : i + 500]
                placeholders = ",".join(["?"] * len(chunk))
                feat_rows.extend(
                    conn.execute(
                        f"SELECT key, value FROM ema200_event_features "
                        f"WHERE event_id IN ({placeholders}) "
                        f"AND kind IN ('indicator','checklist') AND value IS NOT NULL",
                        chunk,
                    ).fetchall()
                )
        finally:
            conn.close()
        by_key: dict[str, list[float]] = {}
        for fr in feat_rows:
            by_key.setdefault(fr["key"], []).append(float(fr["value"]))
        intervals = {}
        for k, vals in by_key.items():
            if len(vals) < max(5, min_n // 2):
                continue
            arr = np.array(vals, dtype=float)
            intervals[k] = [
                round(float(np.percentile(arr, 10)), 6),
                round(float(np.percentile(arr, 90)), 6),
            ]
        result["intervals"] = intervals
        result["n_keys"] = len(intervals)
    _FIT_CACHE[key] = (now, result)
    return result


def profile_fit_for_event(event: dict, cfg: dict, db_path: str | None = None) -> dict:
    event_type = event.get("event_type") or ""
    tf = event.get("tf") or ""
    session = _session_of(event.get("bar_time_utc") or "")
    model = _fit_model_for_group((event_type, tf, session), cfg, db_path=db_path)
    if not model.get("sufficient") or not model.get("n_keys"):
        return {
            "sufficient": False,
            "count": None,
            "total": None,
            "label": "ข้อมูลน้อย (<30)",
            "split_time_utc": model.get("split_time_utc"),
        }
    path = _resolve_db_path(db_path)
    conn = connect(path)
    try:
        rows = conn.execute(
            "SELECT key, value FROM ema200_event_features WHERE event_id = ? AND value IS NOT NULL",
            (int(event["id"]),),
        ).fetchall()
    finally:
        conn.close()
    vals = {r["key"]: float(r["value"]) for r in rows if r["key"] in model["intervals"]}
    total = int(model["n_keys"])
    inside = 0
    for k, (lo, hi) in model["intervals"].items():
        v = vals.get(k)
        if v is not None and lo - 1e-9 <= v <= hi + 1e-9:
            inside += 1
    return {
        "sufficient": True,
        "count": inside,
        "total": total,
        "label": f"{inside}/{total} อยู่ในช่วงปกติของเหตุการณ์ที่สำเร็จ",
        "split_time_utc": model.get("split_time_utc"),
    }


# ── summary ────────────────────────────────────────────────────────────────
def get_summary(
    tf: str | None = None,
    session: str | None = None,
    symbol: str | None = None,
    start: str | None = None,
    end: str | None = None,
    include_duplicates: bool = False,
    cfg: dict | None = None,
    db_path: str | None = None,
) -> dict:
    cfg = cfg or load_config()
    path = _resolve_db_path(db_path)
    cache_key = (
        "summary",
        path,
        tf,
        session,
        symbol,
        start,
        end,
        include_duplicates,
        cfg.get("version"),
    )
    now = time.monotonic()
    cached = _RESP_CACHE.get(cache_key)
    if cached and now - cached[0] < _RESP_TTL:
        return cached[1]  # type: ignore[return-value]

    legacy_label_h = int(cfg.get("label_horizon_bars", 20))
    ratio = float(cfg.get("train_ratio", 0.7))
    min_n = int(cfg.get("min_group_n", 30))
    base_result = {
        "generated_at": _now_iso(),
        "params_version": cfg.get("version"),
        "label_horizon_bars": legacy_label_h,
        "horizons_by_tf": cfg.get("horizons_by_tf") or {},
        "primary_horizon_by_tf": cfg.get("primary_horizon_by_tf") or {},
    }
    rows = _query_events(
        db_path=path,
        tf=tf,
        event_type=None,
        symbol=symbol,
        start=start,
        end=end,
        status="resolved",
        include_duplicates=include_duplicates,
    )
    rows = _attach_session_and_filter(rows, session)
    if not rows:
        result = dict(
            base_result,
            split_time_utc=None,
            rows=[],
        )
        _RESP_CACHE[cache_key] = (now, result)
        return result

    # attach outcome at each row's primary horizon (M1=15 แท่ง/นาที, M5=6 แท่ง=30 นาที)
    tfs_present = sorted({str(r.get("tf") or "M5").upper() for r in rows})
    hz_union = sorted({h for t in tfs_present for h in horizons_for_tf(cfg, t)})
    outcomes = _outcomes_for_events(path, rows, hz_union)
    for r in rows:
        ph = primary_horizon_for_tf(cfg, str(r.get("tf") or "M5").upper())
        r["_primary_h"] = ph
        o = outcomes.get(int(r["id"]), {}).get(ph, {})
        r["mfe_atr"] = o.get("mfe_atr")
        r["mae_atr"] = o.get("mae_atr")
        r["close_ret_atr"] = o.get("close_ret_atr")
        r["direction_win"] = o.get("direction_win")

    times = [_parse_iso_ts(r["bar_time_utc"]) for r in rows]
    split_ts, cut_idx = _split_info(times, ratio)
    for r, t in zip(rows, times, strict=True):
        r["_period"] = (
            "train"
            if split_ts is not None and t < split_ts
            else "test"
            if split_ts is not None
            else "all"
        )
        r["_success"] = _is_success(r["event_type"], r.get("label"))

    periods = ["all"] + (["train", "test"] if split_ts is not None else [])
    groups: dict[tuple[str, str, str, str], list[dict]] = {}
    for period in periods:
        for r in rows:
            if period != "all" and r["_period"] != period:
                continue
            gk = (r["event_type"], r["tf"], r["session"], period)
            groups.setdefault(gk, []).append(r)

    samples_by_key: dict[tuple[str, int], dict] = {}
    out_rows = []
    for (etype, group_tf, sess, period), grp in sorted(groups.items()):
        primary_h = primary_horizon_for_tf(cfg, group_tf)
        tf_min = tf_minutes(group_tf)
        n = len(grp)
        n_success = sum(1 for r in grp if r["_success"] is True)
        rate = round(n_success / n * 100, 2) if n else 0.0
        ci_low, ci_high = wilson_ci(n_success, n)
        labels: dict[str, int] = {}
        mfes, maes = [], []
        dir_vals = []
        for r in grp:
            lab = r.get("label") or "pending"
            labels[lab] = labels.get(lab, 0) + 1
            mfes.append(r.get("mfe_atr"))
            maes.append(r.get("mae_atr"))
            if r.get("direction_win") is not None:
                dir_vals.append(int(r.get("direction_win")))
        mfe_s = _stats_dict(mfes)
        mae_s = _stats_dict(maes)
        opt_n = len(dir_vals)
        opt_wins = sum(1 for v in dir_vals if v == 1)
        opt_rate = round(opt_wins / opt_n * 100, 2) if opt_n else None
        # baseline samples for (tf, primary horizon)
        if (group_tf, primary_h) not in samples_by_key:
            try:
                samples_by_key[(group_tf, primary_h)] = _baseline_samples(
                    group_tf, primary_h, cfg, db_path=path
                )
            except Exception:
                samples_by_key[(group_tf, primary_h)] = {}
        samples = samples_by_key[(group_tf, primary_h)]
        syms = sorted({r["symbol"] for r in grp})
        direction = grp[0].get("direction") or "CALL"
        base_rate, base_n = _baseline_for_group(
            samples, syms, group_tf, direction, sess, split_ts, period, start, end, mode="forex"
        )
        base_opt_rate, base_opt_n = _baseline_for_group(
            samples, syms, group_tf, direction, sess, split_ts, period, start, end, mode="option"
        )
        out_rows.append(
            {
                "event_type": etype,
                "tf": group_tf,
                "session": sess,
                "period": period,
                "n": n,
                "n_success": n_success,
                "success_rate": rate,
                "ci_low": ci_low,
                "ci_high": ci_high,
                "little_data": n < min_n,
                "labels": labels,
                "horizon": primary_h,
                "horizon_min": primary_h * tf_min,
                "mean_mfe_atr": mfe_s["mean"],
                "median_mfe_atr": mfe_s["median"],
                "mean_mae_atr": mae_s["mean"],
                "median_mae_atr": mae_s["median"],
                "baseline_rate": base_rate,
                "baseline_n": base_n,
                "edge_vs_baseline": (round(rate - base_rate, 2) if base_rate is not None else None),
                "option_win_rate": opt_rate,
                "option_n": opt_n,
                "option_baseline_rate": base_opt_rate,
                "option_baseline_n": base_opt_n,
                "option_edge_vs_baseline": (
                    round(opt_rate - base_opt_rate, 2)
                    if opt_rate is not None and base_opt_rate is not None
                    else None
                ),
                "split_time_utc": split_ts.isoformat() if split_ts is not None else None,
            }
        )

    result = dict(
        base_result,
        split_time_utc=split_ts.isoformat() if split_ts is not None else None,
        periods=periods,
        baseline_kind="random_entry_+1R_before_-1R",
        rows=out_rows,
    )
    _RESP_CACHE[cache_key] = (now, result)
    return result


# ── profiles ────────────────────────────────────────────────────────────────
def get_profiles(
    tf: str | None = "M5",
    event_type: str | None = "retest_hold_long",
    session: str | None = None,
    symbol: str | None = None,
    start: str | None = None,
    end: str | None = None,
    period: str = "all",
    include_duplicates: bool = False,
    cfg: dict | None = None,
    db_path: str | None = None,
) -> dict:
    cfg = cfg or load_config()
    path = _resolve_db_path(db_path)
    period = (period or "all").lower()
    cache_key = (
        "profiles",
        path,
        tf,
        event_type,
        session,
        symbol,
        start,
        end,
        period,
        include_duplicates,
        cfg.get("version"),
    )
    now = time.monotonic()
    cached = _RESP_CACHE.get(cache_key)
    if cached and now - cached[0] < _RESP_TTL:
        return cached[1]  # type: ignore[return-value]

    ratio = float(cfg.get("train_ratio", 0.7))
    min_n = int(cfg.get("min_group_n", 30))
    rows = _query_events(
        db_path=path,
        tf=tf,
        event_type=event_type,
        symbol=symbol,
        start=start,
        end=end,
        status="resolved",
        include_duplicates=include_duplicates,
    )
    rows = _attach_session_and_filter(rows, session)
    rows.sort(key=lambda r: r["bar_time_utc"])
    times = [_parse_iso_ts(r["bar_time_utc"]) for r in rows]
    split_ts, cut_idx = _split_info(times, ratio)
    if split_ts is not None:
        for r, t in zip(rows, times, strict=True):
            r["_period"] = "train" if t < split_ts else "test"
            r["_success"] = _is_success(r["event_type"], r.get("label"))
        if period in ("train", "test"):
            rows = [r for r in rows if r["_period"] == period]
    if not rows:
        result = {
            "generated_at": _now_iso(),
            "params_version": cfg.get("version"),
            "period": period,
            "split_time_utc": split_ts.isoformat() if split_ts is not None else None,
            "rows": [],
        }
        _RESP_CACHE[cache_key] = (now, result)
        return result

    success_ids = [
        int(r["id"]) for r in rows if _is_success(r["event_type"], r.get("label")) is True
    ]
    non_ids = [int(r["id"]) for r in rows if _is_success(r["event_type"], r.get("label")) is False]
    event_ids = success_ids + non_ids
    # map event_id -> success flag
    succ_set = set(success_ids)
    conn = connect(path)
    try:
        feat_rows = []
        # chunk to stay under SQLite variable limit
        for i in range(0, len(event_ids), 500):
            chunk = event_ids[i : i + 500]
            ph = ",".join(["?"] * len(chunk))
            feat_rows.extend(
                conn.execute(
                    f"SELECT event_id, key, value, passed, kind FROM ema200_event_features "
                    f"WHERE event_id IN ({ph}) AND kind IN ('indicator','checklist')",
                    chunk,
                ).fetchall()
            )
    finally:
        conn.close()

    by_key: dict[str, dict[str, dict]] = {}
    # key -> {'success': {'values': [...], 'passed': [...], 'kind':...}, 'non_success': ...}
    for fr in feat_rows:
        group = "success" if int(fr["event_id"]) in succ_set else "non_success"
        key = fr["key"]
        entry = by_key.setdefault(
            key,
            {
                "kind": fr["kind"],
                "success": {"values": [], "passed": []},
                "non_success": {"values": [], "passed": []},
            },
        )
        if fr["value"] is not None:
            entry[group]["values"].append(fr["value"])
        if fr["passed"] is not None:
            entry[group]["passed"].append(int(fr["passed"]))

    profile_rows = []
    for key, entry in sorted(by_key.items()):
        s_vals = entry["success"]["values"]
        n_vals = entry["non_success"]["values"]
        s_stats = _stats_dict(s_vals)
        n_stats = _stats_dict(n_vals)
        s_passed = entry["success"]["passed"]
        n_passed = entry["non_success"]["passed"]
        s_pass = round(sum(s_passed) / len(s_passed) * 100, 2) if s_passed else None
        n_pass = round(sum(n_passed) / len(n_passed) * 100, 2) if n_passed else None
        # n in stats = non-null values; use event counts for little data? use group n events
        s_stats["pass_rate"] = s_pass
        n_stats["pass_rate"] = n_pass
        little = len(success_ids) < min_n or len(non_ids) < min_n
        profile_rows.append(
            {
                "key": key,
                "kind": entry["kind"],
                "success": s_stats,
                "non_success": n_stats,
                "deltas": {
                    "median": (
                        round(s_stats["median"] - n_stats["median"], 4)
                        if s_stats["median"] is not None and n_stats["median"] is not None
                        else None
                    ),
                    "mean": (
                        round(s_stats["mean"] - n_stats["mean"], 4)
                        if s_stats["mean"] is not None and n_stats["mean"] is not None
                        else None
                    ),
                    "pass_rate": (
                        round(s_pass - n_pass, 2)
                        if s_pass is not None and n_pass is not None
                        else None
                    ),
                },
                "little_data": little,
            }
        )

    result = {
        "generated_at": _now_iso(),
        "params_version": cfg.get("version"),
        "period": period,
        "split_time_utc": split_ts.isoformat() if split_ts is not None else None,
        "success_n": len(success_ids),
        "non_success_n": len(non_ids),
        "min_group_n": min_n,
        "little_data": len(success_ids) < min_n or len(non_ids) < min_n,
        "rows": profile_rows,
    }
    _RESP_CACHE[cache_key] = (now, result)
    return result


# ── events list/detail + status ─────────────────────────────────────────────
def list_events(
    tf: str | None = None,
    event_type: str | None = None,
    session: str | None = None,
    symbol: str | None = None,
    start: str | None = None,
    end: str | None = None,
    status: str | None = None,
    include_duplicates: bool = False,
    limit: int = 20,
    offset: int = 0,
    cfg: dict | None = None,
    db_path: str | None = None,
) -> dict:
    cfg = cfg or load_config()
    rows = _query_events(
        db_path=db_path,
        tf=tf,
        event_type=event_type,
        symbol=symbol,
        start=start,
        end=end,
        status=status,
        include_duplicates=include_duplicates,
    )
    rows = _attach_session_and_filter(rows, session)
    rows.sort(key=lambda r: r["bar_time_utc"], reverse=True)
    total = len(rows)
    page = rows[offset : offset + limit]
    items = []
    for r in page:
        fit = profile_fit_for_event(r, cfg, db_path=db_path)
        items.append(
            {
                "id": r["id"],
                "symbol": r["symbol"],
                "tf": r["tf"],
                "event_type": r["event_type"],
                "direction": r["direction"],
                "bar_time_utc": r["bar_time_utc"],
                "session": r["session"],
                "reference_price": r["reference_price"],
                "ema200": r["ema200"],
                "atr": r["atr"],
                "touch_depth_atr": r["touch_depth_atr"],
                "decisive": r["decisive"],
                "duplicate_flag": r["duplicate_flag"],
                "status": r["status"],
                "label": r["label"],
                "params_version": r["params_version"],
                "profile_fit": fit,
            }
        )
    return {
        "generated_at": _now_iso(),
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": items,
    }


def get_event_detail(
    event_id: int,
    cfg: dict | None = None,
    db_path: str | None = None,
) -> dict | None:
    cfg = cfg or load_config()
    init_ema200_lab_db(db_path)
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT * FROM ema200_events WHERE id = ?", (int(event_id),)).fetchone()
        if not row:
            return None
        event = dict(row)
        features = [
            dict(r)
            for r in conn.execute(
                "SELECT key, value, threshold, passed, kind, note FROM ema200_event_features "
                "WHERE event_id = ? ORDER BY kind, key",
                (int(event_id),),
            ).fetchall()
        ]
        outcomes = [
            dict(r)
            for r in conn.execute(
                "SELECT horizon, horizon_min, close_price, direction_win, mfe_atr, mae_atr, "
                "close_ret_atr, reclaimed, bars_to_reclaim, first_touch "
                "FROM ema200_event_outcomes WHERE event_id = ? ORDER BY horizon",
                (int(event_id),),
            ).fetchall()
        ]
    finally:
        conn.close()
    event["session"] = _session_of(event["bar_time_utc"])
    ph = primary_horizon_for_tf(cfg, str(event.get("tf") or "M5").upper())
    event["primary_horizon"] = ph
    event["primary_horizon_min"] = ph * tf_minutes(str(event.get("tf") or "M5").upper())
    fit = profile_fit_for_event(event, cfg, db_path=db_path)
    return {
        "event": event,
        "features": features,
        "outcomes": outcomes,
        "profile_fit": fit,
    }


def get_status(
    symbol: str = "frxXAUUSD",
    tf: str = "M5",
    cfg: dict | None = None,
    db_path: str | None = None,
) -> dict:
    cfg = cfg or load_config()
    tf = str(tf).upper()
    path = _resolve_db_path(db_path)
    cache_key = ("status", path, symbol, tf)
    now = time.monotonic()
    cached = _RESP_CACHE.get(cache_key)
    if cached and now - cached[0] < 10.0:
        return cached[1]  # type: ignore[return-value]
    primary_h = primary_horizon_for_tf(cfg, tf)
    result = {
        "generated_at": _now_iso(),
        "symbol": symbol,
        "tf": tf,
        "primary_horizon": primary_h,
        "primary_horizon_min": primary_h * tf_minutes(tf),
        "above_ema200": None,
        "price": None,
        "ema200": None,
        "distance_atr": None,
        "pending_events": 0,
        "latest_pending": None,
    }
    try:
        if not Path(path).exists():
            return result
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
        try:
            rows = conn.execute(
                "SELECT ts, open, high, low, close FROM prices WHERE symbol = ? "
                "ORDER BY ts DESC LIMIT 5000",
                (symbol,),
            ).fetchall()
        finally:
            conn.close()
        if rows:
            df = pd.DataFrame(rows[::-1], columns=["ts", "open", "high", "low", "close"])
            df["ts"] = pd.to_datetime(df["ts"], utc=True)
            df = df.set_index("ts").astype(float)
            df["volume"] = 0.0
            bars = build_bars_from_m1(df, tf)
            if len(bars) >= 30:
                ctx = prepare_context(bars, cfg)
                price = float(ctx["bars"]["close"].iloc[-1])
                ema = float(ctx["ema200"].iloc[-1]) if not pd.isna(ctx["ema200"].iloc[-1]) else None
                atr = float(ctx["atr"].iloc[-1]) if not pd.isna(ctx["atr"].iloc[-1]) else None
                result["price"] = round(price, 6)
                result["ema200"] = round(ema, 6) if ema is not None else None
                if ema is not None and atr and atr > 0:
                    result["above_ema200"] = bool(price > ema)
                    result["distance_atr"] = round((price - ema) / atr, 4)
    except Exception:
        pass
    # pending tracking (read-only; tables created by backfill/tracker/live)
    try:
        conn = sqlite3.connect(path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            pending_rows = conn.execute(
                "SELECT id, event_type, direction, bar_time_utc FROM ema200_events "
                "WHERE symbol = ? AND tf = ? AND status = 'pending' "
                "ORDER BY bar_time_utc DESC LIMIT 20",
                (symbol, tf),
            ).fetchall()
        finally:
            conn.close()
        result["pending_events"] = len(pending_rows)
        if pending_rows:
            r = pending_rows[0]
            needed = max(int(h) for h in horizons_for_tf(cfg, tf))
            tf_min = tf_minutes(tf)
            event_close = _parse_iso_ts(r["bar_time_utc"])
            elapsed_bars = int(
                max(0.0, (pd.Timestamp.now(tz="UTC") - event_close).total_seconds())
                // (tf_min * 60)
            )
            result["latest_pending"] = {
                "id": r["id"],
                "event_type": r["event_type"],
                "direction": r["direction"],
                "bar_time_utc": r["bar_time_utc"],
                "remaining_bars": max(0, needed - elapsed_bars),
                "needed_bars": needed,
            }
    except Exception:
        pass
    _RESP_CACHE[cache_key] = (now, result)
    return result


_OUT_FIELDS = (
    "horizon_min",
    "close_price",
    "direction_win",
    "mfe_atr",
    "mae_atr",
    "close_ret_atr",
    "reclaimed",
    "bars_to_reclaim",
    "first_touch",
)


def get_horizons(
    tf: str | None = None,
    event_type: str | None = None,
    session: str | None = None,
    symbol: str | None = None,
    start: str | None = None,
    end: str | None = None,
    period: str = "all",
    include_duplicates: bool = False,
    cfg: dict | None = None,
    db_path: str | None = None,
) -> dict:
    """วิเคราะห์เวลาถือ: ต่อ event type x TF x horizon (แท่ง/นาที) ทั้งโหมด Option และ Forex.

    Option = direction_win (ราคาปิด h ถูกทิศ) / Forex = first_touch +1R_first ก่อน -1R_first.
    rescue = ถ้าถือครบ primary horizon แล้วแพ้ แต่ถือสั้นกว่า (1/2/3/5/10...) กลับชนะกี่ครั้ง.
    """
    cfg = cfg or load_config()
    path = _resolve_db_path(db_path)
    period = (period or "all").lower()
    cache_key = (
        "horizons",
        path,
        tf,
        event_type,
        session,
        symbol,
        start,
        end,
        period,
        include_duplicates,
        cfg.get("version"),
    )
    now = time.monotonic()
    cached = _RESP_CACHE.get(cache_key)
    if cached and now - cached[0] < _RESP_TTL:
        return cached[1]  # type: ignore[return-value]
    ratio = float(cfg.get("train_ratio", 0.7))
    min_n = int(cfg.get("min_group_n", 30))
    rows = _query_events(
        db_path=path,
        tf=tf,
        event_type=event_type,
        symbol=symbol,
        start=start,
        end=end,
        status="resolved",
        include_duplicates=include_duplicates,
    )
    rows = _attach_session_and_filter(rows, session)
    rows.sort(key=lambda r: r["bar_time_utc"])
    times = [_parse_iso_ts(r["bar_time_utc"]) for r in rows]
    split_ts, cut_idx = _split_info(times, ratio)
    for i, r in enumerate(rows):
        if split_ts is not None:
            r["_period"] = "train" if times[i] < split_ts else "test"
        else:
            r["_period"] = "all"
    periods = ["all"] + (["train", "test"] if split_ts is not None else [])

    tfs_present = sorted({str(r.get("tf") or "M5").upper() for r in rows})
    all_h = sorted({h for t in tfs_present for h in horizons_for_tf(cfg, t)})
    outcomes = _outcomes_for_events(path, rows, all_h)

    grouped: dict[tuple[str, str, str], list[dict]] = {}
    for per in periods:
        for r in rows:
            if per != "all" and r["_period"] != per:
                continue
            key = (str(r.get("tf") or "M5").upper(), r["event_type"], per)
            grouped.setdefault(key, []).append(r)

    out_rows: list[dict] = []
    rescue: list[dict] = []
    samples_cache: dict[tuple[str, int], dict] = {}
    for (group_tf, etype, per), grp in sorted(grouped.items()):
        if period in ("train", "test") and per != period:
            continue
        hz_list = horizons_for_tf(cfg, group_tf)
        primary_h = primary_horizon_for_tf(cfg, group_tf)
        tf_min = tf_minutes(group_tf)
        syms = sorted({r["symbol"] for r in grp})
        direction = grp[0].get("direction") or "CALL"
        sessions = sorted({r["session"] for r in grp})
        for h in hz_list:
            os_h = []
            for r in grp:
                o = outcomes.get(int(r["id"]), {}).get(h)
                if o:
                    os_h.append(o)
            n = len(os_h)
            if not n:
                continue
            ft_wins = sum(1 for o in os_h if o.get("first_touch") == "+1R_first")
            ft_rate = round(ft_wins / n * 100, 2)
            ft_lo, ft_hi = wilson_ci(ft_wins, n)
            dir_vals = [int(o["direction_win"]) for o in os_h if o.get("direction_win") is not None]
            dir_wins = sum(1 for v in dir_vals if v == 1)
            dir_n = len(dir_vals)
            opt_rate = round(dir_wins / dir_n * 100, 2) if dir_n else None
            if dir_n:
                opt_lo, opt_hi = wilson_ci(dir_wins, dir_n)
            else:
                opt_lo = opt_hi = None
            if (group_tf, h) not in samples_cache:
                try:
                    samples_cache[(group_tf, h)] = _baseline_samples(group_tf, h, cfg, db_path=path)
                except Exception:
                    samples_cache[(group_tf, h)] = {}
            samples = samples_cache[(group_tf, h)]
            base_ft, base_ft_n = _baseline_weighted(
                samples,
                syms,
                group_tf,
                direction,
                sessions,
                split_ts,
                per,
                start,
                end,
                "forex",
                cfg=cfg,
                db_path=path,
                horizon=h,
            )
            base_opt, base_opt_n = _baseline_weighted(
                samples,
                syms,
                group_tf,
                direction,
                sessions,
                split_ts,
                per,
                start,
                end,
                "option",
                cfg=cfg,
                db_path=path,
                horizon=h,
            )
            mfe_s = _stats_dict([o.get("mfe_atr") for o in os_h])
            mae_s = _stats_dict([o.get("mae_atr") for o in os_h])
            close_s = _stats_dict([o.get("close_ret_atr") for o in os_h])
            out_rows.append(
                {
                    "tf": group_tf,
                    "event_type": etype,
                    "period": per,
                    "horizon": h,
                    "horizon_min": h * tf_min,
                    "is_primary": h == primary_h,
                    "n": n,
                    "forex_wins": ft_wins,
                    "forex_rate": ft_rate,
                    "forex_ci_low": ft_lo,
                    "forex_ci_high": ft_hi,
                    "forex_baseline_rate": base_ft,
                    "forex_baseline_n": base_ft_n,
                    "forex_edge_vs_baseline": (
                        round(ft_rate - base_ft, 2) if base_ft is not None else None
                    ),
                    "option_wins": dir_wins,
                    "option_losses": dir_n - dir_wins,
                    "option_ties": n - dir_n,
                    "option_n": dir_n,
                    "option_rate": opt_rate,
                    "option_ci_low": opt_lo,
                    "option_ci_high": opt_hi,
                    "option_baseline_rate": base_opt,
                    "option_baseline_n": base_opt_n,
                    "option_edge_vs_baseline": (
                        round(opt_rate - base_opt, 2)
                        if opt_rate is not None and base_opt is not None
                        else None
                    ),
                    "mean_mfe_atr": mfe_s["mean"],
                    "median_mfe_atr": mfe_s["median"],
                    "mean_mae_atr": mae_s["mean"],
                    "median_mae_atr": mae_s["median"],
                    "mean_close_ret_atr": close_s["mean"],
                    "median_close_ret_atr": close_s["median"],
                    "little_data": n < min_n,
                }
            )
        # rescue: primary horizon fail -> shorter horizon win
        primary_pairs = []
        for r in grp:
            o = outcomes.get(int(r["id"]), {}).get(primary_h)
            if o:
                primary_pairs.append((r, o))
        pf_fail = [r for r, o in primary_pairs if o.get("first_touch") == "-1R_first"]
        pf_timeout = [r for r, o in primary_pairs if o.get("first_touch") == "timeout"]
        opt_loss = [
            r
            for r, o in primary_pairs
            if o.get("direction_win") is not None and int(o["direction_win"]) == 0
        ]
        shorter = []
        for h in hz_list:
            if h >= primary_h:
                continue
            pf_h = [o for r in pf_fail if (o := outcomes.get(int(r["id"]), {}).get(h))]
            pf_win = sum(1 for o in pf_h if o.get("first_touch") == "+1R_first")
            ol_h = [o for r in opt_loss if (o := outcomes.get(int(r["id"]), {}).get(h))]
            ol_win = sum(
                1
                for o in ol_h
                if o.get("direction_win") is not None and int(o["direction_win"]) == 1
            )
            shorter.append(
                {
                    "horizon": h,
                    "horizon_min": h * tf_min,
                    "forex_n": len(pf_h),
                    "forex_rescued": pf_win,
                    "forex_rescue_pct": (round(pf_win / len(pf_h) * 100, 2) if pf_h else None),
                    "option_n": len(ol_h),
                    "option_rescued": ol_win,
                    "option_rescue_pct": (round(ol_win / len(ol_h) * 100, 2) if ol_h else None),
                }
            )
        rescue.append(
            {
                "tf": group_tf,
                "event_type": etype,
                "period": per,
                "primary_horizon": primary_h,
                "primary_horizon_min": primary_h * tf_min,
                "n": len(primary_pairs),
                "primary_forex_wins": sum(
                    1 for _, o in primary_pairs if o.get("first_touch") == "+1R_first"
                ),
                "primary_forex_fail": len(pf_fail),
                "primary_forex_timeout": len(pf_timeout),
                "primary_option_wins": sum(
                    1
                    for _, o in primary_pairs
                    if o.get("direction_win") is not None and int(o["direction_win"]) == 1
                ),
                "primary_option_losses": len(opt_loss),
                "shorter": shorter,
            }
        )

    result = {
        "generated_at": _now_iso(),
        "params_version": cfg.get("version"),
        "periods": periods,
        "period": period,
        "horizons_by_tf": cfg.get("horizons_by_tf") or {},
        "primary_horizon_by_tf": cfg.get("primary_horizon_by_tf") or {},
        "split_time_utc": split_ts.isoformat() if split_ts is not None else None,
        "rows": out_rows,
        "rescue": rescue,
    }
    _RESP_CACHE[cache_key] = (now, result)
    return result


def export_csv(
    tf: str | None = None,
    event_type: str | None = None,
    session: str | None = None,
    symbol: str | None = None,
    start: str | None = None,
    end: str | None = None,
    include_duplicates: bool = True,
    cfg: dict | None = None,
    db_path: str | None = None,
) -> str:
    cfg = cfg or load_config()
    path = _resolve_db_path(db_path)
    rows = _query_events(
        db_path=path,
        tf=tf,
        event_type=event_type,
        symbol=symbol,
        start=start,
        end=end,
        status=None,
        include_duplicates=include_duplicates,
    )
    rows = _attach_session_and_filter(rows, session)
    rows.sort(key=lambda r: r["bar_time_utc"])
    init_ema200_lab_db(path)
    conn = connect(path)
    try:
        feat_rows = conn.execute(
            "SELECT event_id, key, value, kind FROM ema200_event_features "
            "WHERE kind IN ('indicator','checklist')"
        ).fetchall()
        out_rows = conn.execute(
            "SELECT event_id, horizon, horizon_min, close_price, direction_win, "
            "mfe_atr, mae_atr, close_ret_atr, reclaimed, bars_to_reclaim, first_touch "
            "FROM ema200_event_outcomes"
        ).fetchall()
    finally:
        conn.close()
    feats: dict[int, dict[str, object]] = {}
    feat_keys = set()
    for fr in feat_rows:
        feats.setdefault(int(fr["event_id"]), {})[fr["key"]] = fr["value"]
        feat_keys.add(fr["key"])
    outcomes: dict[int, dict[int, dict]] = {}
    horizons = []
    for o in out_rows:
        outcomes.setdefault(int(o["event_id"]), {})[int(o["horizon"])] = dict(o)
        if int(o["horizon"]) not in horizons:
            horizons.append(int(o["horizon"]))
    horizons.sort()
    feat_cols = sorted(feat_keys)
    buf = io.StringIO()
    writer = csv.writer(buf)
    base_cols = [
        "id",
        "symbol",
        "tf",
        "event_type",
        "direction",
        "session",
        "bar_time_utc",
        "bar_open_utc",
        "state_before",
        "bars_in_state_before",
        "reference_price",
        "ema50",
        "ema100",
        "ema200",
        "atr",
        "touch_depth_atr",
        "decisive",
        "duplicate_flag",
        "status",
        "label",
        "label_params_version",
        "params_version",
        "resolved_at",
        "created_at",
    ]
    out_cols = []
    for h in horizons:
        for field in _OUT_FIELDS:
            out_cols.append(f"h{h}_{field}")
    writer.writerow(base_cols + [f"f_{k}" for k in feat_cols] + out_cols)
    for r in rows:
        eid = int(r["id"])
        base = [r.get(c) for c in base_cols]
        fvals = [feats.get(eid, {}).get(k) for k in feat_cols]
        ovals = []
        for h in horizons:
            oh = outcomes.get(eid, {}).get(h, {})
            for field in _OUT_FIELDS:
                ovals.append(oh.get(field))
        writer.writerow(base + fvals + ovals)
    return "\ufeff" + buf.getvalue()
