"""tests/test_ema200_lab_phase4.py — Phase 4 retest_hold signal bridge (flag default OFF)."""

from __future__ import annotations

import json
import sqlite3

from backend import db
from backend.ema200_lab import config as lab_config
from backend.ema200_lab import db as lab_db
from backend.ema200_lab import signal_bridge


def _seed_event(db_path) -> tuple[int, dict, list[dict]]:
    event = {
        "symbol": "frxXAUUSD",
        "tf": "M5",
        "event_type": "retest_hold_long",
        "direction": "CALL",
        "bar_open_utc": "2026-12-16T00:00:00+00:00",
        "bar_time_utc": "2026-12-16T00:05:00+00:00",
        "state_before": "UP",
        "bars_in_state_before": 25,
        "reference_price": 2000.0,
        "ema50": 1999.0,
        "ema100": 1998.0,
        "ema200": 1995.0,
        "atr": 2.0,
        "touch_bar_open_utc": "2026-12-16T00:00:00+00:00",
        "touch_depth_atr": 0.2,
        "decisive": None,
        "duplicate_flag": 0,
        "status": "pending",
        "params_version": "ema200_lab_v1",
        "created_at": "2026-12-16T00:05:00+00:00",
    }
    feats = []
    for i in range(1, 12):
        ok = i in (5, 9, 11)
        feats.append(
            {
                "key": f"c{i}_x",
                "value": 1.0 if ok else 0.0,
                "threshold": None,
                "passed": 1 if ok else 0,
                "kind": "checklist",
                "note": f"note c{i}",
            }
        )
    eid, ok = lab_db.insert_event(event, feats, db_path=db_path)
    assert ok and eid > 0
    return eid, event, feats


def test_flag_default_off_no_signal(temp_db, monkeypatch):
    db.init_db()
    eid, ev, feats = _seed_event(db.connection.DB_PATH)
    calls = []
    monkeypatch.setattr(signal_bridge, "send_telegram", lambda msg: calls.append(msg) or True)
    monkeypatch.delenv("EMA200_LAB_SIGNAL_ENABLED", raising=False)
    cfg = lab_config.load_config()
    assert cfg.get("retest_signal_enabled") is False
    out = signal_bridge.emit_retest_signal(ev, feats, eid, cfg=cfg)
    assert out["sent"] is False and out["reason"] == "flag_off"
    conn = sqlite3.connect(db.connection.DB_PATH)
    assert conn.execute("SELECT COUNT(*) FROM setup_signals").fetchone()[0] == 0
    conn.close()
    assert calls == []


def test_flag_on_emits_once_via_setup_pipeline(temp_db, monkeypatch):
    db.init_db()
    eid, ev, feats = _seed_event(db.connection.DB_PATH)
    calls = []
    monkeypatch.setattr(signal_bridge, "send_telegram", lambda msg: calls.append(msg) or True)
    monkeypatch.setenv("EMA200_LAB_SIGNAL_ENABLED", "1")
    cfg = lab_config.load_config()
    out1 = signal_bridge.emit_retest_signal(ev, feats, eid, cfg=cfg)
    assert out1["sent"] is True and out1["signal_id"] > 0
    assert len(calls) == 1 and "EMA200 LAB RETEST" in calls[0]

    conn = sqlite3.connect(db.connection.DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM setup_signals").fetchall()
    assert len(rows) == 1
    r = dict(rows[0])
    assert r["symbol"] == "frxXAUUSD" and r["direction"] == "CALL"
    assert r["score"] == 3 and r["total"] == 11 and r["tier"] == "FIRE"
    log = json.loads(r["conditions_log_json"])
    assert log["_source"] == "ema200_lab" and log["_ema200_lab_event_id"] == eid
    assert log["_touch_case"] == "RETEST_HOLD"
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM cfd_paper_trades WHERE signal_id=? AND signal_type='SETUP'",
            (out1["signal_id"],),
        ).fetchone()[0]
        == 1
    )
    conn.close()

    # idempotent: event เดิมไม่ส่งซ้ำ
    out2 = signal_bridge.emit_retest_signal(ev, feats, eid, cfg=cfg)
    assert out2["sent"] is False and out2["reason"] == "already_sent"
    assert len(calls) == 1


def test_duplicate_flag_or_non_retest_not_sent(temp_db, monkeypatch):
    db.init_db()
    monkeypatch.setenv("EMA200_LAB_SIGNAL_ENABLED", "1")
    cfg = lab_config.load_config()
    eid, ev, feats = _seed_event(db.connection.DB_PATH)
    ev_dup = dict(ev, duplicate_flag=1)
    out = signal_bridge.emit_retest_signal(ev_dup, feats, eid, cfg=cfg)
    assert out["sent"] is False and out["reason"] == "duplicate_cooldown"
    ev_break = dict(ev, event_type="break_up")
    out2 = signal_bridge.emit_retest_signal(ev_break, feats, eid, cfg=cfg)
    assert out2["sent"] is False and out2["reason"] == "not_retest"
