"""ema200_lab.detector — causal EMA200 retest-hold / break event detector.

No look-ahead: every event/feature at bar i uses only bars[0..i].
Reuses existing indicator/checklist functions from backend.setup_scorer.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from backend import setup_scorer as sc
from backend.ema200_lab.config import load_config

_TF_MINUTES = {"M1": 1, "M5": 5}


def tf_minutes(tf: str) -> int:
    key = str(tf).upper()
    if key in _TF_MINUTES:
        return _TF_MINUTES[key]
    if key.startswith("M") and key[1:].isdigit():
        return int(key[1:])
    raise ValueError(f"unsupported timeframe: {tf}")


def normalize_bars(bars: pd.DataFrame) -> pd.DataFrame:
    df = bars.copy()
    if not isinstance(df.index, pd.DatetimeIndex):
        if "ts" in df.columns:
            df["ts"] = pd.to_datetime(df["ts"], utc=True)
            df = df.set_index("ts")
        else:
            raise ValueError("bars ต้องมี DatetimeIndex หรือคอลัมน์ ts")
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    else:
        df.index = df.index.tz_convert("UTC")
    df = df.sort_index()
    missing = [c for c in ("open", "high", "low", "close") if c not in df.columns]
    if missing:
        raise ValueError(f"bars ขาดคอลัมน์: {missing}")
    cols = ["open", "high", "low", "close"]
    if "volume" not in df.columns:
        df["volume"] = 0.0
    cols.append("volume")
    return df[cols].astype(float)


def build_bars_from_m1(m1: pd.DataFrame, tf: str) -> pd.DataFrame:
    """M1 -> M1 (คืนตามเดิม) หรือ M5 (เฉพาะแท่งที่ครบ 5 แท่ง M1)."""
    key = str(tf).upper()
    base = normalize_bars(m1)
    if key == "M1":
        return base
    minutes = tf_minutes(key)
    kw = dict(closed="left", label="left", origin="epoch")
    rule = f"{minutes}min"
    out = pd.DataFrame(
        {
            "open": base["open"].resample(rule, **kw).first(),
            "high": base["high"].resample(rule, **kw).max(),
            "low": base["low"].resample(rule, **kw).min(),
            "close": base["close"].resample(rule, **kw).last(),
            "volume": base["volume"].resample(rule, **kw).sum(),
            "n": base["close"].resample(rule, **kw).size(),
        }
    ).dropna(subset=["open", "high", "low", "close"])
    out = out[out["n"] == minutes].drop(columns=["n"])
    return out


def _calc_dmi(
    high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14
) -> tuple[pd.Series, pd.Series]:
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(
        np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=high.index
    )
    minus_dm = pd.Series(
        np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=high.index
    )
    prev_close = close.shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(
        axis=1
    )
    atr = tr.ewm(alpha=1 / period, adjust=False).mean()
    pdi = 100 * plus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr.replace(0, np.nan)
    mdi = 100 * minus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr.replace(0, np.nan)
    return pdi, mdi


def prepare_context(bars: pd.DataFrame, cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    df = normalize_bars(bars)
    close, high, low = df["close"], df["high"], df["low"]
    ema_period = int(cfg.get("ema_period", 200))
    fast_periods = list(cfg.get("ema_fast_periods", [50, 100]))
    ema50 = sc._calc_ema(close, int(fast_periods[0]))
    ema100 = sc._calc_ema(close, int(fast_periods[1]))
    ema200 = sc._calc_ema(close, ema_period)
    atr = sc._calc_atr(high, low, close, int(cfg.get("atr_period", 14)))
    rsi = sc._calc_rsi(close, int(cfg.get("rsi_period", 14)))
    adx = sc._calc_adx(high, low, close, int(cfg.get("adx_period", 14)))
    pdi, mdi = _calc_dmi(high, low, close, int(cfg.get("adx_period", 14)))
    bb_mid, bb_up, bb_lo, bb_width = sc._calc_bollinger_bands(
        close, int(cfg.get("bb_period", 20)), float(cfg.get("bb_std", 2.0))
    )
    hour_close = close.resample("1h", closed="left", label="left").last().dropna()
    return {
        "bars": df,
        "ema50": ema50,
        "ema100": ema100,
        "ema200": ema200,
        "atr": atr,
        "rsi": rsi,
        "adx": adx,
        "pdi": pdi,
        "mdi": mdi,
        "bb_mid": bb_mid,
        "bb_up": bb_up,
        "bb_lo": bb_lo,
        "bb_width": bb_width,
        "hour_close": hour_close,
        "cfg": cfg,
    }


def _iso(ts: pd.Timestamp) -> str:
    return pd.Timestamp(ts).tz_convert("UTC").isoformat()


def detect_events(
    bars: pd.DataFrame,
    symbol: str,
    tf: str,
    cfg: dict | None = None,
    prepared: dict | None = None,
    only_last_bar: bool = False,
) -> list[dict]:
    """ตรวจเหตุการณ์ EMA200 ทั้ง 4 ชนิดแบบ causal บน bars ที่ให้."""
    cfg = cfg or load_config()
    ctx = prepared if prepared is not None else prepare_context(bars, cfg)
    df = ctx["bars"]
    n = len(df)
    if n == 0:
        return []
    close_a = df["close"].to_numpy(dtype=float)
    high_a = df["high"].to_numpy(dtype=float)
    low_a = df["low"].to_numpy(dtype=float)
    ema200_a = ctx["ema200"].to_numpy(dtype=float)
    ema50_a = ctx["ema50"].to_numpy(dtype=float)
    ema100_a = ctx["ema100"].to_numpy(dtype=float)
    atr_a = ctx["atr"].to_numpy(dtype=float)
    idx_ts = df.index

    warmup = int(cfg.get("warmup_bars", 600))
    trend_min = int(cfg.get("trend_min_bars", 20))
    tol_factor = float(cfg.get("touch_tol_atr", 0.10))
    confirm_max = int(cfg.get("confirm_max_bars", 3))
    cooldown = int(cfg.get("cooldown_bars", 10))
    decisive_atr = float(cfg.get("decisive_atr", 0.25))
    params_version = str(cfg.get("version", "unversioned"))
    tf_min = tf_minutes(tf)

    events: list[dict] = []
    above_run = 0
    below_run = 0
    pending_long: dict | None = None
    pending_short: dict | None = None
    last_event_idx: dict[tuple[str, str], int] = {}

    def _add_event(
        i: int,
        event_type: str,
        direction: str,
        state_before: str | None,
        bars_in_state: int,
        touch_idx: int,
        state_ref: str | None = None,
    ) -> None:
        cfg_key = (event_type, direction)
        dup = 0
        if cfg_key in last_event_idx and (i - last_event_idx[cfg_key]) <= cooldown:
            dup = 1
        last_event_idx[cfg_key] = i
        if only_last_bar and i != n - 1:
            return
        if i < warmup:
            return
        t = int(touch_idx)
        e_i = float(ema200_a[i])
        a_i = float(atr_a[i])
        c_i = float(close_a[i])
        if event_type == "retest_hold_long":
            e_t = float(ema200_a[t])
            a_t = float(atr_a[t])
            touch_depth = max(0.0, e_t - float(low_a[t])) / a_t if a_t > 0 else 0.0
            decisive = None
        elif event_type == "retest_hold_short":
            e_t = float(ema200_a[t])
            a_t = float(atr_a[t])
            touch_depth = max(0.0, float(high_a[t]) - e_t) / a_t if a_t > 0 else 0.0
            decisive = None
        elif event_type == "break_down":
            touch_depth = max(0.0, e_i - c_i) / a_i if a_i > 0 else 0.0
            decisive = int(abs(c_i - e_i) >= decisive_atr * a_i) if a_i > 0 else 0
        else:  # break_up
            touch_depth = max(0.0, c_i - e_i) / a_i if a_i > 0 else 0.0
            decisive = int(abs(c_i - e_i) >= decisive_atr * a_i) if a_i > 0 else 0
        bar_open = idx_ts[i]
        bar_close = bar_open + pd.Timedelta(minutes=tf_min)
        events.append(
            {
                "symbol": symbol,
                "tf": tf,
                "event_type": event_type,
                "direction": direction,
                "bar_open_utc": _iso(bar_open),
                "bar_time_utc": _iso(bar_close),
                "state_before": state_ref or state_before,
                "bars_in_state_before": int(bars_in_state),
                "reference_price": c_i,
                "ema50": float(ema50_a[i]),
                "ema100": float(ema100_a[i]),
                "ema200": e_i,
                "atr": a_i,
                "touch_bar_open_utc": _iso(idx_ts[t]),
                "touch_depth_atr": float(touch_depth),
                "decisive": decisive,
                "duplicate_flag": dup,
                "status": "pending",
                "params_version": params_version,
                "bar_index": int(i),
                "touch_index": t,
            }
        )

    for i in range(n):
        e = float(ema200_a[i]) if ema200_a[i] == ema200_a[i] else math.nan
        a = float(atr_a[i]) if atr_a[i] == atr_a[i] else math.nan
        if not np.isfinite(e) or e <= 0 or not np.isfinite(a) or a <= 0:
            continue
        c = float(close_a[i])
        h = float(high_a[i])
        lo = float(low_a[i])

        state_before = (
            "UP" if above_run >= trend_min else ("DOWN" if below_run >= trend_min else None)
        )
        bars_before = (
            above_run if state_before == "UP" else below_run if state_before == "DOWN" else 0
        )

        if pending_long is not None and (i - pending_long["touch_index"]) > confirm_max:
            pending_long = None
        if pending_short is not None and (i - pending_short["touch_index"]) > confirm_max:
            pending_short = None

        handled = False
        # pending long confirmation / break back
        if pending_long is not None:
            if c < e:
                _add_event(
                    i,
                    "break_down",
                    "PUT",
                    "UP",
                    pending_long["bars_in_state_before"],
                    i,
                    state_ref="UP",
                )
                pending_long = None
                handled = True
            elif c > e:
                _add_event(
                    i,
                    "retest_hold_long",
                    "CALL",
                    "UP",
                    pending_long["bars_in_state_before"],
                    pending_long["touch_index"],
                    state_ref="UP",
                )
                pending_long = None
                handled = True
            else:
                handled = True
        # pending short confirmation / break back
        if not handled and pending_short is not None:
            if c > e:
                _add_event(
                    i,
                    "break_up",
                    "CALL",
                    "DOWN",
                    pending_short["bars_in_state_before"],
                    i,
                    state_ref="DOWN",
                )
                pending_short = None
                handled = True
            elif c < e:
                _add_event(
                    i,
                    "retest_hold_short",
                    "PUT",
                    "DOWN",
                    pending_short["bars_in_state_before"],
                    pending_short["touch_index"],
                    state_ref="DOWN",
                )
                pending_short = None
                handled = True
            else:
                handled = True

        if not handled:
            if state_before == "UP":
                if c < e:
                    pending_long = None
                    _add_event(i, "break_down", "PUT", "UP", bars_before, i)
                elif c > e:
                    if lo <= e + tol_factor * a:
                        _add_event(i, "retest_hold_long", "CALL", "UP", bars_before, i)
                else:  # close == EMA200
                    if lo <= e + tol_factor * a:
                        pending_long = {
                            "touch_index": i,
                            "bars_in_state_before": bars_before,
                        }
            elif state_before == "DOWN":
                if c > e:
                    pending_short = None
                    _add_event(i, "break_up", "CALL", "DOWN", bars_before, i)
                elif c < e:
                    if h >= e - tol_factor * a:
                        _add_event(i, "retest_hold_short", "PUT", "DOWN", bars_before, i)
                else:
                    if h >= e - tol_factor * a:
                        pending_short = {
                            "touch_index": i,
                            "bars_in_state_before": bars_before,
                        }

        if c > e:
            above_run += 1
            below_run = 0
        elif c < e:
            below_run += 1
            above_run = 0
        else:
            above_run = 0
            below_run = 0

    return events


def _num(v) -> float | None:
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except Exception:
        return None


def build_event_features(
    bars: pd.DataFrame,
    event: dict,
    cfg: dict | None = None,
    prepared: dict | None = None,
    ml_context: dict | None = None,
    h1_closes: pd.Series | None = None,
) -> list[dict]:
    """สร้าง snapshot ตัวชี้วัด + 11-Checklist ณ แท่งเหตุการณ์ (causal)."""
    cfg = cfg or load_config()
    ctx = prepared if prepared is not None else prepare_context(bars, cfg)
    df = ctx["bars"]
    i = int(event["bar_index"])
    c = float(df["close"].iloc[i])
    o = float(df["open"].iloc[i])
    h = float(df["high"].iloc[i])
    lo = float(df["low"].iloc[i])
    rng = h - lo
    a = float(ctx["atr"].iloc[i]) if not pd.isna(ctx["atr"].iloc[i]) else math.nan
    e200 = float(ctx["ema200"].iloc[i])
    e100 = float(ctx["ema100"].iloc[i])
    e50 = float(ctx["ema50"].iloc[i])
    body = abs(c - o)
    upper_wick = h - max(o, c)
    lower_wick = min(o, c) - lo
    vol = float(df["volume"].iloc[i])
    vol_avg = float(df["volume"].iloc[max(0, i - 19) : i + 1].mean()) if i >= 0 else 0.0
    ema200_prev20 = (
        float(ctx["ema200"].iloc[i - 20])
        if i >= 20 and not pd.isna(ctx["ema200"].iloc[i - 20])
        else None
    )
    rows: list[dict] = []

    def add(key: str, value=None, threshold=None, passed=None, kind="indicator", note=None):
        rows.append(
            {
                "key": key,
                "value": _num(value),
                "threshold": _num(threshold) if threshold is not None else None,
                "passed": passed,
                "kind": kind,
                "note": note,
            }
        )

    add("open", o)
    add("high", h)
    add("low", lo)
    add("close", c)
    add("atr", a)
    add("range_atr", rng / a if a and a > 0 else None)
    add("body_ratio", body / rng if rng > 0 else 0.0)
    add("upper_wick_ratio", upper_wick / rng if rng > 0 else 0.0)
    add("lower_wick_ratio", lower_wick / rng if rng > 0 else 0.0)
    add("volume", vol)
    if vol_avg > 0:
        add("volume_ratio_20", vol / vol_avg)
    else:
        add("volume_ratio_20", None, note="ไม่มีข้อมูล volume (Deriv feed volume=0)")
    add("touch_depth_atr", event.get("touch_depth_atr"))
    add("ema50", e50)
    add("ema100", e100)
    add("ema200", e200)
    add("dist_close_ema200_atr", (c - e200) / a if a and a > 0 else None)
    add(
        "ema200_slope_20_atr",
        (e200 - ema200_prev20) / a if (ema200_prev20 is not None and a and a > 0) else None,
    )
    add("bars_in_state_before", event.get("bars_in_state_before"))
    add("adx", ctx["adx"].iloc[i], threshold=20.0)
    add("pdi", ctx["pdi"].iloc[i])
    add("mdi", ctx["mdi"].iloc[i])
    add("rsi", ctx["rsi"].iloc[i])
    add("bb_mid", ctx["bb_mid"].iloc[i])
    add("bb_upper", ctx["bb_up"].iloc[i])
    add("bb_lower", ctx["bb_lo"].iloc[i])
    add("bb_width", ctx["bb_width"].iloc[i])

    # MTF H1 trend from closed hourly bars before this event close (no lookahead)
    event_close = df.index[i] + pd.Timedelta(minutes=tf_minutes(event.get("tf", "M5")))
    if h1_closes is not None:
        h1 = pd.Series(h1_closes).dropna()
        if isinstance(h1.index, pd.DatetimeIndex) and h1.index.tz is None:
            h1.index = h1.index.tz_localize("UTC")
    else:
        h1 = ctx["hour_close"]
    h1 = h1[h1.index < event_close.floor("h")]
    if len(h1) >= 200:
        h1_e200 = float(h1.ewm(span=200, adjust=False).mean().iloc[-1])
        h1_last = float(h1.iloc[-1])
        trend_val = 1.0 if h1_last > h1_e200 else -1.0
        add("mtf_h1_trend", trend_val, note="UP" if trend_val > 0 else "DOWN")
    else:
        add("mtf_h1_trend", None, note="ข้อมูล H1 ไม่พอ")

    # ML latest snapshot (ถ้ามี context)
    for tf_label in ("M1", "M5"):
        ml = (ml_context or {}).get(tf_label)
        if ml:
            add(f"ml_prob_up_{tf_label}", ml.get("prob_up"))
            add(f"ml_prob_down_{tf_label}", ml.get("prob_down"))

    # 11-Checklist snapshot via existing score_setup (causal prefix window)
    prefix = df.iloc[: i + 1]
    win = int(cfg.get("feature_window_bars", 1200))
    window = prefix.tail(win)
    if len(window) >= 210:
        try:
            res = sc.score_setup(
                window,
                timeframe=str(event.get("tf", "M5")),
                target_hold_minutes=30,
                symbol=event.get("symbol", ""),
                direction_override=event.get("direction"),
                h1_closes=h1 if len(h1) > 0 else None,
            )
            conds = res.conditions_log or {}
            for key in (
                "c1_fractal_sr",
                "c2_bb_break",
                "c3_rsi_ob_os",
                "c4_rsi_div",
                "c5_adx",
                "c6_pa",
                "c7_fractal_trend",
                "c8_grip",
                "c9_bb_width",
                "c10_mtf",
                "c11_ema_slope",
            ):
                item = conds.get(key) or {}
                ok = bool(item.get("pass"))
                add(
                    key,
                    value=1.0 if ok else 0.0,
                    passed=int(ok),
                    kind="checklist",
                    note=item.get("note"),
                )
            add("checklist_passed", res.conditions_passed, threshold=11.0)
            add("checklist_total", res.conditions_total or 11)
        except Exception as e:  # observer ต้องไม่ล้มทั้งระบบ
            add("checklist_error", note=str(e)[:300], kind="meta")
    else:
        add("checklist_error", note="ข้อมูลไม่พอ (<210 แท่ง)", kind="meta")
    return rows
