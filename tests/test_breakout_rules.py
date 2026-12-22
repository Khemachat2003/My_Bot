"""tests/test_breakout_rules.py — กติกาเจ้าของ 2026-12-18:
- BREAKOUT รอเฝ้า 15 แท่ง (true reject / fake ปิดกลับฝั่งเดิม) + fast-call 2A/2B
- c6_pa ตรวจ PA ย้อนหลัง + ระบุชนิด PA
"""

from __future__ import annotations

import json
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
    assert res.entry_pattern == "FAST_CALL_2A_OPEN_GT_2X_CLOSE"
    assert res.conditions_log.get("_entry_pattern") == "FAST_CALL_2A_OPEN_GT_2X_CLOSE"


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
    assert res.entry_pattern in (
        "FAST_CALL_2A_OPEN_GT_2X_CLOSE",
        "FAST_CALL_2B_LOWER_WICK_GT_BODY",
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
    assert res_true.entry_pattern == "BREAKOUT_TRUE_RETEST"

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
    assert res_fake.entry_pattern == "BREAKOUT_FAKE_RECLAIM"
    # helper derive_entry_pattern สำหรับ log เก่า/รูปแบบอื่น
    assert sc.derive_entry_pattern({"_touch_case": "WICK_BOUNCE"}, 1) == "WICK_BOUNCE"
    assert (
        sc.derive_entry_pattern({"_breakout_fast_call_rule": "CALL_OPEN_GT_2X_CLOSE"}, 1)
        == "FAST_CALL_2A_OPEN_GT_2X_CLOSE"
    )
    assert (
        sc.derive_entry_pattern({"_breakout_fast_call_rule": "CALL_LOWER_WICK_GT_BODY"}, 1)
        == "FAST_CALL_2B_LOWER_WICK_GT_BODY"
    )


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


def _flat_far_df(n=80, base=100.0, high=100.2, low=99.8):
    idx = pd.date_range("2026-12-21 00:00", periods=n, freq="5min", tz="UTC")
    return pd.DataFrame(
        {
            "open": [base] * n,
            "high": [high] * n,
            "low": [low] * n,
            "close": [base] * n,
        },
        index=idx,
    )


def _put_signal_df(n=80):
    """แท่ง signal PUT โซน 105.10–105.50 — แท่งพื้นหลังอยู่ไกล (ไม่ทับโซน)"""
    df = _flat_far_df(n)
    df.iloc[-1] = [105.10, 105.50, 104.80, 104.90]
    return df


def test_c6_pa_a_first_match_only_and_b_data_exhausted():
    """PA A ต้องเก็บตัวแรกที่เจอ (ใกล้สุด) ตัวเดียว; B ค้นจนหมดข้อมูลแล้วไม่เจอ"""
    df = _put_signal_df(60)
    top = len(df) - 1
    # PA ใกล้ 2 ตัว (last-2 และ last-5) — ต้องเลือก last-2 ตัวเดียว
    df.iloc[top - 2] = [105.20, 105.65, 105.10, 105.30]
    df.iloc[top - 5] = [105.15, 105.55, 105.05, 105.25]
    res = _cond6_pa_confirmation(df, "PUT")
    assert res["pass"] is True
    assert res["has_a"] is True and res["has_b"] is False
    a = res["pa_a"]
    assert a["pa_kind"] == "A"
    assert a["pa_type"] in ("UpperWick_Rejection", "Inverted_Hammer")
    assert a["pa_bar"] == str(df.index[top - 2])
    assert a["pa_bars_back"] == 2
    assert a["sr_zone_low"] == 105.10 and a["sr_zone_high"] == 105.50
    assert a["pa_wick"] > a["pa_body"]
    b = res["pa_b"]
    assert b["pass"] is False and b["pa_kind"] == "B"
    assert "ไม่พบ" in b["note"]
    assert "PA A" in res["note"] and "PA B" in res["note"]


def test_c6_pa_b_first_touch_then_3_older_with_30m_proof():
    """PA B: แท่งแรกที่แตะโซนไม่ PA → ย้อน ≤3 แท่ง; ตัวที่ผ่าน 30 นาทีตัวแรกถูกเลือก"""
    df = _put_signal_df(80)
    top = len(df) - 1
    touch = top - 30
    # แท่งแรกที่แตะโซน: ไม่ PA (body 0.25, ไส้บน 0.10 < body)
    df.iloc[touch] = [105.10, 105.45, 105.00, 105.35]
    older1 = top - 31
    # older1: PA shape ผ่าน แต่พิสูจน์ 30 นาที ไม่ผ่าน (แท่ง +6 close 110.10 > open 105.20)
    df.iloc[older1] = [105.20, 105.60, 105.10, 105.30]
    # ตั้ง +5 ให้ดูผ่านถ้าใช้ผิดแท่ง (104.20 < 105.20) — ต้องไม่ถูกใช้เพราะใช้ +6
    df.iloc[older1 + 5] = [103.90, 104.50, 103.80, 104.20]
    df.iloc[older1 + 6] = [109.90, 110.20, 109.80, 110.10]
    # older2 = top-32 เป็นแท่งพื้นหลัง ไม่อยู่ในโซน
    older3 = top - 33
    # older3: PA shape ผ่าน + 30 นาทีผ่าน (close 104.20 < open 105.25)
    df.iloc[older3] = [105.25, 105.65, 105.15, 105.35]
    df.iloc[older3 + 6] = [104.00, 104.60, 103.80, 104.20]
    res = _cond6_pa_confirmation(df, "PUT")
    assert res["pass"] is True
    assert res["has_a"] is False and res["has_b"] is True
    b = res["pa_b"]
    assert b["pa_kind"] == "B"
    assert b["pa_type"] in ("UpperWick_Rejection", "Inverted_Hammer")
    assert b["pa_bar"] == str(df.index[older3])
    assert b["pa_bars_back"] == 33
    assert b["pa_relation"] == "older_3"
    assert b["pa_touch_bar"] == str(df.index[touch])
    assert b["pa_touch_bars_back"] == 30
    assert b["pa_proof_bar"] == str(df.index[older3 + 6])
    assert abs(b["pa_proof_close"] - 104.20) < 1e-9
    assert abs(b["pa_proof_ref_open"] - 105.25) < 1e-9
    assert b["pa_proof_pass"] is True


def test_c6_pa_b_first_touch_itself_pa_and_passes_proof():
    df = _put_signal_df(60)
    top = len(df) - 1
    touch = top - 20
    df.iloc[touch] = [105.25, 105.70, 105.15, 105.35]
    df.iloc[touch + 6] = [104.00, 104.60, 103.80, 104.20]
    res = _cond6_pa_confirmation(df, "PUT")
    assert res["has_a"] is False and res["has_b"] is True
    b = res["pa_b"]
    assert b["pa_bar"] == str(df.index[touch])
    assert b["pa_bars_back"] == 20
    assert b["pa_relation"] == "first_touch"
    assert b["pa_touch_bar"] == str(df.index[touch])
    assert b["pa_touch_offset"] == 0
    assert b["pa_proof_pass"] is True


def test_c6_pa_b_max_3_older_then_stop():
    """ครบ 3 แท่งย้อนหลังจากแท่งแรกที่แตะโซนแล้วต้องหยุด — แม้มี PA ผ่านอยู่เก่ากว่านั้น"""
    df = _put_signal_df(80)
    top = len(df) - 1
    touch = top - 30
    df.iloc[touch] = [105.10, 105.45, 105.00, 105.35]
    # older1..3 = พื้นหลังอยู่นอกโซน (ไม่ผ่าน)
    beyond = top - 34
    # PA รูปทรงผ่าน แต่เกิน 3 แท่ง
    df.iloc[beyond] = [105.25, 105.70, 105.15, 105.35]
    df.iloc[beyond + 6] = [104.00, 104.60, 103.80, 104.20]  # 30m proof ผ่าน
    res = _cond6_pa_confirmation(df, "PUT")
    assert res["pass"] is False
    assert res["has_a"] is False and res["has_b"] is False
    b = res["pa_b"]
    assert b["pa_touch_bar"] == str(df.index[touch])
    assert len(b.get("attempts") or []) == 4
    assert "ไม่พบ" in b["note"]


def test_c6_pa_b_data_exhausted_before_16_bars():
    df = _flat_far_df(10)
    df.iloc[-1] = [105.10, 105.50, 104.80, 104.90]
    res = _cond6_pa_confirmation(df, "PUT")
    assert res["has_a"] is False and res["has_b"] is False
    assert "ข้อมูลหมด" in res["pa_b"]["note"]


def test_c6_pa_both_a_and_b_found_separately():
    df = _put_signal_df(80)
    top = len(df) - 1
    df.iloc[top - 2] = [105.20, 105.65, 105.10, 105.30]  # A
    b_idx = top - 20
    df.iloc[b_idx] = [105.25, 105.70, 105.15, 105.35]  # B first touch PA
    df.iloc[b_idx + 6] = [104.00, 104.60, 103.80, 104.20]
    res = _cond6_pa_confirmation(df, "PUT")
    assert res["pass"] is True and res["has_a"] is True and res["has_b"] is True
    assert res["pa_a"]["pa_bar"] == str(df.index[top - 2])
    assert res["pa_b"]["pa_bar"] == str(df.index[b_idx])
    assert res["pa_a"]["pa_bars_back"] == 2
    assert res["pa_b"]["pa_bars_back"] == 20
    assert res["pa_a"]["pa_kind"] == "A" and res["pa_b"]["pa_kind"] == "B"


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
        pa_kind="B",
        pa_proof_bar_time="2026-12-17T22:30:00+00:00",
        pa_proof_close=3688.2,
        pa_proof_ref_open=3687.0,
        pa_relation="first_touch",
    )
    assert zid > 0
    rows = db.fetch_recent_sr_zones(symbol="frxXAUUSD", timeframe="M5")
    assert rows and rows[0]["id"] == zid and rows[0]["pa_type"] == "Hammer"
    assert rows[0]["pa_kind"] == "B" and rows[0]["pa_proof_close"] == 3688.2
    r = api_client.get("/api/sr-zones", params={"symbol": "frxXAUUSD", "timeframe": "M5"})
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, list) and body and body[0]["zone_low"] == 3685.43
    assert body[0]["pa_kind"] == "B"


def test_markers_api_exposes_pa_a_and_b_as_separate_items(api_client):
    from backend import db

    log = {
        "c6_pa": {
            "pass": True,
            "has_a": True,
            "has_b": True,
            "sr_zone_low": 105.10,
            "sr_zone_high": 105.50,
            "pa_a": {
                "pass": True,
                "pa_kind": "A",
                "pa_type": "UpperWick_Rejection",
                "pa_bar": "2026-12-21 02:00:00+00:00",
                "pa_bars_back": 1,
                "pa_zone_low": 105.20,
                "pa_zone_high": 105.65,
            },
            "pa_b": {
                "pass": True,
                "pa_kind": "B",
                "pa_type": "Inverted_Hammer",
                "pa_bar": "2026-12-20 23:10:00+00:00",
                "pa_bars_back": 8,
                "pa_zone_low": 105.15,
                "pa_zone_high": 105.70,
                "pa_proof_bar": "2026-12-20 23:40:00+00:00",
                "pa_proof_close": 104.20,
                "pa_proof_ref_open": 105.25,
                "pa_proof_pass": True,
                "pa_relation": "first_touch",
            },
        }
    }
    sid = db.insert_setup_signal(
        signal_time="2026-12-21T02:05:00+00:00",
        entry_price=104.90,
        direction="PUT",
        confidence=0.5,
        horizon_min=30,
        target_time="2026-12-21T02:35:00+00:00",
        timeframe="M5",
        score=5,
        total=11,
        tier="FIRE",
        symbol="frxXAUUSD",
        importance=1,
        conditions_passed=5,
        conditions_log_json=json.dumps(log),
        entry_pattern="FAST_CALL_2A_OPEN_GT_2X_CLOSE",
    )
    r = api_client.get("/api/signals/markers", params={"symbol": "frxXAUUSD", "limit": 20})
    assert r.status_code == 200
    rows = [m for m in r.json() if m.get("type") == "SETUP" and m.get("id") == sid]
    assert len(rows) == 1
    m = rows[0]
    assert m["pa_has_a"] is True and m["pa_has_b"] is True
    assert [it["pa_kind"] for it in m["pa_items"]] == ["A", "B"]
    assert m["pa_items"][0]["pa_bar"] == "2026-12-21 02:00:00+00:00"
    assert m["pa_items"][1]["pa_proof_close"] == 104.20
    # fields เดิมยังอยู่ (ชี้ตัวแรก = A)
    assert m["pa_passed"] is True and m["pa_type"] == "UpperWick_Rejection"
    assert m["pa_bar"] == m["pa_items"][0]["pa_bar"]
    assert m["entry_pattern"] == "FAST_CALL_2A_OPEN_GT_2X_CLOSE"


def test_c6_pa_type_classification():
    import backend.setup_scorer as sc

    assert sc._classify_rejection_pa(100.0, 100.04, 99.3, 99.9) == "Hammer"
    assert sc._classify_rejection_pa(100.2, 101.3, 98.1, 99.2) == "LowerWick_Rejection"
    assert sc._classify_rejection_pa(99.9, 101.0, 99.7, 100.0) in (
        "Inverted_Hammer",
        "UpperWick_Rejection",
    )
    assert sc._classify_rejection_pa(100.0, 100.05, 99.95, 100.0) is None
