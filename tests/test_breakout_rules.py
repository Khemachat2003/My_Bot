"""tests/test_breakout_rules.py — กติกาเจ้าของ 2026-12-18:
- BREAKOUT รอเฝ้า 15 แท่ง (true reject / fake ปิดกลับฝั่งเดิม) + fast-call 2A/2B
- c6_pa ตรวจ PA ย้อนหลัง + ระบุชนิด PA
"""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd

from backend import breakout_watch as bw
from backend import setup_scorer as sc
from backend.setup_feed import SetupFeedEngine
from backend.setup_scorer import _breakout_fast_call_rule, _cond6_pa_confirmation, score_setup


def _flat_df(n=220, base=2400.0, freq="5min"):
    idx = pd.date_range("2026-12-18 00:00", periods=n, freq=freq, tz="UTC")
    return pd.DataFrame(
        {
            "open": [base] * n,
            "high": [base + 0.5] * n,
            "low": [base - 0.5] * n,
            "close": [base] * n,
            "volume": [0.0] * n,
        },
        index=idx,
    )


def _set_last(df, o, h, lo, c):
    df.iloc[-1, df.columns.get_loc("open")] = o
    df.iloc[-1, df.columns.get_loc("high")] = h
    df.iloc[-1, df.columns.get_loc("low")] = lo
    df.iloc[-1, df.columns.get_loc("close")] = c
    return df


def test_fast_call_rule_2a_2b_and_negatives():
    e = 2400.0
    # A: open dist 4 > 2 × close dist 1 → CALL
    assert _breakout_fast_call_rule(2404.0, 2404.5, 2399.0, 2399.0, e) == "CALL_OPEN_GT_2X_CLOSE"
    # B: open dist 1 <= close dist 1.5, lower wick (close-low=3.5) > body (open-close=2.5)
    assert _breakout_fast_call_rule(2401.0, 2401.5, 2395.0, 2398.5, e) == "CALL_LOWER_WICK_GT_BODY"
    # ไม่ใช่ cross ลง (ไม่เปิดเหนือ/ไม่ปิดใต้) → None
    assert _breakout_fast_call_rule(2399.0, 2400.5, 2398.0, 2399.5, e) is None
    assert _breakout_fast_call_rule(2401.0, 2401.5, 2399.0, 2400.5, e) is None
    # close distance > open distance และไส้สั้น → None (เคส 09:30: ไม่ยิงทันที)
    assert _breakout_fast_call_rule(2401.0, 2401.2, 2393.0, 2393.0, e) is None
    # ตัวเลขจริง XAUUSD 09:30 ICT (02:30-02:35 UTC 18/12): O3691.77 C3681.74 EMA200 3689.34
    assert _breakout_fast_call_rule(3691.77, 3692.16, 3681.74, 3681.74, 3689.34) is None


def test_breakout_bar_waits_as_watch_no_immediate_fire():
    df = _flat_df(220)
    # เปิดเหนือ EMA 2401 → ปิดใต้ 2397 (close dist > open dist, ไส้ล่าง 0) → รอ watch
    _set_last(df, 2401.0, 2401.2, 2397.0, 2397.0)
    res = score_setup(df, timeframe="M5", symbol="frxXAUUSD")
    assert res.touched_ema200 is True
    assert res.touch_case == "BREAKOUT"
    assert res.importance == 1
    assert res.tier == "WATCH"
    assert res.entry_trigger is False
    assert res.conditions_log.get("_breakout_status") == "WAIT_WATCH"


def test_breakout_fast_call_2a_fires_call_immediately():
    df = _flat_df(220)
    _set_last(df, 2404.0, 2404.5, 2399.0, 2399.0)
    res = score_setup(df, timeframe="M5", symbol="frxXAUUSD")
    assert res.direction == "CALL"
    assert res.tier == "FIRE" and res.entry_trigger is True
    assert res.conditions_log.get("_breakout_status") == "FAST_CALL"
    assert res.conditions_log.get("_breakout_fast_call_rule") == "CALL_OPEN_GT_2X_CLOSE"


def test_breakout_fast_call_2b_lower_wick_fires_call_immediately():
    df = _flat_df(220)
    _set_last(df, 2400.8, 2401.2, 2395.0, 2398.4)
    # ตรวจ EMA200 จริงที่ scorer ใช้ (close สุดท้ายดึง EMA ลงเล็กน้อย)
    res = score_setup(df, timeframe="M5", symbol="frxXAUUSD")
    assert res.direction == "CALL"
    assert res.tier == "FIRE" and res.entry_trigger is True
    assert res.conditions_log.get("_breakout_status") == "FAST_CALL"
    assert res.conditions_log.get("_breakout_fast_call_rule") in (
        "CALL_OPEN_GT_2X_CLOSE",
        "CALL_LOWER_WICK_GT_BODY",
    )


def test_breakout_confirmation_forces_fire_direction():
    df = _flat_df(220)
    res_true = score_setup(
        df,
        timeframe="M5",
        symbol="frxXAUUSD",
        direction_override="PUT",
        breakout_confirmation="TRUE_BREAKOUT_RETEST",
    )
    assert res_true.direction == "PUT"
    assert res_true.tier == "FIRE" and res_true.entry_trigger is True
    assert res_true.importance == 1
    assert res_true.conditions_log.get("_breakout_status") == "TRUE_BREAKOUT_RETEST"
    assert res_true.touch_case == "BREAKOUT"

    res_fake = score_setup(
        df,
        timeframe="M5",
        symbol="frxXAUUSD",
        direction_override="CALL",
        breakout_confirmation="FAKE_BREAKOUT_RECLAIM",
    )
    assert res_fake.direction == "CALL"
    assert res_fake.tier == "FIRE" and res_fake.entry_trigger is True
    assert res_fake.conditions_log.get("_breakout_status") == "FAKE_BREAKOUT_RECLAIM"


def test_breakout_watch_evaluate_bar_matrix():
    e = 2400.0
    # DOWN: ยังไม่ถึง line
    assert bw.evaluate_bar("DOWN", 2398.0, 2395.0, 2396.0, e) == (None, None, None)
    # DOWN true: high กลับไปแตะ/เลย EMA แล้วปิดใต้ → PUT
    assert bw.evaluate_bar("DOWN", 2401.0, 2395.0, 2397.0, e) == (
        "TRUE_BREAK",
        "TRUE_BREAKOUT_RETEST",
        "PUT",
    )
    # DOWN fake: ปิดกลับเหนือ EMA → CALL
    assert bw.evaluate_bar("DOWN", 2403.0, 2395.0, 2401.0, e) == (
        "FAKE_BREAK",
        "FAKE_BREAKOUT_RECLAIM",
        "CALL",
    )
    # UP true: low ลงมาแตะ/เลย EMA แล้วปิดเหนือ → CALL
    assert bw.evaluate_bar("UP", 2405.0, 2399.0, 2403.0, e) == (
        "TRUE_BREAK",
        "TRUE_BREAKOUT_RETEST",
        "CALL",
    )
    # UP fake: ปิดกลับใต้ EMA → PUT
    assert bw.evaluate_bar("UP", 2405.0, 2398.0, 2399.0, e) == (
        "FAKE_BREAK",
        "FAKE_BREAKOUT_RECLAIM",
        "PUT",
    )


def test_breakout_watch_db_persistence_ids(temp_db):
    w1 = bw.create_watch(
        "frxXAUUSD",
        "M5",
        "DOWN",
        "2026-12-18T00:00:00+00:00",
        "2026-12-18T00:05:00+00:00",
        3689.0,
        max_bars=15,
    )
    w_same = bw.create_watch(
        "frxXAUUSD",
        "M5",
        "DOWN",
        "2026-12-18T00:00:00+00:00",
        "2026-12-18T00:05:00+00:00",
        3689.0,
        max_bars=15,
    )
    assert w1 == w_same  # idempotent per bar
    active = bw.fetch_active_watch("frxXAUUSD", "M5")
    assert active and active["id"] == w1 and active["side"] == "DOWN"
    bw.update_watch_progress(w1, 3, "2026-12-18T00:20:00+00:00")
    active = bw.fetch_active_watch("frxXAUUSD", "M5")
    assert active["bars_seen"] == 3
    bw.finish_watch(w1, "TRUE_BREAK", 4, "2026-12-18T00:25:00+00:00", note="TRUE_BREAKOUT_RETEST")
    assert bw.fetch_active_watch("frxXAUUSD", "M5") is None
    rows = bw.list_watches("frxXAUUSD", "M5")
    assert rows and rows[0]["status"] == "TRUE_BREAK" and rows[0]["bars_seen"] == 4
    assert bw.fetch_watch_by_bar("frxXAUUSD", "M5", "2026-12-18T00:05:00+00:00")["id"] == w1


def test_setup_feed_watch_create_then_true_confirm(temp_db):
    eng = SetupFeedEngine.__new__(SetupFeedEngine)
    eng.symbol = "frxXAUUSD"
    eng._h1_trend = None
    eng._h1_closes = None
    df = _flat_df(220)
    _set_last(df, 2401.0, 2401.2, 2397.0, 2397.0)
    base = score_setup(df, timeframe="M5", symbol="frxXAUUSD")
    now = pd.Timestamp("2026-12-18 00:05", tz="UTC")  # bar 00:00-00:05 ปิด
    out = eng._process_breakout_watch(df, "M5", 5, 30, base, now)
    assert out is None
    active = bw.fetch_active_watch("frxXAUUSD", "M5")
    assert active is not None and active["side"] == "DOWN" and active["status"] == "ACTIVE"

    # แท่งถัดไป (00:05-00:10): high กลับไปแตะ EMA (~2400) แล้วปิดใต้ → TRUE_BREAK PUT
    df2 = _flat_df(221)
    _set_last(df2, 2398.0, 2401.0, 2397.0, 2398.5)
    e200 = float(sc._calc_ema(df2["close"], 200).iloc[-1])
    stub = SimpleNamespace(
        ema200_price=e200, touched_ema200=False, touch_case="", entry_trigger=False
    )
    now2 = pd.Timestamp("2026-12-18 00:10", tz="UTC")
    out2 = eng._process_breakout_watch(df2, "M5", 5, 30, stub, now2)
    assert out2 is not None
    assert out2["status"] == "TRUE_BREAK" and out2["rule"] == "TRUE_BREAKOUT_RETEST"
    assert out2["result"].direction == "PUT"
    assert out2["result"].entry_trigger is True and out2["result"].tier == "FIRE"
    row = bw.list_watches("frxXAUUSD", "M5")[0]
    assert row["status"] == "TRUE_BREAK" and row["bars_seen"] == 1


def test_c6_pa_deep_lookback_and_price_proximity():
    idx = pd.date_range("2026-12-18 00:00", periods=300, freq="5min", tz="UTC")
    df = pd.DataFrame(
        {
            "open": [100.0] * 300,
            "high": [100.5] * 300,
            "low": [99.5] * 300,
            "close": [100.0] * 300,
        },
        index=idx,
    )
    # PA Hammer เก่าเมื่อ 150 แท่งก่อน ในโซนราคา 99.0–100.2 (ใกล้โซนปัจจุบัน 99.5–100.3)
    df.iloc[-150] = [100.2, 100.25, 99.0, 99.9]
    res = _cond6_pa_confirmation(
        df, "CALL", zone_lo=99.5, zone_hi=100.3, atr=1.0, tol_atr=0.5, lookback=300
    )
    assert res["pass"] is True
    assert res["pa_type"] == "Hammer"
    assert res["pa_bars_back"] == 149
    assert res["sr_zone_low"] == 99.5 and res["sr_zone_high"] == 100.0
    assert res["pa_zone_low"] == 99.0 and res["pa_zone_high"] == 99.9
    # ย้อนไม่พอ → fail
    res_short = _cond6_pa_confirmation(
        df, "CALL", zone_lo=99.5, zone_hi=100.3, atr=1.0, tol_atr=0.5, lookback=50
    )
    assert res_short["pass"] is False
    # PA อยู่คนละโซนราคา (ไกลจากโซนปัจจุบัน) → fail
    df_far = df.copy()
    df_far.iloc[-150] = [100.0, 100.05, 99.95, 100.0]  # ลบ PA เก่า
    df_far.iloc[-20] = [105.0, 105.1, 103.0, 103.9]  # Hammer โซน 103–105 ไกลจาก 99.5–100.3
    res_far = _cond6_pa_confirmation(
        df_far, "CALL", zone_lo=99.5, zone_hi=100.3, atr=0.5, tol_atr=0.5, lookback=300
    )
    assert res_far["pass"] is False


def test_c12_sr_zone_logged_when_history_overlaps():
    df = _flat_df(220)
    _set_last(df, 2400.1, 2400.4, 2399.5, 2400.3)
    hist_hit = [{"zone_low": 2399.0, "zone_high": 2401.0, "signal_id": 9, "pa_type": "Hammer"}]
    res_hit = score_setup(df, timeframe="M5", symbol="frxXAUUSD", sr_zone_history=hist_hit)
    assert "c12_sr_zone" in res_hit.conditions_log
    assert res_hit.conditions_log["c12_sr_zone"]["pass"] is True
    # c12 เป็น log วิจัย ยังไม่ถูกนับใน passed_count / score 11 ข้อ
    base_keys = {k for k in res_hit.conditions_log if not k.startswith("_") and k != "c12_sr_zone"}
    assert len(base_keys) == 11
    res_miss = score_setup(
        df,
        timeframe="M5",
        symbol="frxXAUUSD",
        sr_zone_history=[{"zone_low": 2500.0, "zone_high": 2501.0, "signal_id": 10}],
    )
    assert res_miss.conditions_log["c12_sr_zone"]["pass"] is False
    res_none = score_setup(df, timeframe="M5", symbol="frxXAUUSD")
    assert "c12_sr_zone" not in res_none.conditions_log


def test_sr_zone_log_db_and_api(api_client):
    from backend import db

    zid = db.insert_sr_zone(
        signal_id=1,
        symbol="frxXAUUSD",
        timeframe="M5",
        direction="CALL",
        signal_time="2026-12-18T00:30:00+00:00",
        zone_low=3685.43,
        zone_high=3687.68,
        pa_type="Hammer",
        pa_bar_time="2026-12-17T22:00:00+00:00",
        pa_zone_low=3685.0,
        pa_zone_high=3688.0,
        pa_bars_back=12,
    )
    assert zid > 0
    rows = db.fetch_recent_sr_zones(symbol="frxXAUUSD", timeframe="M5")
    assert rows and rows[0]["id"] == zid and rows[0]["pa_type"] == "Hammer"
    r = api_client.get("/api/sr-zones", params={"symbol": "frxXAUUSD", "timeframe": "M5"})
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, list) and body and body[0]["zone_low"] == 3685.43


def test_pa_zone_green_red_actual_cases_change02():
    """เคสจริง 18/12: green zone = low..open, red = low..close;
    #3391 (09:30) close 3681.74 ต้องไม่อยู่ในโซน Hammer 07:45 (3686.97–3689.69) → fail
    #3390 (07:25 candle) close 3687.34 อยู่ในโซนแท่งเอง (3685.43–3687.34) → pass"""
    red_sig = pd.Series({"open": 3687.68, "high": 3688.96, "low": 3685.43, "close": 3687.34})
    green_pa = pd.Series({"open": 3689.69, "high": 3690.80, "low": 3686.97, "close": 3690.66})
    assert sc._sr_zone_for_bar(red_sig, "CALL") == (3685.43, 3687.34)
    assert sc._sr_zone_for_bar(green_pa, "CALL") == (3686.97, 3689.69)
    idx = pd.date_range("2026-12-18 00:00", periods=4, freq="5min", tz="UTC")
    df_bad = pd.DataFrame(
        [
            {"open": 3690.0, "high": 3690.2, "low": 3689.8, "close": 3690.0},
            green_pa.to_dict(),
            {"open": 3689.0, "high": 3689.2, "low": 3688.8, "close": 3689.0},
            {"open": 3691.77, "high": 3692.16, "low": 3681.74, "close": 3681.74},
        ],
        index=idx,
    )
    res_bad = _cond6_pa_confirmation(df_bad, "CALL", atr=3.6, tol_atr=0.5, lookback=100)
    assert res_bad["pass"] is False
    df_ok = pd.DataFrame(
        [
            {"open": 3690.0, "high": 3690.2, "low": 3689.8, "close": 3690.0},
            {"open": 3690.0, "high": 3690.2, "low": 3689.8, "close": 3690.0},
            {"open": 3690.0, "high": 3690.2, "low": 3689.8, "close": 3690.0},
            red_sig.to_dict(),
        ],
        index=idx,
    )
    res_ok = _cond6_pa_confirmation(df_ok, "CALL", atr=3.6, tol_atr=0.5, lookback=100)
    assert res_ok["pass"] is True
    assert res_ok["pa_type"] == "LowerWick_Rejection"
    assert res_ok["pa_bars_back"] == 0
    assert res_ok["sr_zone_low"] == 3685.43 and res_ok["sr_zone_high"] == 3687.34


def test_c6_pa_history_and_type_label():
    idx = pd.date_range("2026-12-18 00:00", periods=5, freq="5min", tz="UTC")
    df = pd.DataFrame(
        {
            "open": [100.0] * 5,
            "high": [100.05] * 5,
            "low": [99.95] * 5,
            "close": [100.0] * 5,
        },
        index=idx,
    )
    # แท่งล่าสุดเป็น Hammer (body เล็ก, ไส้ล่างยาว > body)
    df.iloc[-1] = [100.0, 100.04, 99.3, 99.9]
    res_call = _cond6_pa_confirmation(df, "CALL", lookback=10)
    assert res_call["pass"] is True
    assert "Hammer" in res_call["note"]
    assert res_call["pa_type"] == "Hammer"
    # แท่งล่างยาวไม่ผ่านทาง PUT (ไม่ใช่ upper rejection และไม่มี Doji/PA ฝั่งบน)
    res_put = _cond6_pa_confirmation(df, "PUT", lookback=10)
    assert res_put["pass"] is False
    # ดูย้อนหลังไปหลายแท่ง: ไส้ล่างยาวกว่า body (LowerWick_Rejection) ในแท่งก่อนหน้า
    df2 = df.copy()
    df2.iloc[-1] = [100.0, 100.05, 99.95, 100.0]
    df2.iloc[-3] = [100.2, 100.25, 99.0, 99.9]  # lower wick .9 > body .3 → โซน [99.0, 99.9]
    res_hist = _cond6_pa_confirmation(df2, "CALL", atr=1.0, tol_atr=0.5, lookback=10)
    assert res_hist["pass"] is True  # close 100.0 อยู่ภายใน 99.9 + 0.5 tol
    assert res_hist["pa_type"] in ("LowerWick_Rejection", "Hammer", "Doji")
    assert res_hist["pa_bar"] == str(idx[-3])
    # ไม่มี PA เลย (body ใหญ่ ไส้สั้น) → fail
    df3 = pd.DataFrame(
        {"open": [100.1] * 5, "high": [100.2] * 5, "low": [99.9] * 5, "close": [100.0] * 5},
        index=idx,
    )
    res_none = _cond6_pa_confirmation(df3, "CALL", lookback=10)
    assert res_none["pass"] is False
