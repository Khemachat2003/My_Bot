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
    entry_pattern: str = ""  # ชื่อรูปแบบการเข้า เช่น FAST_CALL_2A_OPEN_GT_2X_CLOSE / WICK_BOUNCE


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


def _pa_zone_overlaps(row: pd.Series, zone_lo: float, zone_hi: float) -> bool:
    """นิยามเจ้าของ: แท่งอยู่ในโซนเดียวกับแท่งสัญญาณ = ช่วง high–low ทับซ้อนกับโซน"""
    return float(row["low"]) <= zone_hi and float(row["high"]) >= zone_lo


def _pa_wick_ok(row: pd.Series, direction: str) -> bool:
    """PA ฝั่ง SELL ต้องไส้บน > body / ฝั่ง BUY ต้องไส้ล่าง > body"""
    o = float(row["open"])
    h = float(row["high"])
    lo = float(row["low"])
    c = float(row["close"])
    body = abs(c - o)
    if str(direction or "").upper() == "PUT":
        return (h - max(o, c)) > body
    return (min(o, c) - lo) > body


def _pa_type_for_side(row: pd.Series, direction: str) -> str:
    """ชนิด PA สำหรับแสดงผล — ใช้ classifier เดิมก่อน ถ้าไม่เข้าให้ fallback ตามฝั่ง"""
    pa_t = _classify_rejection_pa(
        float(row["open"]),
        float(row["high"]),
        float(row["low"]),
        float(row["close"]),
    )
    allowed = (
        {"Inverted_Hammer", "UpperWick_Rejection"}
        if str(direction or "").upper() == "PUT"
        else {"Hammer", "LowerWick_Rejection"}
    )
    if pa_t in allowed:
        return pa_t
    return "UpperWick_Rejection" if str(direction or "").upper() == "PUT" else "LowerWick_Rejection"


def _check_pa_confirmation_history(
    df: pd.DataFrame,
    direction: str,
    zone_lo: float | None = None,
    zone_hi: float | None = None,
    atr: float | None = None,
    tol_atr: float = 0.5,
    lookback: int | None = None,
) -> dict:
    """c6_pa — กติกาเจ้าของ 2026-12-21 (PA 2 ประเภท, ประเภทละ 1 ตัวแรกที่สุดเท่านั้น)

    SELL (PUT) โซน = ไส้บน (green: close..high / red: open..high)
    BUY (CALL) โซน = ไส้ล่าง (green: low..open / red: low..close)
    PA shape: SELL ไส้บน > body · BUY ไส้ล่าง > body

    ประเภท A (Near PA): สแกนย้อนจากแท่งติดกับ signal ถึงแท่งที่ 15 ก่อน signal
      เจอแท่งแรกที่ high-low ทับโซน + เป็น PA → เก็บทันที 1 ตัว แล้วหยุด
    ประเภท B (Historical PA): เริ่มที่แท่งที่ 16 ก่อน signal ย้อนไปจนหมดข้อมูล
      หาแท่งแรกที่ high-low ทับโซนก่อน → ตรวจเฉพาะแท่งนั้น + แท่งก่อนหน้าได้อีก ≤3 แท่ง
      (ต้องอยู่ในโซน) ผ่านต้องมี PA shape และพิสูจน์ 30 นาที (close แท่งที่ +6
      CALL: close > open(PA) / PUT: close < open(PA)) → เจอตัวแรกที่ผ่านเก็บทันที 1 ตัว
    """
    direction_u = str(direction or "").upper()
    if direction_u not in ("CALL", "PUT"):
        return {
            "pass": False,
            "has_a": False,
            "has_b": False,
            "pa_a": {"pass": False, "found": False, "pa_kind": "A", "note": "ทิศทางไม่รองรับ"},
            "pa_b": {"pass": False, "found": False, "pa_kind": "B", "note": "ทิศทางไม่รองรับ"},
            "note": "ไม่มีข้อมูลให้ตรวจ PA (ทิศทางไม่รองรับ)",
        }
    if df is None or df.empty or len(df) < 2:
        return {
            "pass": False,
            "has_a": False,
            "has_b": False,
            "pa_a": {"pass": False, "found": False, "pa_kind": "A", "note": "PA A: ไม่มีข้อมูล"},
            "pa_b": {"pass": False, "found": False, "pa_kind": "B", "note": "PA B: ไม่มีข้อมูล"},
            "note": "ไม่มีข้อมูลให้ตรวจ PA",
        }

    last_idx = len(df) - 1
    last_row = df.iloc[-1]
    last_close = float(last_row["close"])
    sig_lo, sig_hi = _sr_zone_for_bar(last_row, direction_u)
    base_zone = {
        "sr_zone_low": round(sig_lo, 6),
        "sr_zone_high": round(sig_hi, 6),
    }

    def _make_pa_record(kind: str, idx: int) -> dict:
        row = df.iloc[idx]
        o = float(row["open"])
        h = float(row["high"])
        lo = float(row["low"])
        c = float(row["close"])
        body = abs(c - o)
        lower = min(o, c) - lo
        upper = h - max(o, c)
        pa_lo, pa_hi = _sr_zone_for_bar(row, direction_u)
        rec = {
            "pass": True,
            "found": True,
            "pa_kind": kind,
            "pa_type": _pa_type_for_side(row, direction_u),
            "pa_bar": str(df.index[idx]),
            "pa_bars_back": int(last_idx - idx),
            "pa_open": round(o, 6),
            "pa_high": round(h, 6),
            "pa_low": round(lo, 6),
            "pa_close": round(c, 6),
            "pa_body": round(body, 6),
            "pa_wick": round(upper if direction_u == "PUT" else lower, 6),
            "pa_zone_low": round(pa_lo, 6),
            "pa_zone_high": round(pa_hi, 6),
            **base_zone,
        }
        if kind == "B":
            proof_idx = idx + 6
            proof_close = float(df.iloc[proof_idx]["close"]) if proof_idx <= last_idx else None
            if direction_u == "PUT":
                proof_pass = proof_close is not None and proof_close < o
                proof_rule = "close < PA open"
            else:
                proof_pass = proof_close is not None and proof_close > o
                proof_rule = "close > PA open"
            rec.update(
                {
                    "pa_proof_bar": str(df.index[proof_idx]) if proof_idx <= last_idx else None,
                    "pa_proof_close": round(proof_close, 6) if proof_close is not None else None,
                    "pa_proof_ref_open": round(o, 6),
                    "pa_proof_pass": bool(proof_pass),
                    "pa_proof_rule": proof_rule,
                }
            )
        return rec

    # ── ประเภท A: ภายใน 15 แท่งก่อน signal (ใกล้สุดก่อน) เจอตัวแรกแล้วหยุด ──
    a_scanned = 0
    a_idx = None
    a_floor = max(0, last_idx - 15)
    for i in range(last_idx - 1, a_floor - 1, -1):
        a_scanned += 1
        row_i = df.iloc[i]
        if _pa_zone_overlaps(row_i, sig_lo, sig_hi) and _pa_wick_ok(row_i, direction_u):
            a_idx = i
            break
    if a_idx is not None:
        pa_a = _make_pa_record("A", a_idx)
        pa_a["pa_window_bars"] = 15
        pa_a["note"] = (
            f"PA A (ใกล้ ≤15 แท่ง): {pa_a['pa_type']} แท่ง {pa_a['pa_bar']} "
            f"(ย้อน {pa_a['pa_bars_back']} แท่ง)"
        )
    else:
        pa_a = {
            "pass": False,
            "found": False,
            "pa_kind": "A",
            "pa_window_bars": 15,
            "pa_bars_scanned": a_scanned,
            **base_zone,
            "note": f"PA A: ไม่พบใน 15 แท่งก่อนแท่งสัญญาณ (ตรวจ {a_scanned} แท่ง)",
        }

    # ── ประเภท B: เริ่มแท่งที่ 16 ก่อน signal ย้อนจนหมดข้อมูล ──
    if lookback is not None and int(lookback) > 0:
        min_idx = max(0, last_idx - int(lookback))
        b_cap_note = f" (จำกัด {int(lookback)} แท่ง)"
    else:
        min_idx = 0
        b_cap_note = ""
    b_floor = last_idx - 16
    if b_floor < 0:
        pa_b = {
            "pass": False,
            "found": False,
            "pa_kind": "B",
            **base_zone,
            "note": "PA B: ไม่พบ — ข้อมูลหมด (มีแท่งก่อนแท่งสัญญาณน้อยกว่า 16 แท่ง)",
        }
    else:
        touch_idx = None
        for i in range(b_floor, min_idx - 1, -1):
            if _pa_zone_overlaps(df.iloc[i], sig_lo, sig_hi):
                touch_idx = i
                break
        if touch_idx is None:
            pa_b = {
                "pass": False,
                "found": False,
                "pa_kind": "B",
                "pa_bars_scanned": b_floor - min_idx + 1,
                **base_zone,
                "note": (
                    "PA B: ไม่พบ — ไม่พบแท่งที่แตะโซนก่อนหน้า"
                    + (" (ข้อมูลหมด)" if min_idx == 0 else b_cap_note)
                ),
            }
        else:
            attempts: list[dict] = []
            b_rec = None
            for offset in range(0, 4):
                idx = touch_idx - offset
                if idx < min_idx:
                    break
                row_i = df.iloc[idx]
                relation = "first_touch" if offset == 0 else f"older_{offset}"
                info = {
                    "pa_bar": str(df.index[idx]),
                    "pa_bars_back": int(last_idx - idx),
                    "pa_relation": relation,
                    "pa_open": round(float(row_i["open"]), 6),
                    "pa_high": round(float(row_i["high"]), 6),
                    "pa_low": round(float(row_i["low"]), 6),
                    "pa_close": round(float(row_i["close"]), 6),
                }
                if not _pa_zone_overlaps(row_i, sig_lo, sig_hi):
                    attempts.append({**info, "in_zone": False, "reason": "outside_zone"})
                    continue
                if not _pa_wick_ok(row_i, direction_u):
                    attempts.append(
                        {
                            **info,
                            "in_zone": True,
                            "pa_shape": False,
                            "reason": "wick<=body",
                        }
                    )
                    continue
                rec = _make_pa_record("B", idx)
                if not rec["pa_proof_pass"]:
                    attempts.append(
                        {
                            **info,
                            "in_zone": True,
                            "pa_shape": True,
                            "pa_shape_pass": True,
                            "pa_proof_bar": rec.get("pa_proof_bar"),
                            "pa_proof_close": rec.get("pa_proof_close"),
                            "pa_proof_ref_open": rec.get("pa_proof_ref_open"),
                            "pa_proof_pass": False,
                            "reason": "30m_proof_fail",
                        }
                    )
                    continue
                rec["pa_relation"] = relation
                rec["pa_touch_bar"] = str(df.index[touch_idx])
                rec["pa_touch_bars_back"] = int(last_idx - touch_idx)
                rec["pa_touch_offset"] = int(offset)
                rec["note"] = (
                    f"PA B (ย้อนหลัง): {rec['pa_type']} แท่ง {rec['pa_bar']} "
                    f"(ย้อน {rec['pa_bars_back']} แท่ง, "
                    f"{'แท่งแรกที่แตะโซน' if offset == 0 else f'ย้อนเพิ่ม {offset} แท่ง'}) · "
                    f"พิสูจน์ 30 นาที: ปิด {rec['pa_proof_close']:.5f} "
                    f"{'<' if direction_u == 'PUT' else '>'} open {rec['pa_proof_ref_open']:.5f} ผ่าน"
                )
                b_rec = rec
                break
            if b_rec is not None:
                pa_b = b_rec
            else:
                pa_b = {
                    "pass": False,
                    "found": False,
                    "pa_kind": "B",
                    "pa_touch_bar": str(df.index[touch_idx]),
                    "pa_touch_bars_back": int(last_idx - touch_idx),
                    "attempts": attempts,
                    **base_zone,
                    "note": (
                        f"PA B: ไม่พบ — แท่งแรกที่แตะโซน {df.index[touch_idx]} "
                        "และย้อนเพิ่ม ≤3 แท่งไม่ผ่านเงื่อนไข"
                    ),
                }

    passed = bool(pa_a.get("pass") or pa_b.get("pass"))
    return {
        "pass": passed,
        "has_a": bool(pa_a.get("pass")),
        "has_b": bool(pa_b.get("pass")),
        "pa_a": pa_a,
        "pa_b": pa_b,
        "sr_zone_low": round(sig_lo, 6),
        "sr_zone_high": round(sig_hi, 6),
        "signal_close": round(last_close, 6),
        "signal_high": round(float(last_row["high"]), 6),
        "signal_low": round(float(last_row["low"]), 6),
        "note": f"{pa_a.get('note', '')} · {pa_b.get('note', '')}",
    }


def derive_entry_pattern(conditions_log: dict | None, importance: int | None = None) -> str:
    """ชื่อรูปแบบการเข้าออเดอร์ (metadata สำหรับเก็บสถิติ/วิเคราะห์น้ำหนักเช็คลิสต์แยกตามรูปแบบ)

    - FAST_CALL_2A_OPEN_GT_2X_CLOSE : fast-call 2A
    - FAST_CALL_2B_LOWER_WICK_GT_BODY : fast-call 2B
    - BREAKOUT_TRUE_RETEST : breakout watch ยืนยัน true break (retest reject)
    - BREAKOUT_FAKE_RECLAIM : breakout watch ยืนยัน fake break (ปิดกลับฝั่งเดิม)
    - WICK_BOUNCE / WICK_TOUCH / CLOSE_TOUCH / TICK_TOUCH : Importance-1 แตะ EMA200
    - EMA100_CROSS : Importance-2 ทะลุ EMA100
    """
    log = conditions_log or {}
    rule = str(log.get("_breakout_fast_call_rule") or "")
    if rule == "CALL_OPEN_GT_2X_CLOSE":
        return "FAST_CALL_2A_OPEN_GT_2X_CLOSE"
    if rule == "CALL_LOWER_WICK_GT_BODY":
        return "FAST_CALL_2B_LOWER_WICK_GT_BODY"
    if rule:
        return f"FAST_CALL_{rule}"
    conf = str(log.get("_breakout_confirmation") or log.get("_breakout_status") or "")
    if conf == "TRUE_BREAKOUT_RETEST":
        return "BREAKOUT_TRUE_RETEST"
    if conf == "FAKE_BREAKOUT_RECLAIM":
        return "BREAKOUT_FAKE_RECLAIM"
    if conf == "FAST_CALL":
        return "FAST_CALL"
    touch = str(log.get("_touch_case") or "")
    if touch in ("WICK_BOUNCE", "WICK_TOUCH", "CLOSE_TOUCH", "TICK_TOUCH"):
        return touch
    if touch == "BREAKOUT":
        return "BREAKOUT"
    if importance == 2:
        return "EMA100_CROSS"
    return ""


def pa_passed_items(res: dict | None) -> list[dict]:
    """คืนรายการ PA ที่ผ่าน (แยก A/B ชัดเจน) — รองรับ log แบบ flat เดิมด้วย"""
    if not isinstance(res, dict):
        return []
    items: list[dict] = []
    for key, kind in (("pa_a", "A"), ("pa_b", "B")):
        it = res.get(key)
        if isinstance(it, dict) and it.get("pass"):
            out = dict(it)
            out.setdefault("pa_kind", kind)
            items.append(out)
    if items:
        return items
    if res.get("pass") and res.get("pa_bar"):
        out = dict(res)
        out.setdefault("pa_kind", res.get("pa_kind") or "PA")
        return [out]
    return []


def _cond6_pa_confirmation(
    df: pd.DataFrame,
    direction: str,
    zone: dict | None = None,
    divergence_confirmed: bool | None = None,
    frac_zones_all=None,
    lookback: int | None = None,
    zone_lo: float | None = None,
    zone_hi: float | None = None,
    atr: float | None = None,
    tol_atr: float = 0.5,
) -> dict:
    """PA confirmation — กติกา 2026-12-21: แยก PA ประเภท A (ใกล้ ≤15 แท่ง)
    และประเภท B (ย้อนหลัง ≥16 แท่ง + พิสูจน์ 30 นาที) ประเภทละ 1 ตัวแรกที่ผ่าน"""
    return _check_pa_confirmation_history(
        df,
        direction,
        zone_lo=zone_lo,
        zone_hi=zone_hi,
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
    _pa_lb_raw = int(cfg.get("pa_history_max_bars", 0) or 0)
    _pa_lb = _pa_lb_raw if _pa_lb_raw > 0 else None
    cond["c6_pa"] = _cond6_pa_confirmation(
        df,
        direction,
        atr=atr_val,
        tol_atr=float(cfg.get("pa_zone_tol_atr", 0.5)),
        lookback=_pa_lb,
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

    # entry_pattern metadata (2026-12-21): แยกชื่อรูปแบบการเข้าไว้เก็บสถิติ/วิเคราะห์
    # น้ำหนักเช็คลิสต์แยกตามรูปแบบ (ไม่เปลี่ยนเงื่อนไขการยิง/คะแนน)
    # ต้องส่ง touch_case เข้าไปด้วย เพราะ cond ยังไม่มี _touch_case ตอนนี้
    # (setup_feed เพิ่ม _touch_case ตอน serialize เท่านั้น)
    _pattern_log = dict(cond)
    if touch_case and "_touch_case" not in _pattern_log:
        _pattern_log["_touch_case"] = touch_case
    entry_pattern = derive_entry_pattern(_pattern_log, importance) if entry_trigger else ""
    if entry_pattern:
        cond["_entry_pattern"] = entry_pattern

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
        entry_pattern=entry_pattern,
    )
