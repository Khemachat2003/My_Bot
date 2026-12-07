"""เทสต์ trigger เวลาของ auto_retrain (AUTO_RETRAIN_MAX_AGE_DAYS) — แก้ deadlock
"โมเดลยิงน้อย → สัญญาณใหม่ไม่ถึง min_new_signals → ไม่มีวัน retrain" (เคสจริง VPS 7 ธ.ค. 2026)"""

from __future__ import annotations

import pandas as pd

import backend.ml_forecaster.auto_retrain as ar

NOW = pd.Timestamp("2026-12-07T04:00:00Z")


def _iso(days_ago: float) -> str:
    return (NOW - pd.Timedelta(days=days_ago)).isoformat()


# ── _state_age_days ────────────────────────────────────────────────────────


def test_state_age_days_parses_iso_with_tz():
    assert ar._state_age_days(_iso(3.0), now=NOW) == 3.0


def test_state_age_days_parses_iso_naive_assumes_utc():
    naive = (NOW - pd.Timedelta(days=1.0)).tz_localize(None).isoformat()
    assert ar._state_age_days(naive, now=NOW) == 1.0


def test_state_age_days_none_on_missing_or_garbage():
    assert ar._state_age_days(None, now=NOW) is None
    assert ar._state_age_days("", now=NOW) is None
    assert ar._state_age_days("not-a-date", now=NOW) is None


def test_state_age_days_never_negative():
    future = (NOW + pd.Timedelta(hours=2)).isoformat()
    assert ar._state_age_days(future, now=NOW) == 0.0


# ── _retrain_due — matrix ของ trigger 2 ทาง ───────────────────────────────


def test_count_trigger_fires_as_before():
    """สัญญาณใหม่พอ → เทรนตามกติกาเดิม ไม่สนอายุ"""
    state = {"last_id": 1, "last_run": _iso(0.1)}
    due, why = ar._retrain_due(state, total=12, min_new_signals=10, max_age_days=3.0, now=NOW)
    assert (due, why) == (True, "new_signals")


def test_age_trigger_breaks_deadlock():
    """หัวใจของ fix: สัญญาณใหม่ 0 ไม้แต่โมเดลอายุเกินเกณฑ์ → ต้องเทรน"""
    state = {"last_id": 1, "last_run": _iso(7.0)}  # โมเดลค้าง 7 วัน (เคส VPS จริง)
    due, why = ar._retrain_due(state, total=3, min_new_signals=10, max_age_days=3.0, now=NOW)
    assert (due, why) == (True, "age")


def test_age_boundary_is_inclusive():
    state = {"last_id": 1, "last_run": _iso(3.0)}
    due, why = ar._retrain_due(state, total=0, min_new_signals=10, max_age_days=3.0, now=NOW)
    assert (due, why) == (True, "age")


def test_fresh_model_no_signals_stays_quiet():
    state = {"last_id": 1, "last_run": _iso(1.0)}
    due, why = ar._retrain_due(state, total=3, min_new_signals=10, max_age_days=3.0, now=NOW)
    assert (due, why) == (False, "not_due")


def test_age_trigger_disabled_by_zero():
    """AUTO_RETRAIN_MAX_AGE_DAYS=0 → กลับสู่พฤติกรรมเดิม 100% (นับสัญญาณอย่างเดียว)"""
    state = {"last_id": 1, "last_run": _iso(365.0)}
    due, why = ar._retrain_due(state, total=3, min_new_signals=10, max_age_days=0, now=NOW)
    assert (due, why) == (False, "not_due")
    due, why = ar._retrain_due(state, total=12, min_new_signals=10, max_age_days=0, now=NOW)
    assert (due, why) == (True, "new_signals")


def test_age_trigger_fires_on_never_trained_state():
    """ระบบใหม่ที่ยังไม่เคยเทรนผ่าน loop (last_run=None) → เทรนเลย ไม่รอสัญญาณ"""
    state = {"last_id": 0, "last_run": None}
    due, why = ar._retrain_due(state, total=0, min_new_signals=10, max_age_days=3.0, now=NOW)
    assert (due, why) == (True, "age")


# ── run_loop: ประทับเวลาเมื่อเทรนแล้วแต่ไม่มี conf กำไร (กันลอยทุก 6 ชม.) ──


def test_run_loop_age_attempt_with_no_profitable_conf_stamps_state(tmp_path, monkeypatch):
    saved = {}

    def fake_save(s):
        saved.update(s)

    monkeypatch.setattr(ar, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(ar, "_count_resolved_since", lambda last_id: (0, 0))
    monkeypatch.setattr(
        ar,
        "run_auto_retrain",
        lambda min_new_signals=0: {"trained": False, "reason": "no_profitable_conf"},
    )
    monkeypatch.setattr(ar, "_save_state", fake_save)
    monkeypatch.setattr(ar, "AUTO_RETRAIN_MAX_AGE_DAYS", 3.0)
    # โมเดลอายุ 7 วัน = เคส deadlock จริงบน VPS
    monkeypatch.setattr(
        ar,
        "_load_state",
        lambda: {
            "last_id": 41,
            "last_run": (pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=7)).isoformat(),
        },
    )

    # รัน 1 รอบแล้วหยุด loop ด้วย sleep ยก exception
    class _Stop(Exception):
        pass

    monkeypatch.setattr(ar.time, "sleep", lambda s: (_ for _ in ()).throw(_Stop()))
    try:
        ar.run_loop(min_new_signals=10)
    except _Stop:
        pass
    # แม้ไม่มี conf กำไร (ไม่แตะ production) ก็ต้องประทับ last_run กันลอยเทรนทุก 6 ชม.
    assert "last_run" in saved
    assert saved["last_run"] is not None
