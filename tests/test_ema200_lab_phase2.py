"""tests/test_ema200_lab_phase2.py — Phase 2 tracker/outcomes/analytics/API/CSV."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pandas as pd

from backend.ema200_lab import analytics
from backend.ema200_lab import config as lab_config
from backend.ema200_lab import db as lab_db
from backend.ema200_lab.tracker import compute_outcomes


def _small_cfg() -> dict:
    cfg = dict(lab_config.load_config())
    cfg.update(
        {
            "ema_period": 5,
            "ema_fast_periods": [2, 3],
            "atr_period": 3,
            "warmup_bars": 5,
            "label_horizon_bars": 4,
            "horizons": [2, 4],
            "r_atr": 1.0,
            "fake_window_bars": 2,
            "cont_atr": 1.0,
        }
    )
    return cfg


def _flat_bars(n: int, start: str = "2026-01-01") -> pd.DataFrame:
    idx = pd.date_range(start, periods=n, freq="5min", tz="UTC")
    return pd.DataFrame(
        {
            "open": [100.0] * n,
            "high": [101.0] * n,
            "low": [99.0] * n,
            "close": [100.0] * n,
            "volume": [0.0] * n,
        },
        index=idx,
    )


def _event(
    i: int, bars: pd.DataFrame, event_type: str, direction: str, price: float, atr: float, **over
):
    ts = bars.index[i]
    ev = {
        "bar_index": i,
        "bar_open_utc": ts.isoformat(),
        "event_type": event_type,
        "direction": direction,
        "reference_price": price,
        "atr": atr,
        "symbol": "frxXAUUSD",
        "tf": "M5",
    }
    ev.update(over)
    return ev


def test_compute_outcomes_success_and_nolookahead():
    bars = _flat_bars(20)
    # +R level = 100 + 2 = 102 (atr=2), -R = 98
    bars.iloc[11, bars.columns.get_loc("high")] = 103.0  # +R first at step 1
    ev = _event(10, bars, "retest_hold_long", "CALL", 100.0, 2.0)
    cfg = _small_cfg()
    res = compute_outcomes(bars, ev, cfg=cfg)
    assert res is not None
    outcomes, label, pv = res
    assert label == "success" and pv == cfg["version"]
    o2, o4 = outcomes
    assert o2["first_touch"] == "+1R_first" and o4["first_touch"] == "+1R_first"
    assert o2["mfe_atr"] == 1.5 and o2["mae_atr"] == 0.5
    # no lookahead: future bars beyond horizon 4 don't change outcomes for event 10
    bars2 = bars.copy()
    bars2.iloc[15:, bars2.columns.get_loc("high")] = 200.0
    res2 = compute_outcomes(bars2, ev, cfg=cfg)
    assert res2 == res
    # tie same bar (+R and -R) → -1R first (conservative)
    bars_tie = _flat_bars(20)
    bars_tie.iloc[11, bars_tie.columns.get_loc("high")] = 103.0
    bars_tie.iloc[11, bars_tie.columns.get_loc("low")] = 97.0
    out_tie = compute_outcomes(bars_tie, ev, cfg=cfg)
    assert out_tie is not None and out_tie[0][0]["first_touch"] == "-1R_first"
    assert out_tie[1] == "fail"


def test_compute_outcomes_break_labels_and_pending():
    cfg = _small_cfg()
    # false_break: close returns above EMA200 within fake window (2 bars)
    bars = _flat_bars(20)
    bars.iloc[10, bars.columns.get_loc("close")] = 90.0
    bars.iloc[11, bars.columns.get_loc("close")] = 100.5
    ev = _event(10, bars, "break_down", "PUT", 90.0, 2.0)
    res = compute_outcomes(bars, ev, cfg=cfg)
    assert res is not None and res[1] == "false_break"
    # true_break: no reclaim, favorable mfe >= 1 ATR within label_h (4)
    bars2 = _flat_bars(20)
    for i in range(10, 20):
        bars2.iloc[i, bars2.columns.get_loc("close")] = 80.0
        bars2.iloc[i, bars2.columns.get_loc("open")] = 80.0
        bars2.iloc[i, bars2.columns.get_loc("high")] = 80.0
        bars2.iloc[i, bars2.columns.get_loc("low")] = 77.0  # 3/2 = 1.5 ATR favorable
    ev2 = _event(10, bars2, "break_down", "PUT", 80.0, 2.0)
    res2 = compute_outcomes(bars2, ev2, cfg=cfg)
    assert res2 is not None and res2[1] == "true_break"
    # inconclusive: no reclaim but mfe < 1 ATR
    bars3 = bars2.copy()
    bars3.iloc[:, bars3.columns.get_loc("low")] = 79.0
    res3 = compute_outcomes(bars3, ev2, cfg=cfg)
    assert res3 is not None and res3[1] == "inconclusive"
    # insufficient future bars → pending (None)
    short = _flat_bars(12)
    assert (
        compute_outcomes(short, _event(10, short, "break_down", "PUT", 90.0, 2.0), cfg=cfg) is None
    )


def _seed_lab_db(db_path) -> str:
    cfg = lab_config.load_config()
    pairs = []
    base = pd.Timestamp("2026-01-01 00:00", tz="UTC")
    # 60 success retest_hold_long M5 events (Asia session) + 10 non-success
    for i in range(70):
        ts = base + pd.Timedelta(minutes=i * 5)  # 00:00–05:50 UTC = Asia ทั้งหมด
        is_succ = i < 60
        ev = {
            "symbol": "frxXAUUSD",
            "tf": "M5",
            "event_type": "retest_hold_long",
            "direction": "CALL",
            "bar_open_utc": ts.isoformat(),
            "bar_time_utc": (ts + pd.Timedelta(minutes=5)).isoformat(),
            "state_before": "UP",
            "bars_in_state_before": 25,
            "reference_price": 2000.0 + i,
            "ema50": 1999.0,
            "ema100": 1998.0,
            "ema200": 1995.0,
            "atr": 2.0,
            "touch_bar_open_utc": ts.isoformat(),
            "touch_depth_atr": 0.2,
            "decisive": None,
            "duplicate_flag": 0,
            "status": "resolved",
            "params_version": cfg["version"],
            "created_at": ts.isoformat(),
        }
        feats = [
            {
                "key": "adx",
                "value": 25.0 + (i % 10 if is_succ else 5.0),
                "threshold": 20.0,
                "passed": 1,
                "kind": "indicator",
                "note": None,
            },
            {
                "key": "rsi",
                "value": 55.0 if is_succ else 45.0,
                "threshold": None,
                "passed": None,
                "kind": "indicator",
                "note": None,
            },
            {
                "key": "c5_adx",
                "value": 1.0 if is_succ else 0.0,
                "threshold": None,
                "passed": 1 if is_succ else 0,
                "kind": "checklist",
                "note": None,
            },
        ]
        pairs.append((ev, feats))
    inserted, _ = lab_db.insert_events_batch(pairs, db_path=db_path)
    assert inserted == 70
    # labels + outcomes (horizon 20)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    ids = [r["id"] for r in conn.execute("SELECT id FROM ema200_events ORDER BY id").fetchall()]
    conn.close()
    now = datetime.now(timezone.utc).isoformat()
    results = []
    for idx, eid in enumerate(ids):
        label = "success" if idx < 60 else "fail"
        outcomes = [
            {
                "horizon": 20,
                "mfe_atr": 1.2 if idx < 60 else 0.5,
                "mae_atr": 0.3 if idx < 60 else 1.1,
                "close_ret_atr": 0.9 if idx < 60 else -0.8,
                "reclaimed": 0,
                "bars_to_reclaim": None,
                "first_touch": "+1R_first" if idx < 60 else "-1R_first",
            }
        ]
        results.append((eid, outcomes, label, cfg["version"], now))
    lab_db.save_outcomes_batch(results, db_path=db_path)
    return ids[0]


def test_analytics_summary_profiles_gauge_and_repeatable(tmp_path):
    db_path = tmp_path / "lab.db"
    _seed_lab_db(db_path)
    cfg = lab_config.load_config()
    s1 = analytics.get_summary(tf="M5", session="Asia", db_path=str(db_path), cfg=cfg)
    s2 = analytics.get_summary(tf="M5", session="Asia", db_path=str(db_path), cfg=cfg)
    # repeatable (ignore generated_at)
    assert s1["rows"] == s2["rows"]
    rows = s1["rows"]
    assert rows
    all_row = next(r for r in rows if r["period"] == "all")
    assert all_row["n"] == 70 and all_row["n_success"] == 60
    assert all_row["success_rate"] == 85.71
    assert all_row["little_data"] is False
    assert all_row["ci_low"] < all_row["success_rate"] < all_row["ci_high"]
    # train/test split exists with 70/30 counts
    tr = next(r for r in rows if r["period"] == "train")
    te = next(r for r in rows if r["period"] == "test")
    assert tr["n"] + te["n"] == 70
    assert tr["n"] == 49 and te["n"] == 21
    prof = analytics.get_profiles(
        tf="M5",
        event_type="retest_hold_long",
        session="Asia",
        period="all",
        db_path=str(db_path),
        cfg=cfg,
    )
    assert prof["success_n"] == 60 and prof["non_success_n"] == 10
    assert prof["little_data"] is True  # non-success n=10 < 30
    adx = next(r for r in prof["rows"] if r["key"] == "adx")
    assert adx["deltas"]["median"] != 0
    assert adx["success"]["p10"] <= adx["success"]["median"] <= adx["success"]["p90"]
    # train profile fit: train success = 49*0.7≈35 >= 30 → sufficient
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    ev = dict(conn.execute("SELECT * FROM ema200_events WHERE id=1").fetchone())
    conn.close()
    fit = analytics.profile_fit_for_event(ev, cfg, db_path=str(db_path))
    assert fit["sufficient"] is True
    assert fit["count"] is not None and fit["total"] >= 1
    assert "อยู่ในช่วงปกติ" in fit["label"]


def test_api_endpoints_and_csv(api_client):
    cfg = lab_config.load_config()
    eid, ok = lab_db.insert_event(
        {
            "symbol": "frxXAUUSD",
            "tf": "M5",
            "event_type": "retest_hold_long",
            "direction": "CALL",
            "bar_open_utc": "2026-01-01T00:00:00+00:00",
            "bar_time_utc": "2026-01-01T00:05:00+00:00",
            "reference_price": 2000.0,
            "ema200": 1995.0,
            "atr": 2.0,
            "duplicate_flag": 0,
            "status": "resolved",
            "params_version": cfg["version"],
            "created_at": "2026-01-01T00:05:00+00:00",
        },
        [
            {
                "key": "adx",
                "value": 25.0,
                "threshold": 20.0,
                "passed": 1,
                "kind": "indicator",
                "note": None,
            }
        ],
    )
    assert ok and eid > 0
    lab_db.save_outcomes_batch(
        [
            (
                eid,
                [
                    {
                        "horizon": 20,
                        "mfe_atr": 1.0,
                        "mae_atr": 0.4,
                        "close_ret_atr": 0.6,
                        "reclaimed": 0,
                        "bars_to_reclaim": None,
                        "first_touch": "+1R_first",
                    }
                ],
                "success",
                cfg["version"],
                datetime.now(timezone.utc).isoformat(),
            )
        ]
    )
    r = api_client.get("/api/ema200-lab/summary", params={"tf": "M5", "session": "Asia"})
    assert r.status_code == 200 and r.json()["rows"]
    r = api_client.get(
        "/api/ema200-lab/profiles",
        params={"tf": "M5", "event_type": "retest_hold_long", "session": "Asia"},
    )
    assert r.status_code == 200 and r.json()["rows"]
    r = api_client.get("/api/ema200-lab/events", params={"limit": 10})
    assert r.status_code == 200 and r.json()["items"][0]["id"] == eid
    r = api_client.get(f"/api/ema200-lab/events/{eid}")
    assert r.status_code == 200 and r.json()["event"]["id"] == eid
    r = api_client.get("/api/ema200-lab/export.csv", params={"tf": "M5"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    text = r.content.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("id,symbol,tf,event_type")
    assert len(text.splitlines()) == 2
    r = api_client.get("/api/ema200-lab/status", params={"symbol": "frxXAUUSD", "tf": "M5"})
    assert r.status_code == 200 and r.json()["symbol"] == "frxXAUUSD"


def test_analytics_little_data_small_group(tmp_path):
    db_path = tmp_path / "small.db"
    lab_db.insert_event(
        {
            "symbol": "frxXAUUSD",
            "tf": "M5",
            "event_type": "retest_hold_long",
            "direction": "CALL",
            "bar_open_utc": "2026-01-01T00:00:00+00:00",
            "bar_time_utc": "2026-01-01T00:05:00+00:00",
            "reference_price": 2000.0,
            "atr": 2.0,
            "status": "resolved",
            "params_version": "v1",
            "created_at": "2026-01-01T00:05:00+00:00",
        },
        [],
        db_path=db_path,
    )
    cfg = lab_config.load_config()
    summary = analytics.get_summary(tf="M5", db_path=str(db_path), cfg=cfg)
    assert summary["rows"][0]["little_data"] is True
    assert summary["rows"][0]["n"] == 1
