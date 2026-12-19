"""
setup_scorer.py — V9: Two-Tier Signal System (11 Checklist Conditions)
=====================================================================
Importance 1 (EMERGENCY):
  Price TOUCHES EMA200 → Fire signal IMMEDIATELY
  + Log all 11 conditions (pass/fail) for future analysis
  + "เมื่อ EMA200 แตะแล้ว เงื่อนไขใดผ่าน → ออเดอร์ชนะ"

Importance 2 (WAITING):
  Price CROSSES EMA100 but hasn't touched EMA200 yet
  → Wait until 7/11 conditions pass → Fire
  + Log all 11 conditions

11 Checklist Conditions:
  1. Fractal S/R zone alignment (lookback historical zones)
  2. Price breaks BB (direction-aware)
  3. RSI OVB/OVS (70/30)
  4. RSI Divergence at fractal S/R (divergence only, no convergence)
  5. ADX > 20 (log value for analysis)
  6. Price Action: Hammer / Doji at horizontal zone
  7. Trend from fractal swing high/low (HH/HL = uptrend)
  8. Grip (round numbers) ±0.5 gold / scaled forex
  9. BB squeeze or expansion (direct comparison)
  10. Multi-timeframe trend: EMA50>100>200 alignment (M1/M15/M30/H1/H4, 3/5)
  11. EMA Slope: Linear Regression + Normalize (Upward/Downward/Horizontal)
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

CONFIG_PATH = Path(__file__).resolve().parent / "setup_config.json"
_config_cache: dict = {"mtime": 0.0, "data": None}


def load_config() -> dict:
    try:
        mtime = os.stat(CONFIG_PATH).st_mtime
        if _config_cache["data"] is not None and _config_cache["mtime"] == mtime:
            return _config_cache["data"]
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
        _config_cache.update(mtime=mtime, data=cfg)
        return cfg
    except Exception:
        return _config_cache["data"] or {}


@dataclass
class SetupResult:
    timeframe: str
    target_hold_minutes: int
    score: float = 0.0
    max_score: int = 10
    tier: str = "NONE"
    direction: str = ""
    bias: str = ""
    entry_trigger: bool = False
    entry_trigger_note: str = ""
    details: dict[str, dict] = field(default_factory=dict)
    grip_hits: list[str] = field(default_factory=list)
    score_breakdown: dict[str, float] = field(default_factory=dict)
    model_prob: float | None = None
    ema200_price: float | None = None
    dist200_pct: float | None = None
    near_ema200: bool = False
    touched_ema200: bool = False
    crossed_ema100: bool = False
    # V8: Two-tier system
    importance: int = 0  # 1 = EMA200 touch (emergency), 2 = EMA100 cross (waiting)
    conditions_passed: int = 0  # How many of 10 conditions passed
    conditions_total: int = 10
    conditions_log: dict = field(default_factory=dict)  # Full log of all 10 conditions
    touch_case: str = ""  # TICK_TOUCH / WICK_TOUCH / CLOSE_TOUCH / ""


# ── Indicators ────────────────────────────────────────────────────────────────
def _calc_ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def _calc_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = (delta.where(delta > 0, 0)).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.where(delta < 0, 0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def _calc_bollinger_bands(series: pd.Series, period: int = 20, std_dev: float = 2.0):
    sma = series.rolling(window=period).mean()
    std = series.rolling(window=period).std()
    upper = sma + (std * std_dev)
    lower = sma - (std * std_dev)
    width_pct = (upper - lower) / sma * 100.0
    return sma, upper, lower, width_pct


def _calc_atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False).mean()


def _calc_adx(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(
        np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=high.index
    )
    minus_dm = pd.Series(
        np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=high.index
    )
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = tr.ewm(alpha=1 / period, adjust=False).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr.replace(0, np.nan)
    minus_di = 100 * minus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr.replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(alpha=1 / period, adjust=False).mean()


# ── Fractal Detection (Williams Fractal 15: 7 left, 1 center, 7 right) ─────
def _find_fractals(high: pd.Series, low: pd.Series, left: int = 7, right: int = 7):
    n = len(high)
    H = [float(x) for x in high]
    L = [float(x) for x in low]
    piv_highs: list[tuple[int, float]] = []
    piv_lows: list[tuple[int, float]] = []
    for i in range(left, n - right):
        h, lo = H[i], L[i]
        is_h = h > max(H[i - left : i]) and h > max(H[i + 1 : i + right + 1])
        is_l = lo < min(L[i - left : i]) and lo < min(L[i + 1 : i + right + 1])
        if is_h:
            piv_highs.append((i, h))
        elif is_l:
            piv_lows.append((i, lo))
    return piv_highs, piv_lows


def _fractal_structure(piv_highs, piv_lows) -> str:
    if len(piv_highs) >= 2 and piv_highs[-1][1] > piv_highs[-2][1]:
        hh = True
    elif len(piv_highs) >= 2:
        hh = False
    else:
        hh = None
    if len(piv_lows) >= 2 and piv_lows[-1][1] > piv_lows[-2][1]:
        hl = True
    elif len(piv_lows) >= 2:
        hl = False
    else:
        hl = None
    if hh and hl:
        return "UPTREND"
    if hh is False and hl is False:
        return "DOWNTREND"
    return "SIDEWAYS"


# ══════════════════════════════════════════════════════════════════════════════
# 10 CONDITIONS
# ══════════════════════════════════════════════════════════════════════════════


def _build_fractal_zones(piv_highs, piv_lows, atr_val: float, atr_multiplier: float = 0.5):
    """สร้างโซน S/R รอบ fractal ทุกตัว โดยใช้ Tolerance_Range = ATR * ATR_Multiplier
    แล้ว merge โซนที่ซ้อนทับกัน (เก็บเฉพาะ fractal ตัวใหม่สุดในกลุ่มที่ overlap)"""
    tolerance = atr_val * atr_multiplier
    raw = [(idx, price, "H") for idx, price in piv_highs] + [
        (idx, price, "L") for idx, price in piv_lows
    ]
    raw.sort(key=lambda x: x[0])  # เรียงตามเวลา เก่า→ใหม่

    zones = []  # each: {"idx","price","kind","lo","hi"}
    for idx, price, kind in raw:
        lo, hi = price - tolerance, price + tolerance
        merged = False
        for z in zones:
            if not (hi < z["lo"] or lo > z["hi"]):  # overlap
                if idx >= z["idx"]:  # เก็บตัวใหม่สุดในกลุ่ม overlap
                    z.update(idx=idx, price=price, kind=kind, lo=lo, hi=hi)
                merged = True
                break
        if not merged:
            zones.append({"idx": idx, "price": price, "kind": kind, "lo": lo, "hi": hi})
    return zones


def _cond1_fractal_sr(
    df: pd.DataFrame,
    piv_highs,
    piv_lows,
    direction: str,
    atr_val: float,
    atr_multiplier: float = 0.5,
) -> dict:
    """Fractal S/R zone — Tolerance_Range = ATR(14) * ATR_Multiplier(0.5) รอบ fractal
    โซนที่ซ้อนทับกันจะถูก merge (เก็บ fractal ใหม่สุด) ก่อนเช็คว่าราคาปัจจุบันอยู่ในโซนไหน"""
    last_close = float(df["close"].iloc[-1])
    zones = _build_fractal_zones(piv_highs, piv_lows, atr_val, atr_multiplier)

    for z in reversed(zones):  # เช็คโซนใหม่สุดก่อน
        if z["lo"] <= last_close <= z["hi"]:
            label = "แนวต้าน" if z["kind"] == "H" else "แนวรับ"
            return {
                "pass": True,
                "zone": z,
                "note": f"ราคาอยู่ในโซน{label} fractal ({z['lo']:.2f}–{z['hi']:.2f}) "
                f"ATR-tol=±{atr_val * atr_multiplier:.2f}",
            }

    return {"pass": False, "zone": None, "note": "ราคาไม่ได้อยู่ในโซน S/R จาก fractal (ATR-based)"}


def _cond2_bb_break(df: pd.DataFrame, bb_up, bb_lo, direction: str) -> dict:
    """Price breaks BB"""
    last_close = float(df["close"].iloc[-1])
    last_up = float(bb_up.iloc[-1]) if not np.isnan(bb_up.iloc[-1]) else 0
    last_lo = float(bb_lo.iloc[-1]) if not np.isnan(bb_lo.iloc[-1]) else 0

    if direction == "CALL" and last_close <= last_lo:
        return {"pass": True, "note": f"ราคา {last_close:.2f} ทะลุ BB ล่าง {last_lo:.2f}"}
    elif direction == "PUT" and last_close >= last_up:
        return {"pass": True, "note": f"ราคา {last_close:.2f} ทะลุ BB บน {last_up:.2f}"}

    return {
        "pass": False,
        "note": f"ราคา {last_close:.2f} ไม่ได้ทะลุ BB ({last_lo:.2f}-{last_up:.2f})",
    }


def _cond3_rsi_ob_os(rsi_val: float, direction: str) -> dict:
    """RSI OVB/OVS — 70/30"""
    if direction == "CALL" and rsi_val < 30:
        return {"pass": True, "note": f"RSI={rsi_val:.1f} oversold (<30)"}
    elif direction == "PUT" and rsi_val > 70:
        return {"pass": True, "note": f"RSI={rsi_val:.1f} overbought (>70)"}
    return {"pass": False, "note": f"RSI={rsi_val:.1f} ไม่ใช่ OVB/OVS"}


def _cond4_rsi_divergence(
    rsi: pd.Series,
    piv_highs_sig,
    piv_lows_sig,
    above_ema200: bool,
    last_close: float,
    cur_idx: int,
    rsi_ob: float = 70.0,
    rsi_os: float = 30.0,
    diff_threshold: float = 3.0,
    lookback: int = 100,
) -> dict:
    """RSI Divergence ตามสเปก:
    CASE A (ราคาเหนือ EMA200): หา Fractal Low นัยสำคัญ (period=15) ที่ใกล้ที่สุด
        ภายใน lookback แท่ง ซึ่ง ณ แท่งนั้น RSI เคย <= OS มาก่อน แล้วเช็ค
        ราคาปัจจุบัน <= ราคา fractal, RSI ปัจจุบัน > RSI อดีต, ห่างกัน >= threshold
    CASE B (ราคาใต้ EMA200): กลับด้าน ใช้ Fractal High + OB
    """
    last_rsi = float(rsi.iloc[-1]) if len(rsi) > 0 else 50.0

    if above_ema200:
        # เลือก fractal low นัยสำคัญตัวล่าสุดในช่วง lookback ที่เคย oversold
        for i_frac, p_frac in reversed(piv_lows_sig):
            if i_frac >= len(rsi) or (cur_idx - i_frac) > lookback:
                continue
            r_frac = float(rsi.iloc[i_frac])
            if r_frac > rsi_os:
                continue  # ต้องเคย oversold มาก่อนตามสเปก
            diff = last_rsi - r_frac
            if last_close <= p_frac and diff >= diff_threshold:
                return {
                    "pass": True,
                    "note": (
                        f"Bullish Divergence: ราคา {p_frac:.2f}→{last_close:.2f} (≤) "
                        f"RSI {r_frac:.1f}(OS)→{last_rsi:.1f} (Δ{diff:+.1f} ≥{diff_threshold})"
                    ),
                }
            break  # ใช้เฉพาะ fractal ที่นัยสำคัญและใกล้สุดตัวเดียว ตามสเปก
        return {
            "pass": False,
            "note": "ไม่พบ Bullish Divergence (fractal low นัยสำคัญ+OS ในระยะ lookback)",
        }

    else:
        for i_frac, p_frac in reversed(piv_highs_sig):
            if i_frac >= len(rsi) or (cur_idx - i_frac) > lookback:
                continue
            r_frac = float(rsi.iloc[i_frac])
            if r_frac < rsi_ob:
                continue  # ต้องเคย overbought มาก่อนตามสเปก
            diff = r_frac - last_rsi
            if last_close >= p_frac and diff >= diff_threshold:
                return {
                    "pass": True,
                    "note": (
                        f"Bearish Divergence: ราคา {p_frac:.2f}→{last_close:.2f} (≥) "
                        f"RSI {r_frac:.1f}(OB)→{last_rsi:.1f} (Δ{diff:+.1f} ≥{diff_threshold})"
                    ),
                }
            break
        return {
            "pass": False,
            "note": "ไม่พบ Bearish Divergence (fractal high นัยสำคัญ+OB ในระยะ lookback)",
        }


def _cond5_adx(adx_val: float) -> dict:
    """ADX > 20 + log ค่า ADX เต็มใน note สำหรับวิเคราะห์"""
    if adx_val >= 20:
        return {"pass": True, "note": f"ADX={adx_val:.1f} (>=20) เทรนแข็งแรง"}
    return {"pass": False, "note": f"ADX={adx_val:.1f} (<20) เทรนอ่อน"}


def _classify_candle_pa(
    o: float,
    h: float,
    lo: float,
    c: float,
    hammer_body_ratio: float = 30.0,
    doji_body_ratio: float = 10.0,
    doji_shadow_diff: float = 15.0,
):
    """คืน pa_type ('Hammer'/'Inverted_Hammer'/'Doji'/None) ตามสูตรสเปกเป๊ะ:
    Body_Range=|C-O|, Total_Range=H-L, Upper=H-max(O,C), Lower=min(O,C)-L"""
    total_range = h - lo
    if total_range <= 0:
        return None
    body = abs(c - o)
    body_pct = (body / total_range) * 100.0
    upper = h - max(o, c)
    lower = min(o, c) - lo

    # Doji: body ต้องบางมาก + shadow สมดุลกันภายใน 15% ของ Total_Range
    if body_pct <= doji_body_ratio:
        shadow_diff_pct = (abs(upper - lower) / total_range) * 100.0
        if shadow_diff_pct <= doji_shadow_diff:
            return "Doji"

    if body_pct <= hammer_body_ratio and body > 0:
        if lower >= body * 2 and upper < body * 0.5:
            return "Hammer"
        if upper >= body * 2 and lower < body * 0.5:
            return "Inverted_Hammer"
    return None


def _breakout_fast_call_rule(o: float, h: float, lo: float, c: float, e200: float) -> str | None:
    """แท่ง BREAKOUT ลง (เปิดเหนือ EMA200 → ปิดต่ำกว่า) ที่ส่ง CALL ได้ทันทีตามกติกาเจ้าของ:

    A 'CALL_OPEN_GT_2X_CLOSE': ระยะ open→EMA > 2 × ระยะ close→EMA
    B 'CALL_LOWER_WICK_GT_BODY': open→EMA ไม่กว้างกว่า close→EMA และ
       ไส้ล่าง (close − low) > body (open − close) = PA ปฏิเสธราคาจริง
    คืนชื่อกฎ หรือ None ถ้าไม่เข้าเงื่อนไข
    """
    if not (o > e200 and c < e200):
        return None
    dist_open = o - e200
    dist_close = e200 - c
    if dist_open <= 0 or dist_close <= 0:
        return None
    if dist_open > 2.0 * dist_close:
        return "CALL_OPEN_GT_2X_CLOSE"
    body = o - c
    lower_wick = c - lo
    if dist_open <= dist_close and body > 0 and lower_wick > body:
        return "CALL_LOWER_WICK_GT_BODY"
    return None


def _sr_zone_for_bar(row: pd.Series, direction: str) -> tuple[float, float]:
    """โซน PA rejection จากแท่ง (กติกาเจ้าของ 2026-12-18 รอบ 2):
    - CALL (buy) ใช้โซนไส้ล่าง (LOW .. body bottom):
        แท่งเขียว (close ≥ open) → LOW .. OPEN
        แท่งแดง  (close <  open) → LOW .. CLOSE
    - PUT (sell) ใช้โซนไส้บน (body top .. HIGH):
        แท่งเขียว → CLOSE .. HIGH
        แท่งแดง  → OPEN .. HIGH
    คืน (zone_low, zone_high) เรียงจากน้อย→มาก
    """
    o = float(row["open"])
    c = float(row["close"])
    if str(direction).upper() == "PUT":
        h = float(row["high"])
        body_top = max(o, c)
        return (min(body_top, h), max(body_top, h))
    lo = float(row["low"])
    body_bottom = min(o, c)
    return (min(lo, body_bottom), max(lo, body_bottom))


def _classify_rejection_pa(o: float, h: float, lo: float, c: float) -> str | None:
    """คืนชนิด PA: Hammer / Inverted_Hammer / LowerWick_Rejection / UpperWick_Rejection
    (ไส้ > body = การปฏิเสธราคาจริง) — คืน None ถ้าไม่ใช่"""
    pa_type = _classify_candle_pa(o, h, lo, c)
    body = abs(c - o)
    lower = min(o, c) - lo
    upper = h - max(o, c)
    if pa_type in ("Hammer", "Inverted_Hammer"):
        return pa_type
    if body > 0 and lower > body and lower >= upper:
        return "LowerWick_Rejection"
    if body > 0 and upper > body and upper > lower:
        return "UpperWick_Rejection"
    return pa_type if pa_type != "Doji" else None


def _check_pa_confirmation_history(
    df: pd.DataFrame,
    direction: str,
    zone_lo: float | None = None,
    zone_hi: float | None = None,
    atr: float | None = None,
    tol_atr: float = 0.5,
    lookback: int = 1000,
) -> dict:
    """c6_pa (v3 2026-12-18 ตามเจ้าของ): ย้อนดูอดีตได้ไกลสูงสุด `lookback` แท่ง
    ไม่จำกัดแค่ 10-15 แท่ง — หาแท่ง PA ไส้ปฏิเสธราคา (ไส้ > body) ที่ "ราคาอยู่ใกล้โซนเดียวกัน"
    กับโซนของแท่งสัญญาณ (CALL: low..open / PUT: open..high) ภายใน tol = tol_atr × ATR

    CALL: Hammer, LowerWick_Rejection
    PUT : Inverted_Hammer, UpperWick_Rejection
    คืน pa_type, pa_bar, pa_bars_back, pa_zone_low/high, sr_zone_low/high
    """
    if df is None or df.empty or len(df) < 2:
        return {"pass": False, "note": "ไม่มีข้อมูลให้ตรวจ PA"}
    last_idx = len(df) - 1
    last_row = df.iloc[-1]
    last_close = float(last_row["close"])
    direction_u = str(direction or "").upper()
    # ช่วงราคาที่ใช้ค้นหา "ราคาเก่าย้อนหลัง": CALL = close..low · PUT = close..high
    if direction_u == "PUT":
        search_lo = min(last_close, float(last_row["high"]))
        search_hi = max(last_close, float(last_row["high"]))
    else:
        search_lo = min(float(last_row["low"]), last_close)
        search_hi = max(float(last_row["low"]), last_close)
    sig_zone_lo, sig_zone_hi = _sr_zone_for_bar(last_row, direction)
    tol = abs(float(atr or 0.0)) * float(tol_atr or 0.0)
    n = max(1, int(lookback or 1000))
    allowed = {
        "CALL": {"Hammer", "LowerWick_Rejection"},
        "PUT": {"Inverted_Hammer", "UpperWick_Rejection"},
    }.get(direction_u, set())
    # 1) ย้อนหาวัน/แท่งล่าสุดก่อนหน้าที่ยังมีราคาอยู่ในช่วง close..low (หรือ close..high)
    min_idx = max(0, last_idx - n)
    visit_idx = None
    scanned = 0
    for i in range(last_idx - 1, min_idx - 1, -1):
        scanned += 1
        row_i = df.iloc[i]
        if float(row_i["low"]) <= search_hi + tol and float(row_i["high"]) >= search_lo - tol:
            visit_idx = i
            break
    if visit_idx is None:
        return {
            "pass": False,
            "pa_lookback_scanned": scanned,
            "sr_zone_low": round(sig_zone_lo, 6),
            "sr_zone_high": round(sig_zone_hi, 6),
            "search_zone_low": round(search_lo, 6),
            "search_zone_high": round(search_hi, 6),
            "signal_close": round(last_close, 6),
            "note": (
                f"ไม่พบราคาเก่าย้อนหลังในช่วง {search_lo:.2f}–{search_hi:.2f} "
                f"ใน {scanned} แท่ง (สูงสุด {n}) → ไม่ถือเป็น PA"
            ),
        }
    # 2) ตรวจ PA ที่แท่ง visit แรกสุด; ถ้าไม่ใช่ ให้ย้อนได้อีกไม่เกิน 5 แท่ง (รวม 6 แท่ง = 30 นาที M5)
    window_start = max(0, visit_idx - 5)
    pa_idx = None
    pa_type_found = None
    for k in range(visit_idx, window_start - 1, -1):
        rk = df.iloc[k]
        o, h, lo, c = (
            float(rk["open"]),
            float(rk["high"]),
            float(rk["low"]),
            float(rk["close"]),
        )
        pa_t = _classify_rejection_pa(o, h, lo, c)
        if pa_t in allowed:
            pa_idx = k
            pa_type_found = pa_t
            break
    visit_ts = str(df.index[visit_idx])
    if pa_idx is None or pa_type_found is None:
        return {
            "pass": False,
            "pa_lookback_scanned": scanned,
            "pa_visit_bar": visit_ts,
            "pa_visit_bars_back": last_idx - visit_idx,
            "pa_window_bars_scanned": visit_idx - window_start + 1,
            "sr_zone_low": round(sig_zone_lo, 6),
            "sr_zone_high": round(sig_zone_hi, 6),
            "search_zone_low": round(search_lo, 6),
            "search_zone_high": round(search_hi, 6),
            "signal_close": round(last_close, 6),
            "note": (
                f"ราคาเก่าล่าสุดที่ช่วง {search_lo:.2f}–{search_hi:.2f} คือแท่ง {visit_ts} "
                f"(ย้อน {last_idx - visit_idx} แท่ง) แต่ไม่พบ PA ในแท่งนั้นและ 5 แท่งก่อนหน้า "
                f"({visit_idx - window_start + 1} แท่ง = ≤30 นาที M5) → ไม่ถือเป็น PA"
            ),
        }
    pa_row = df.iloc[pa_idx]
    pa_lo, pa_hi = _sr_zone_for_bar(pa_row, direction)
    o, h, lo, c = (
        float(pa_row["open"]),
        float(pa_row["high"]),
        float(pa_row["low"]),
        float(pa_row["close"]),
    )
    body = abs(c - o)
    lower = min(o, c) - lo
    upper = h - max(o, c)
    wick_val = lower if pa_type_found in ("Hammer", "LowerWick_Rejection") else upper
    pa_ts = str(df.index[pa_idx])
    return {
        "pass": True,
        "pa_type": pa_type_found,
        "pa_bar": pa_ts,
        "pa_bars_back": last_idx - pa_idx,
        "pa_bars_before_visit": visit_idx - pa_idx,
        "pa_visit_bar": visit_ts,
        "pa_visit_bars_back": last_idx - visit_idx,
        "pa_window_bars_scanned": visit_idx - pa_idx + 1,
        "pa_lookback_scanned": scanned,
        "pa_zone_low": round(pa_lo, 6),
        "pa_zone_high": round(pa_hi, 6),
        "sr_zone_low": round(sig_zone_lo, 6),
        "sr_zone_high": round(sig_zone_hi, 6),
        "search_zone_low": round(search_lo, 6),
        "search_zone_high": round(search_hi, 6),
        "signal_close": round(last_close, 6),
        "note": (
            f"ราคาเก่าล่าสุดในช่วง {search_lo:.2f}–{search_hi:.2f} = แท่ง {visit_ts} "
            f"(ย้อน {last_idx - visit_idx} แท่ง) · พบ PA {pa_type_found} ที่แท่ง {pa_ts} "
            f"(ย้อน {last_idx - pa_idx} แท่ง / ก่อนแท่งราคาเก่า {visit_idx - pa_idx} แท่ง) · "
            f"body={body:.5f} wick={wick_val:.5f} · โซน PA {pa_lo:.2f}–{pa_hi:.2f}"
        ),
    }


def _cond6_pa_confirmation(
    df: pd.DataFrame,
    direction: str,
    zone: dict | None = None,
    divergence_confirmed: bool | None = None,
    frac_zones_all=None,
    lookback: int = 1000,
    zone_lo: float | None = None,
    zone_hi: float | None = None,
    atr: float | None = None,
    tol_atr: float = 0.5,
) -> dict:
    """PA confirmation — เวอร์ชัน 2026-12-18 รอบ 2: ตรวจ PA ย้อนหลังตามโซนไส้
    (ราคาปิดสัญญาณต้องอยู่ในโซนไส้ของ PA เก่า ±tol; ย้อนไกลสุด lookback แท่ง)"""
    return _check_pa_confirmation_history(
        df,
        direction,
        atr=atr,
        tol_atr=tol_atr,
        lookback=lookback,
    )


def _cond6_pa_confirmation_legacy(
    df: pd.DataFrame,
    direction: str,
    zone: dict | None,
    divergence_confirmed: bool,
    frac_zones_all=None,
) -> dict:
    """(legacy — เก็บไว้อ้างอิง) PA confirmation — ตรวจ **เฉพาะแท่งปิดล่าสุด** ว่าเป็น Hammer/Inverted-Hammer/Doji
    ตามสูตรสเปก (body/shadow ratio) และเช็คว่าอยู่ในระนาบราคาของ 'โซน Fractal S/R'
    (จาก c1) ไหม — special case: ถ้าตรงกับตัว fractal price เป๊ะ ระบุ 'PA point'

    Execution Condition ตามสเปกล่าสุด: setup สมบูรณ์ก็ต่อเมื่อ zone (c1) มีจริง
    AND divergence_confirmed (c4) เป็น True มาก่อนแล้วเท่านั้น — ฟังก์ชันนี้คืน
    pass=True เฉพาะกรณีครบเงื่อนไข cascade เท่านั้น"""
    if zone is None or not divergence_confirmed:
        return {
            "pass": False,
            "note": "รอ: ยังไม่มีโซน Fractal S/R (c1) และ/หรือ RSI Divergence (c4) ยืนยันก่อนหน้า",
        }

    row = df.iloc[-1]
    o, h, lo, c = float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"])
    mid = (h + lo) / 2
    if not (zone["lo"] <= mid <= zone["hi"]):
        return {"pass": False, "note": "แท่งปิดล่าสุดไม่ได้อยู่ในโซน Fractal S/R (c1)"}

    pa_type = _classify_candle_pa(o, h, lo, c)
    if pa_type is None:
        return {"pass": False, "note": "แท่งปิดล่าสุดอยู่ในโซนแต่ไม่ใช่ Hammer/Inverted-Hammer/Doji"}

    if direction == "CALL" and pa_type == "Inverted_Hammer":
        return {"pass": False, "note": "เจอ Inverted Hammer แต่ทิศทาง CALL ต้องการ Hammer"}
    if direction == "PUT" and pa_type == "Hammer":
        return {
            "pass": False,
            "note": "เจอ Hammer แต่ทิศทาง PUT ต้องการ Inverted Hammer/Shooting Star",
        }

    is_frac_point = frac_zones_all and any(
        abs(round(mid, 2) - round(fz[0], 2)) / max(fz[0], 0.001) < 0.001 for fz in frac_zones_all
    )
    note = f"{pa_type} ในโซน Fractal S/R ({zone['lo']:.2f}–{zone['hi']:.2f}) + RSI Div ยืนยันแล้ว"
    if is_frac_point:
        note = f"PA point — {pa_type} ตรงโซน fractal เป๊ะ + RSI Div ยืนยันแล้ว"
    return {"pass": True, "note": note}


def _cond7_fractal_trend(structure: str, direction: str) -> dict:
    """Trend from fractal swing high/low"""
    if direction == "CALL" and structure == "UPTREND":
        return {"pass": True, "note": f"Fractal: {structure} — HH/HL ตามเทรนขึ้น"}
    elif direction == "PUT" and structure == "DOWNTREND":
        return {"pass": True, "note": f"Fractal: {structure} — LH/LL ตามเทรนลง"}
    return {"pass": False, "note": f"Fractal: {structure} — ไม่ตรงทิศ {direction}"}


def _cond8_grip(ema200_price: float, cfg: dict, symbol: str = "") -> dict:
    """Grip (round numbers) — EMA200 ต้องแนบระดับจำนวนเต็มแบบชัดเจนจริง

    แก้บั๊ก 2026-11-26 (audit ก่อน deploy V2): เดิม tol = ½ step เสมอ ทำให้
    dist ≤ tol ทุกครั้ง = ผ่าน ~100% (tautology — 6,752/6,758 เคส, ที่เหลือคือ
    floating-point) · ตอนนี้ tol = tolerance_frac × step ปรับได้ที่
    setup_config.json → grip.tolerance_frac (default 0.1 → ผ่านราว 20% ตามเรขาคณิต)
    """
    # กำหนด step ตามประเภทราคา
    sym = symbol.upper()
    if "XAU" in sym:
        step = 1.0  # ทอง: grip ทุก $1
    elif "JPY" in sym:
        step = 0.1
    elif sym in ("GBPUSD", "GBPJPY", "GBPAUD", "GBPNZD", "GBPCAD", "GBPCHF"):
        step = 0.01
    elif sym in ("EURJPY", "AUDJPY", "NZDJPY", "CADJPY", "CHFJPY"):
        step = 0.1
    elif sym in ("EURAUD", "EURNZD", "EURCAD", "EURCHF", "EURGBP"):
        step = 0.01
    elif sym in ("AUDCAD", "AUDCHF", "AUDNZD", "NZDCAD", "NZDCHF", "CADCHF"):
        step = 0.01
    else:
        # default: ใช้ price magnitude
        if ema200_price > 100:
            step = 1.0
        elif ema200_price > 10:
            step = 0.1
        else:
            step = 0.01

    tol = step * float((cfg.get("grip") or {}).get("tolerance_frac", 0.1))
    line = round(ema200_price / step) * step
    dist = abs(ema200_price - line)

    if dist <= tol:
        return {
            "pass": True,
            "note": f"EMA200 ({ema200_price:.2f}) แนบเลขกลม {line:.2f} (±{dist:.3f} ≤ {tol:.3f})",
        }
    return {
        "pass": False,
        "note": f"EMA200 ({ema200_price:.2f}) ห่างเลขกลม {line:.2f} (±{dist:.3f} > {tol:.3f})",
    }


def _nice_step(v: float) -> float:
    if v <= 0:
        return 1.0
    exp = math.floor(math.log10(v))
    base = v / 10**exp
    if base < 1.5:
        return 1 * 10**exp
    if base < 3.5:
        return 2 * 10**exp
    if base < 7.5:
        return 5 * 10**exp
    return 10 * 10**exp


def _cond9_bb_width(bb_width: pd.Series) -> dict:
    """BB ขยายเท่านั้นที่ pass — ตามสเปกเจ้าของ: "ถ้าบีบไปไม่หมาะ ถ้าขยายแปลว่ามีวอลุ่ม"

    แก้บั๊ก 2026-11-26 (audit ก่อน deploy V2): เดิมบีบก็ pass ("เตรียม breakout")
    ขยายก็ pass ("มีวอลุ่ม") สองสภาวะตรงข้ามกัน → ผ่าน 99.4% ไม่มีข้อมูลแยก
    · ข้อมูล local 150 เคสชี้ทิศเดียวกัน (ขยาย 39.3% / บีบ 49.3% — ยังไม่ชี้ขาด
    n เล็ก) จึงเลือกตามสเปกของเจ้าของ แล้วให้ shadow เก็บ n ใหญ่ตัดสินต่อ
    — note ยังบันทึกสภาวะจริง (ขยาย/บีบ/ทรงตัว) ทุกครั้งเหมือนเดิม
    """
    cur_w = float(bb_width.iloc[-1]) if not np.isnan(bb_width.iloc[-1]) else 0
    avg_w = float(bb_width.rolling(20).mean().iloc[-1]) if len(bb_width) >= 20 else cur_w

    if cur_w > avg_w:
        return {"pass": True, "note": f"BB ขยาย (width {cur_w:.2f}% > avg {avg_w:.2f}%) — มีวอลุ่ม"}
    if cur_w < avg_w:
        return {
            "pass": False,
            "note": f"BB บีบ (width {cur_w:.2f}% < avg {avg_w:.2f}%) — ยังไม่เหมาะ (สเปกเจ้าของ)",
        }
    return {"pass": False, "note": f"BB ทรงตัว ({cur_w:.2f}% = avg {avg_w:.2f}%)"}


def _cond10_mtf_trend(df: pd.DataFrame, direction: str, h1_closes: pd.Series | None = None) -> dict:
    """Multi-timeframe trend: M1, M15, M30, H1, H4
    ตรวจ EMA50 > EMA100 > EMA200 (หรือกลับกัน) + ราคา vs EMA200
    ต้อง ≥ 3/5 TFs ตรงทิศ

    แก้ 2026-12-02 (c10 ตาย 0/18,000 เคส): เดิม resample ทุก TF จาก buffer M1
    (~58 ชม.) ทำให้ M30/H1/H4 ไม่พอคำนวณ EMA200 เสมอ → H1 ตอนนี้ใช้ h1_closes
    (seed 1,000 ชม. จาก Deriv + เติมจาก M1 ทุก poll — ใช้แค่ชั่วโมงที่ปิดแล้ว
    ไม่ lookahead) และ H4 resample ต่อจาก h1_closes ส่วน M30 ยังรายงาน
    "ข้อมูลไม่พอ" ตามจริง (buffer M1 < 100 ชม. ที่ M30-EMA200 ต้องการ)
    """
    close = df["close"]

    def _series_from(minutes: int) -> pd.Series:
        return close.resample(f"{minutes}min", closed="left", label="left").last().dropna()

    if h1_closes is not None and len(h1_closes) > 0:
        h1 = pd.Series(h1_closes).dropna()
        h4 = h1.resample("4h", closed="left", label="left").last().dropna()
        tf_series = {
            "M1": _series_from(1),
            "M15": _series_from(15),
            "M30": _series_from(30),
            "H1": h1,
            "H4": h4,
        }
        source = "H1/H4 จาก seed 1,000 ชม."
    else:
        tf_series = {
            "M1": _series_from(1),
            "M15": _series_from(15),
            "M30": _series_from(30),
            "H1": _series_from(60),
            "H4": _series_from(240),
        }
        source = "H1/H4 จาก buffer M1 (ไม่มี seed)"

    aligned_count = 0
    tf_results = []

    for tf_name, series in tf_series.items():
        try:
            if len(series) < 200:
                tf_results.append(f"{tf_name}: ข้อมูลไม่พอ")
                continue

            e50 = float(series.ewm(span=50, adjust=False).mean().iloc[-1])
            e100 = float(series.ewm(span=100, adjust=False).mean().iloc[-1])
            e200 = float(series.ewm(span=200, adjust=False).mean().iloc[-1])
            p = float(series.iloc[-1])

            if direction == "CALL":
                aligned = (e50 > e100 > e200) and (p > e200)
            else:
                aligned = (e50 < e100 < e200) and (p < e200)

            if aligned:
                aligned_count += 1
                tf_results.append(f"{tf_name}: ✅")
            else:
                tf_results.append(f"{tf_name}: ❌")
        except Exception:
            tf_results.append(f"{tf_name}: error")

    passed = aligned_count >= 3
    return {
        "pass": passed,
        "note": f"MTF {aligned_count}/5 TFs ตรงทิศ ({', '.join(tf_results)}) · {source}",
    }


def _cond11_ema_slope(
    ema50: pd.Series, ema100: pd.Series, ema200: pd.Series, threshold: float = 0.005
) -> dict:
    """EMA Slope Classification — Linear Regression + Normalize
    EMA50 lookback=5, EMA100=10, EMA200=15, threshold T=0.005%
    Returns: Upward / Downward / Horizontal"""

    def _slope_status(series: pd.Series, lookback: int, label: str):
        vals = series.dropna().values
        if len(vals) < lookback:
            return None, f"{label}: ข้อมูลไม่พอ"
        window = vals[-lookback:]
        x = np.arange(lookback, dtype=float)
        m, _ = np.polyfit(x, window, 1)
        current_val = float(window[-1])
        if current_val == 0:
            return None, f"{label}: ค่าเป็น 0"
        norm_slope = (m / current_val) * 100.0
        if norm_slope > threshold:
            return "Upward", f"{label}: ↑ {norm_slope:+.4f}%"
        elif norm_slope < -threshold:
            return "Downward", f"{label}: ↓ {norm_slope:+.4f}%"
        else:
            return "Horizontal", f"{label}: → {norm_slope:+.4f}%"

    s50, n50 = _slope_status(ema50, 5, "EMA50")
    s100, n100 = _slope_status(ema100, 10, "EMA100")
    s200, n200 = _slope_status(ema200, 15, "EMA200")

    statuses = [s for s in [s50, s100, s200] if s is not None]
    notes = [n for n in [n50, n100, n200] if n]

    # Pass = ทั้ง 3 เส้นชี้ไปทางเดียวกัน (ไม่ใช่ Horizontal ทั้งหมด)
    if len(statuses) == 3:
        all_up = all(s == "Upward" for s in statuses)
        all_down = all(s == "Downward" for s in statuses)
        passed = all_up or all_down
    else:
        passed = False

    result_status = "Mixed"
    if len(statuses) == 3:
        if all_up:
            result_status = "ALL_UP"
        elif all_down:
            result_status = "ALL_DOWN"
        else:
            result_status = "Mixed"

    return {"pass": passed, "note": f"EMA Slope [{result_status}]: {' | '.join(notes)}"}


# ══════════════════════════════════════════════════════════════════════════════
# EMA200 TOUCH Detection
# ══════════════════════════════════════════════════════════════════════════════
def classify_ema200_touch(
    c_open: float, c_high: float, c_low: float, c_close: float, e200: float
) -> tuple[bool, str, str, str]:
    """Classifier กลาง 3 เคสการแตะ EMA200 — ใช้ร่วมกันทั้ง real-time checker
    (setup_feed._check_tick_touch) และ rulebase checklist (_ema200_touch检测)
    เพื่อให้ทั้ง 2 ระบบส่งสัญญาณด้วยหลักการเดียวกัน

    "แตะ" = เส้น EMA200 อยู่ใน range ของแท่ง (low ≤ EMA200 ≤ high) — ไม่ใช้รัศมี

    Returns: (touched, touch_case, note, direction)
      touch_case: BREAKOUT / WICK_BOUNCE / TICK_TOUCH / ""
      direction: CALL / PUT (ฝั่งของ close เทียบเส้น)
    """
    if e200 <= 0:
        return False, "", "EMA200 ไม่ถูกต้อง", ""

    # แตะจริง = เส้นอยู่ใน range แท่งเทียน
    if not (c_low <= e200 <= c_high):
        return False, "", f"แท่งไม่ได้แตะ EMA200 ({e200:.5f})", ""

    direction = "CALL" if c_close >= e200 else "PUT"
    body = abs(c_close - c_open)
    # ทะลุจริง = เปิด-ปิดอยู่คนละฝั่งของเส้น
    crossed = (c_open - e200) * (c_close - e200) < 0

    # เคส 3: BREAKOUT — เปิด-ปิดคนละฝั่งเส้น + dist(เส้น→close) ≥ ½ body
    if crossed and body > 0 and abs(c_close - e200) >= 0.5 * body:
        return (
            True,
            "BREAKOUT",
            (
                f"ปิดทะลุ EMA200 ({e200:.5f}) dist(เส้น→close)={abs(c_close - e200):.5f} "
                f"≥ ½body({0.5 * body:.5f})"
            ),
            direction,
        )

    # เคส 2: WICK_BOUNCE — wick แตะเส้น ปิดกลับ dist(wick→close) ≥ ½ body
    wick_to_close = (c_close - c_low) if c_close >= e200 else (c_high - c_close)
    if body > 0 and wick_to_close >= 0.5 * body:
        return (
            True,
            "WICK_BOUNCE",
            (
                f"wick แตะ EMA200 ({e200:.5f}) เด้ง dist(wick→close)={wick_to_close:.5f} "
                f"≥ ½body({0.5 * body:.5f})"
            ),
            direction,
        )

    # เคส 1: TICK_TOUCH — แตะแล้วส่งเลย
    return True, "TICK_TOUCH", f"ราคาแตะ EMA200 ({e200:.5f}) real-time", direction


def _ema200_touch检测(
    df: pd.DataFrame, ema200: pd.Series, lookback: int = 20
) -> tuple[bool, str, str]:
    """ตรวจว่าแท่งล่าสุด (k=0) แตะ EMA200 หรือไม่ — ใช้ classify_ema200_touch กลาง
    Returns: (touched, note, touch_case)
    touch_case: BREAKOUT / WICK_BOUNCE / TICK_TOUCH / ""
    """
    n = len(df)
    idx = n - 1
    if idx < 0:
        return False, "ไม่มีข้อมูล", ""

    row = df.iloc[idx]
    e_at_bar = float(ema200.iloc[idx]) if idx < len(ema200) else float(ema200.iloc[-1])
    touched, case, note, _dir = classify_ema200_touch(
        float(row["open"]),
        float(row["high"]),
        float(row["low"]),
        float(row["close"]),
        e_at_bar,
    )
    return touched, note, case


# ══════════════════════════════════════════════════════════════════════════════
# MAIN SCORING FUNCTION
# ══════════════════════════════════════════════════════════════════════════════
def _eval_v2_gates(
    cfg: dict,
    symbol: str,
    direction: str,
    h1_trend: str | None,
    adx_val: float,
    touch_case: str,
    cond: dict,
) -> tuple[bool, list[str], bool]:
    """เกต V2 สำหรับ Importance-1 (แตะ EMA200) — ตามแผน docs/plan_setup_v2_gates.md

    หลักฐานจากงานวิจัย 6,758 เคส: แตะ EMA200 เปล่า ๆ ไม่มีสัญญาณ (WR 49%) —
    ตัวแยกกำไรคือ ทิศตรงเทรน H1-EMA200 (gap 0.23R) + ADX≥20 + เคส WICK_BOUNCE
    คืน (ผ่านทุกเกต?, เหตุผลที่ไม่ผ่าน, โหมด shadow?) —
    enabled=false → (True, [], False) = พฤติกรรมเดิมสมบูรณ์
    shadow = เก็บสถิติอย่างเดียว (ไม่บล็อก FIRE) ใช้เมื่อ cfg shadow=true
    หรือ symbol ไม่อยู่ใน live_symbols (P2 เปิด enforce ทีละ symbol)
    """
    g = cfg.get("v2_gates") or {}
    if not g.get("enabled"):
        return True, [], False

    reasons: list[str] = []

    if g.get("h1_trend_required", True):
        want = "UP" if direction == "CALL" else "DOWN"
        if h1_trend != want:
            reasons.append(f"h1_trend={h1_trend or 'N/A'} (ต้องการ {want})")

    if adx_val < float(g.get("min_adx", 20)):
        reasons.append(f"adx={adx_val:.1f} (ต้องการ >={g.get('min_adx', 20)})")

    allowed = g.get("allowed_touch_cases", ["WICK_BOUNCE"])
    if touch_case not in allowed:
        reasons.append(f"touch_case={touch_case or 'N/A'} (อนุญาต {', '.join(allowed)})")

    for cname in g.get("avoid_conditions", ["c3_rsi_ob_os"]):
        if cond.get(cname, {}).get("pass"):
            reasons.append(f"{cname} pass (เกตกัน)")

    live_symbols = g.get("live_symbols", ["frxXAUUSD"])
    shadow = bool(g.get("shadow", True)) or (symbol not in live_symbols)
    return (not reasons), reasons, shadow


def score_setup(
    df: pd.DataFrame,
    timeframe: str = "M5",
    target_hold_minutes: int = 30,
    symbol: str = "",
    h1_trend: str | None = None,
    direction_override: str | None = None,
    h1_closes: pd.Series | None = None,
    breakout_confirmation: str | None = None,
    sr_zone_history: list[dict] | None = None,
) -> SetupResult:
    cfg = load_config() or {}
    max_score = 11

    if len(df) < 210:
        return SetupResult(
            timeframe=timeframe,
            target_hold_minutes=target_hold_minutes,
            max_score=max_score,
            details={
                "Data": {
                    "ok": False,
                    "frac": 0.0,
                    "note": f"แท่งไม่พอ (ต้องการ >= 210 สำหรับ EMA200, ได้ {len(df)})",
                    "weight": 0,
                }
            },
        )

    close, high, low = df["close"], df["high"], df["low"]
    ema50 = _calc_ema(close, 50)
    ema100 = _calc_ema(close, 100)
    ema200 = _calc_ema(close, 200)
    rsi = _calc_rsi(close, 14)
    bb_mid, bb_up, bb_lo, bb_width = _calc_bollinger_bands(close)
    adx = _calc_adx(high, low, close, 14)
    atr = _calc_atr(high, low, close, 14)

    # Fractal_Period = 5 (2 left + 1 + 2 right) → ใช้กับโซน S/R (c1) และ PA (c6)
    frac5_left = int(cfg.get("fractal5", {}).get("left", 2))
    frac5_right = int(cfg.get("fractal5", {}).get("right", 2))
    piv_h5, piv_l5 = _find_fractals(high, low, left=frac5_left, right=frac5_right)

    # Fractal_Significant_Period = 15 (7 left + 1 + 7 right) → ใช้เป็นจุดอ้างอิง
    # RSI Divergence (c4) และโครงสร้างเทรนด์ fractal (c7)
    frac_left = int(cfg.get("fractal", {}).get("left", 7))
    frac_right = int(cfg.get("fractal", {}).get("right", 7))
    piv_h, piv_l = _find_fractals(high, low, left=frac_left, right=frac_right)
    structure = _fractal_structure(piv_h, piv_l)

    last_close = float(close.iloc[-1])
    e50, e100, e200 = float(ema50.iloc[-1]), float(ema100.iloc[-1]), float(ema200.iloc[-1])
    adx_val = float(adx.iloc[-1]) if not np.isnan(adx.iloc[-1]) else 0.0
    atr_val = float(atr.iloc[-1]) if not np.isnan(atr.iloc[-1]) else 0.0
    rsi_val = float(rsi.iloc[-1])
    cur_idx = len(df) - 1

    # ── CHECK EMA200 TOUCH FIRST (Importance 1 ต้องทำงานแม้ EMA ไม่เรียง) ──
    dist200 = abs(last_close - e200) / e200 * 100.0
    touched, touch_note, touch_case = _ema200_touch检测(df, ema200)
    near_ema200 = dist200 <= float(cfg.get("ema200_near_tol_pct", 0.20)) or touched
    bar_last = df.iloc[-1]
    o_last, h_last, l_last, c_last = (
        float(bar_last["open"]),
        float(bar_last["high"]),
        float(bar_last["low"]),
        float(bar_last["close"]),
    )
    fast_call_rule = _breakout_fast_call_rule(o_last, h_last, l_last, c_last, e200)
    # กติกา 2026-12-18: เปิด/ปิดคนละฝั่ง EMA200 = BREAKOUT เสมอ
    # (ยกเว้น research path TICK ที่คง classification เดิมไว้)
    crossed_ema200 = (o_last > e200 > c_last) or (o_last < e200 < c_last)
    if crossed_ema200 and timeframe != "TICK":
        touch_case = "BREAKOUT"
        touched = True
    importance1 = touched or bool(breakout_confirmation)

    # ── Determine trend direction from EMA order ──
    trend_align_up = e50 > e100 > e200
    trend_align_down = e50 < e100 < e200

    if direction_override in ("CALL", "PUT"):
        # research path (tick_touch) / breakout watch confirmation: บังคับทิศ
        direction = direction_override
        if breakout_confirmation:
            bias = f"BREAKOUT_CONFIRM_{breakout_confirmation}"
        else:
            bias = "EMA200_BOUNCE_UP" if direction == "CALL" else "EMA200_BOUNCE_DOWN"
    elif fast_call_rule:
        # กติกาเจ้าของ: BREAKOUT ลงที่เข้าเงื่อนไข 2A/2B → CALL ทันที
        direction, bias = "CALL", "BREAKOUT_FAST_CALL"
    elif trend_align_up:
        direction, bias = "CALL", "BULLISH_TREND"
    elif trend_align_down:
        direction, bias = "PUT", "BEARISH_TREND"
    else:
        direction, bias = "", ""

    # Importance 1 แตะ EMA200 → infer direction จากตำแหน่งราคา vs EMA200
    if importance1 and not direction:
        if last_close >= e200:
            direction, bias = "CALL", "EMA200_BOUNCE_UP"
        else:
            direction, bias = "PUT", "EMA200_BOUNCE_DOWN"

    # No clear trend and no EMA200 touch → NONE
    if not direction:
        return SetupResult(
            timeframe=timeframe,
            target_hold_minutes=target_hold_minutes,
            score=0.0,
            max_score=max_score,
            tier="NONE",
            direction="",
            bias="",
            entry_trigger=False,
            ema200_price=e200,
            dist200_pct=round(dist200, 4),
            near_ema200=False,
            touched_ema200=False,
            entry_trigger_note="EMA ไม่เรียงตามเทรน — รอเทรนชัดเจน",
            details={"ema_trend": {"ok": False, "frac": 0.0, "weight": 1, "note": "EMA ไม่เรียง"}},
        )

    # ════════════════════════════════════════════════════════════════════════
    # CHECK EMA100 CROSS
    # ════════════════════════════════════════════════════════════════════════
    _ema100_tol = float(cfg.get("ema100_tol_pct", 0.02))
    if direction == "CALL":
        crossed_ema100 = e200 * 0.999 <= last_close <= e100 * (1 + _ema100_tol / 100)
    else:
        # ต้องอยู่ระหว่าง EMA200 (ล่าง) กับ EMA100 (บน) = pullback จริง
        crossed_ema100 = e100 * (1 - _ema100_tol / 100) <= last_close <= e200 * 1.001

    # ════════════════════════════════════════════════════════════════════════
    # EVALUATE ALL 10 CONDITIONS
    # ════════════════════════════════════════════════════════════════════════
    cfg_div = cfg.get("rsi_divergence", {})
    above_ema200 = last_close > e200

    cond = {}
    cond["c1_fractal_sr"] = _cond1_fractal_sr(
        df,
        piv_h5,
        piv_l5,
        direction,
        atr_val=atr_val,
        atr_multiplier=float(cfg.get("fractal_zone", {}).get("atr_multiplier", 0.5)),
    )
    cond["c2_bb_break"] = _cond2_bb_break(df, bb_up, bb_lo, direction)
    cond["c3_rsi_ob_os"] = _cond3_rsi_ob_os(rsi_val, direction)
    cond["c4_rsi_div"] = _cond4_rsi_divergence(
        rsi,
        piv_h,
        piv_l,
        above_ema200,
        last_close,
        cur_idx,
        rsi_ob=float(cfg_div.get("ob", 70.0)),
        rsi_os=float(cfg_div.get("os", 30.0)),
        diff_threshold=float(cfg_div.get("diff_threshold", 3.0)),
        lookback=int(cfg_div.get("lookback", 100)),
    )
    cond["c5_adx"] = _cond5_adx(adx_val)
    _frac_zones_all = [(p, "H") for _, p in piv_h5] + [(p, "L") for _, p in piv_l5]
    cond["c6_pa"] = _cond6_pa_confirmation(
        df,
        direction,
        atr=atr_val,
        tol_atr=float(cfg.get("pa_zone_tol_atr", 0.5)),
        lookback=int(cfg.get("pa_history_max_bars", 1000) or 1000),
    )
    cond["c7_fractal_trend"] = _cond7_fractal_trend(structure, direction)
    cond["c8_grip"] = _cond8_grip(e200, cfg, symbol)
    cond["c9_bb_width"] = _cond9_bb_width(bb_width)
    cond["c10_mtf"] = _cond10_mtf_trend(df, direction, h1_closes=h1_closes)
    cond["c11_ema_slope"] = _cond11_ema_slope(ema50, ema100, ema200)

    passed_count = sum(1 for c in cond.values() if c["pass"])

    # V2 gates (docs/plan_setup_v2_gates.md) — ค่าเริ่ม = พฤติกรรมเดิม (เกตไม่เปิด)
    v2_pass, v2_reasons, v2_shadow = True, [], False

    # ════════════════════════════════════════════════════════════════════════
    # TIER DETERMINATION
    # ════════════════════════════════════════════════════════════════════════

    if importance1:
        # ═══ IMPORTANCE 1: แตะ EMA200 — มีกติกา BREAKOUT (2026-12-18) ═══
        importance = 1
        tier = "FIRE"
        entry_trigger = True
        passed_names = [k for k, v in cond.items() if v["pass"]]
        touch_labels = {
            "TICK_TOUCH": "⏱ ราคาแตะ EMA200 real-time",
            "WICK_BOUNCE": "📉 Wick แตะเส้นแล้วเด้ง (≥½ body)",
            "BREAKOUT": "💥 ปิดทะลุ EMA200 (≥½ body)",
            "WICK_TOUCH": "📉 Wick แตะ EMA200 (แท่งปิดห่าง)",
            "CLOSE_TOUCH": "📍 ปิดตรง EMA200",
        }
        touch_txt = touch_labels.get(touch_case, touch_note)
        note_parts = [
            f"🚨 IMPORTANCE 1 [{touch_case}]",
            f"{touch_txt} | EMA200 = {e200:.2f}",
            f"ผ่าน {passed_count}/11: {', '.join(passed_names) or 'none'}",
            f"เข้า {direction} | กรุณาสังเกตว่าเข้าจุดไหน winrate ดีสุด",
        ]

        if breakout_confirmation:
            # ยืนยันจาก breakout watch (true/fake) — ต้องยิงตามทิศที่กำหนด
            note_parts.insert(
                0,
                f"✅ BREAKOUT CONFIRMED [{breakout_confirmation}] → {direction}",
            )
        elif fast_call_rule:
            # กติกาเจ้าของ 2A/2B: BREAKOUT ลงที่เข้าเงื่อนไข → CALL ได้ทันที
            note_parts.insert(
                0,
                f"⚡ BREAKOUT FAST CALL [{fast_call_rule}] → CALL ทันที (ปิดใต้ EMA200)",
            )
        elif touch_case == "BREAKOUT":
            # แท่งเบรกปกติ: ห้าม FIRE ทันที — รอเฝ้า 15 แท่ง (true/fake)
            tier = "WATCH"
            entry_trigger = False
            note_parts.insert(
                0,
                "⏳ BREAKOUT — รอเฝ้า 15 แท่งถัดไป (true = retest reject / fake = ปิดกลับฝั่งเดิม)",
            )

        # ── V2 GATES — เกต Importance-1 ตามหลักฐานงานวิจัย (แผน setup v2) ──
        v2_pass, v2_reasons, v2_shadow = _eval_v2_gates(
            cfg,
            symbol,
            direction,
            h1_trend,
            adx_val,
            touch_case,
            cond,
        )
        if v2_shadow:
            v2_state = "PASS" if v2_pass else f"FAIL ({', '.join(v2_reasons)})"
            note_parts.append(f"[v2 SHADOW: {v2_state}]")
        elif not v2_pass and not breakout_confirmation:
            # enforce (P2) — ไม่ผ่านเกต → ไม่ FIRE
            tier = "WATCH"
            entry_trigger = False
            note_parts.insert(0, f"⏸ V2 GATE ไม่ผ่าน: {', '.join(v2_reasons)}")

    elif crossed_ema100:
        # ═══ IMPORTANCE 2: EMA100 CROSSED → WAIT FOR 7/10 ═══
        importance = 2
        if passed_count >= 7:
            tier = "FIRE"
            entry_trigger = True
            note_parts = [
                f"⏳ IMPORTANCE 2 — ทะลุ EMA100 แล้ว + ผ่าน {passed_count}/11 เงื่อนไข",
                f"EMA100 = {e100:.2f} | EMA200 = {e200:.2f}",
                f"เข้า {direction} ตามเทรน {bias}",
            ]
        else:
            tier = "WATCH"
            entry_trigger = False
            note_parts = [
                f"⏳ IMPORTANCE 2 — ทะลุ EMA100 แล้ว แต่ผ่านแค่ {passed_count}/11 (ต้อง >=7)",
                "รอ confirm เพิ่ม",
            ]
    else:
        # ห่าง EMA200 + ยังไม่ทะลุ EMA100 → NONE
        importance = 0
        tier = "NONE"
        entry_trigger = False
        note_parts = [
            f"❌ ราคา {last_close:.2f} ห่าง EMA200 {e200:.2f} ({dist200:.2f}%)",
            "และยังไม่ทะลุ EMA100 — ยังไม่เข้าเงื่อนไขใด",
        ]

    # Build details for DB storage
    details = {}
    for name, c in cond.items():
        details[name] = {
            "ok": c["pass"],
            "frac": 1.0 if c["pass"] else 0.0,
            "weight": 1,
            "note": c["note"],
        }

    score_breakdown = {name: (1.0 if c["pass"] else 0.0) for name, c in cond.items()}

    # V2 research log (additive) — แนบท้ายหลัง details/score_breakdown คำนวณแล้ว
    # คีย์ขึ้นต้น "_" จึงไม่เพิ่ม passed_count/score — ไหลไป setup_scores
    # และ tick_touch_log (research) อัตโนมัติผ่าน conditions_log เฉพาะเมื่อเปิดเกต
    if importance1 and (cfg.get("v2_gates") or {}).get("enabled"):
        cond["_v2_gate"] = {
            "pass": v2_pass,
            "reasons": v2_reasons,
            "shadow": v2_shadow,
        }
        cond["_h1_trend"] = h1_trend or ""

    # 2026-12-18 breakout metadata (คีย์ "_" — หลังคำนวณ details/score แล้ว)
    if breakout_confirmation:
        cond["_breakout_status"] = breakout_confirmation
        cond["_breakout_confirmation"] = breakout_confirmation
    elif importance1 and touch_case == "BREAKOUT":
        if fast_call_rule:
            cond["_breakout_status"] = "FAST_CALL"
            cond["_breakout_fast_call_rule"] = fast_call_rule
        else:
            cond["_breakout_status"] = "WAIT_WATCH"
            cond["_breakout_side"] = "DOWN" if last_close < e200 else "UP"

    # c12_sr_zone (research checklist ข้อ 12 — วัดผลก่อนยังไม่ถ่วงคะแนน)
    # ผ่านเมื่อโซนของแท่งสัญญาณทับ/ใกล้กับ S/R zone ที่เคยบันทึกจาก PA ในอดีต
    if sr_zone_history is not None:
        zlo, zhi = _sr_zone_for_bar(bar_last, direction)
        tol12 = abs(float(atr_val)) * float(cfg.get("pa_zone_tol_atr", 0.5))
        matched = None
        for z in sr_zone_history or []:
            try:
                zl = float(z.get("zone_low"))
                zh = float(z.get("zone_high"))
            except Exception:
                continue
            if zl <= zhi + tol12 and zh >= zlo - tol12:
                matched = z
                break
        if matched is not None:
            cond["c12_sr_zone"] = {
                "pass": True,
                "note": (
                    f"ทับโซน S/R ที่เคย log ไว้ {float(matched['zone_low']):.2f}–"
                    f"{float(matched['zone_high']):.2f} (PA {matched.get('pa_type') or '-'} "
                    f"@ {matched.get('signal_time') or matched.get('pa_bar_time') or '-'}) | "
                    f"โซนสัญญาณ {zlo:.2f}–{zhi:.2f}"
                ),
                "zone_low": round(zlo, 6),
                "zone_high": round(zhi, 6),
                "matched_signal_id": matched.get("signal_id"),
            }
        else:
            cond["c12_sr_zone"] = {
                "pass": False,
                "note": (
                    f"ไม่พบ S/R zone ที่เคย log ไว้ทับโซน {zlo:.2f}–{zhi:.2f} "
                    f"(±{tol12:.2f}; ประวัติ {len(sr_zone_history or [])} โซน)"
                ),
                "zone_low": round(zlo, 6),
                "zone_high": round(zhi, 6),
            }

    return SetupResult(
        timeframe=timeframe,
        target_hold_minutes=target_hold_minutes,
        score=float(passed_count),
        max_score=max_score,
        tier=tier,
        direction=direction,
        bias=bias,
        entry_trigger=entry_trigger,
        entry_trigger_note=" | ".join(note_parts),
        details=details,
        grip_hits=["Grip"] if cond["c8_grip"]["pass"] else [],
        score_breakdown=score_breakdown,
        model_prob=None,
        ema200_price=e200,
        dist200_pct=round(dist200, 4),
        near_ema200=near_ema200,
        touched_ema200=touched,
        crossed_ema100=crossed_ema100,
        importance=importance,
        conditions_passed=passed_count,
        conditions_total=11,
        conditions_log=cond,
        touch_case=("BREAKOUT" if breakout_confirmation else (touch_case or ""))
        if importance1
        else "",
    )
