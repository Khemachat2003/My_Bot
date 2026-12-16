"""tests/test_ema200_lab.py — Phase 1 EMA200 Lab: detector, causal features, DB/backfill."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from backend.ema200_lab import config as lab_config
from backend.ema200_lab import db as lab_db
from backend.ema200_lab.backfill import backfill, load_m1_from_db
from backend.ema200_lab.detector import (
    build_bars_from_m1,
    build_event_features,
    detect_events,
)
from backend.ema200_lab.live import observe_engine


def _synthetic_m5_bars() -> pd.DataFrame:
    """655 แท่ง M5: warmup 600 → retest_hold_long → break_down → retest_hold_short → break_up."""
    rows: list[dict] = []
    idx = pd.date_range("2026-01-01 00:00", periods=655, freq="5min", tz="UTC")

    def add(o, h, lo, c):
        rows.append({"open": o, "high": h, "low": lo, "close": c, "volume": 0.0})

    for _ in range(600):
        add(100.0, 100.5, 99.5, 100.0)
    for _ in range(25):
        add(105.0, 105.5, 104.5, 105.0)
    # index 625: retest_hold_long (state UP, wick down, close above EMA200)
    add(105.0, 105.5, 95.0, 105.0)
    # index 626: break_down (state UP, close below EMA200)
    add(105.0, 105.5, 89.0, 90.0)
    for _ in range(25):
        add(90.0, 90.5, 89.5, 90.0)
    # index 652: retest_hold_short (state DOWN, wick up, close below EMA200)
    add(90.0, 130.0, 89.5, 90.0)
    # index 653: break_up (state DOWN, close above EMA200)
    add(90.0, 110.5, 89.5, 110.0)
    # index 654: neutral bar
    add(110.0, 110.5, 109.5, 110.0)
    return pd.DataFrame(rows, index=idx)


def test_detector_four_events():
    bars = _synthetic_m5_bars()
    cfg = lab_config.load_config()
    events = detect_events(bars, "frxXAUUSD", "M5", cfg=cfg)
    by_type = {e["event_type"]: e for e in events}
    assert set(by_type) == {
        "retest_hold_long",
        "break_down",
        "retest_hold_short",
        "break_up",
    }
    assert by_type["retest_hold_long"]["direction"] == "CALL"
    assert by_type["retest_hold_long"]["state_before"] == "UP"
    assert by_type["retest_hold_long"]["bar_open_utc"].startswith("2026-01-03T04:05:00")
    assert by_type["break_down"]["direction"] == "PUT"
    assert by_type["break_down"]["decisive"] == 1
    assert by_type["retest_hold_short"]["direction"] == "PUT"
    assert by_type["retest_hold_short"]["state_before"] == "DOWN"
    assert by_type["break_up"]["direction"] == "CALL"
    assert by_type["break_up"]["decisive"] == 1
    assert all(e["params_version"] == cfg["version"] for e in events)


def test_no_event_before_warmup_and_no_lookahead():
    bars = _synthetic_m5_bars()
    cfg = lab_config.load_config()
    # warmup สูงกว่าจำนวนแท่ง → ต้องไม่มี event
    cfg_hi = dict(cfg, warmup_bars=1000)
    assert detect_events(bars, "frxXAUUSD", "M5", cfg=cfg_hi) == []

    events = detect_events(bars, "frxXAUUSD", "M5", cfg=cfg)
    long_ev = next(e for e in events if e["event_type"] == "retest_hold_long")
    idx = long_ev["bar_index"]
    # ตัดข้อมูลอนาคตหลังแท่ง event ออก → event เดิมต้องอยู่ และ features ต้องเหมือนเดิม
    cut = bars.iloc[: idx + 1]
    events_cut = detect_events(cut, "frxXAUUSD", "M5", cfg=cfg)
    assert any(
        e["event_type"] == "retest_hold_long" and e["bar_time_utc"] == long_ev["bar_time_utc"]
        for e in events_cut
    )
    f_full = build_event_features(bars, long_ev, cfg=cfg)
    f_cut = build_event_features(cut, long_ev, cfg=cfg)
    assert f_full == f_cut
    # แท่งสุดท้ายเป็น just-closed bar: live detector only_last_bar คืนเฉพาะ event ของแท่งนั้น
    only = detect_events(cut, "frxXAUUSD", "M5", cfg=cfg, only_last_bar=True)
    assert len(only) == 1 and only[0]["event_type"] == "retest_hold_long"


def test_features_snapshot_checklist_and_indicators():
    bars = _synthetic_m5_bars()
    cfg = lab_config.load_config()
    events = detect_events(bars, "frxXAUUSD", "M5", cfg=cfg)
    ev = next(e for e in events if e["event_type"] == "retest_hold_long")
    features = build_event_features(bars, ev, cfg=cfg)
    keys = {f["key"] for f in features}
    for need in (
        "adx",
        "rsi",
        "atr",
        "ema200",
        "dist_close_ema200_atr",
        "atr",
        "body_ratio",
        "touch_depth_atr",
        "checklist_passed",
    ):
        assert need in keys
    for c in range(1, 12):
        assert any(k.startswith(f"c{c}_") for k in keys)
    checklist = [f for f in features if f["kind"] == "checklist"]
    assert len(checklist) == 11
    assert all(f["passed"] in (0, 1) for f in checklist)


def test_cooldown_flags_repeat():
    cfg = dict(lab_config.load_config(), cooldown_bars=10, trend_min_bars=20)
    # แท่ง 626 break_down ตามด้วย 627 break_up (คนละทิศ ไม่dup) → สร้าง synthetic ต่อไม่สะดวก
    # ใช้ event retest long ซ้ำ: สร้างชุดสั้นด้วย trend_min_bars=20 + 2 touch bars ติดกัน
    idx = pd.date_range("2026-02-01", periods=660, freq="5min", tz="UTC")
    rows = []
    for _ in range(600):
        rows.append((100.0, 100.5, 99.5, 100.0))
    for _ in range(25):
        rows.append((105.0, 105.5, 104.5, 105.0))
    rows.append((105.0, 105.5, 95.0, 105.0))  # touch 1
    rows.append((105.0, 105.5, 95.0, 105.0))  # touch 2 (dup)
    for _ in range(33):
        rows.append((105.0, 105.5, 104.5, 105.0))
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx[: len(rows)])
    df["volume"] = 0.0
    events = detect_events(df, "frxXAUUSD", "M5", cfg=cfg)
    retests = [e for e in events if e["event_type"] == "retest_hold_long"]
    assert len(retests) >= 2
    assert retests[0]["duplicate_flag"] == 0
    assert retests[1]["duplicate_flag"] == 1


def _seed_prices_db(db_path: Path, bars_m5: pd.DataFrame, symbol: str = "frxXAUUSD") -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS prices (
            ts TEXT NOT NULL, symbol TEXT NOT NULL DEFAULT 'frxXAUUSD',
            open REAL, high REAL, low REAL, close REAL, PRIMARY KEY (ts, symbol)
        )"""
    )
    rows = []
    for ts, b in bars_m5.iterrows():
        for k in range(5):
            t = ts + pd.Timedelta(minutes=k)
            rows.append(
                (
                    t.isoformat(),
                    symbol,
                    float(b["open"]),
                    float(b["high"]),
                    float(b["low"]),
                    float(b["close"]),
                )
            )
    conn.executemany("INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()


def test_backfill_idempotent_and_db_shape(tmp_path):
    db_path = tmp_path / "lab.db"
    bars = _synthetic_m5_bars()
    _seed_prices_db(db_path, bars)
    cfg = lab_config.load_config()
    stats1 = backfill(symbols=["frxXAUUSD"], timeframes=["M5"], db_path=db_path, cfg=cfg)
    assert stats1["frxXAUUSD"]["M5"]["inserted"] >= 4
    counts1 = lab_db.count_events(db_path)
    assert counts1["events"] >= 4 and counts1["features"] > 0

    stats2 = backfill(symbols=["frxXAUUSD"], timeframes=["M5"], db_path=db_path, cfg=cfg)
    assert stats2["frxXAUUSD"]["M5"]["inserted"] == 0
    counts2 = lab_db.count_events(db_path)
    assert counts2 == counts1

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    types = {
        r["event_type"]
        for r in conn.execute("SELECT DISTINCT event_type FROM ema200_events").fetchall()
    }
    assert types == {"retest_hold_long", "retest_hold_short", "break_down", "break_up"}
    # UNIQUE + index
    indexes = {r["name"] for r in conn.execute("PRAGMA index_list(ema200_events)").fetchall()}
    assert any("lookup" in n for n in indexes)
    assert "idx_ema200_events_status" in indexes
    # ตรวจเทียบเวลา/ราคากับแท่งจริง: event bar_time = bar_open + 5m และ reference_price = close
    freed = load_m1_from_db("frxXAUUSD", db_path=db_path)
    m5 = build_bars_from_m1(freed, "M5")
    for row in conn.execute(
        "SELECT * FROM ema200_events ORDER BY bar_time_utc LIMIT 10"
    ).fetchall():
        bar_open = pd.Timestamp(row["bar_open_utc"]).tz_convert("UTC")
        bar_close = pd.Timestamp(row["bar_time_utc"]).tz_convert("UTC")
        assert bar_close - bar_open == pd.Timedelta(minutes=5)
        assert float(m5.loc[bar_open, "close"]) == row["reference_price"]
    conn.close()


def test_live_observer_never_raises_on_bad_input():
    class Broken:
        symbol = "frxXAUUSD"
        buffer = "not-a-dataframe"

    out = observe_engine(Broken())
    assert out.get("events") == 0


def test_live_observer_inserts_latest_m5_event_on_new_closed_bar(tmp_path, monkeypatch):
    from backend.db import connection as _conn

    db_path = tmp_path / "live.db"
    bars = _synthetic_m5_bars()
    event_bar_idx = 625  # retest_hold_long
    seeded = bars.iloc[: event_bar_idx + 1]
    _seed_prices_db(db_path, seeded)
    monkeypatch.setattr(_conn, "DB_PATH", db_path)
    monkeypatch.setenv("EMA200_LAB_ENABLED", "1")

    # M1 buffer = closed M1 up to 04:09 UTC + forming bar 04:10 (must be ignored by observer)
    m1_rows = []
    for ts, b in seeded.iterrows():
        for k in range(5):
            t = ts + pd.Timedelta(minutes=k)
            m1_rows.append(
                {
                    "ts": t,
                    "open": float(b["open"]),
                    "high": float(b["high"]),
                    "low": float(b["low"]),
                    "close": float(b["close"]),
                    "volume": 0.0,
                }
            )
    buf = pd.DataFrame(m1_rows).set_index("ts")
    forming_ts = buf.index[-1] + pd.Timedelta(minutes=1)
    buf.loc[forming_ts] = [105.0, 105.5, 104.5, 105.0, 0.0]

    class FakeEngine:
        symbol = "frxXAUUSD"

    eng = FakeEngine()
    eng.buffer = buf
    out = observe_engine(eng)
    assert out.get("events", 0) >= 1
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT event_type, tf, bar_time_utc FROM ema200_events WHERE symbol='frxXAUUSD'"
    ).fetchall()
    conn.close()
    assert any(r["event_type"] == "retest_hold_long" and r["tf"] == "M5" for r in rows)
