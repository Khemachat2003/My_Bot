"""tests/test_time_horizons.py — time-based horizons (M1 15m / M5 30m) + rescue reporting.

Covers:
- ema200_lab v2 config/outcomes (horizon_min, direction_win, close_price, per-TF primary label)
- analytics.get_horizons option/forex rates + rescue + API endpoint
- Tick Touch multi-horizon recompute + stats by_horizon/rescue + live resolver
"""

from __future__ import annotations

import sqlite3

import pandas as pd

from backend import db
from backend.ema200_lab import analytics
from backend.ema200_lab import config as lab_config
from backend.ema200_lab import db as lab_db
from backend.ema200_lab.tracker import compute_outcomes
from backend.tick_touch_config import (
    horizon_minutes_for_tf,
    primary_minutes_for_tf,
)
from backend.tick_touch_config import (
    load_config as load_tt_config,
)
from backend.tick_touch_research import recompute_all, resolve_live


def _bars(start: str, n: int, freq: str) -> pd.DataFrame:
    idx = pd.date_range(start, periods=n, freq=freq, tz="UTC")
    return pd.DataFrame(
        {
            "open": [100.0] * n,
            "high": [100.5] * n,
            "low": [99.5] * n,
            "close": [100.0] * n,
            "volume": [0.0] * n,
        },
        index=idx,
    )


def test_ema200_lab_config_per_tf_primary():
    cfg = lab_config.load_config()
    assert lab_config.primary_horizon_for_tf(cfg, "M1") == 15
    assert lab_config.primary_horizon_for_tf(cfg, "M5") == 6
    assert 1 in lab_config.horizons_for_tf(cfg, "M1")
    assert 6 in lab_config.horizons_for_tf(cfg, "M5")
    assert max(lab_config.horizons_for_tf(cfg, "M1")) == 40


def test_ema200_compute_outcomes_new_fields_and_primary_label():
    cfg = lab_config.load_config()
    # M5: primary = 6 bars (30m)
    bars = _bars("2026-01-01 00:00", 80, "5min")
    bars.iloc[11, bars.columns.get_loc("high")] = 103.0  # +1R hit at step 1 (atr=2)
    bars.iloc[11, bars.columns.get_loc("close")] = 101.0
    bars.iloc[16, bars.columns.get_loc("close")] = 101.0  # close at horizon 6 above entry
    ev = {
        "bar_index": 10,
        "bar_open_utc": bars.index[10].isoformat(),
        "event_type": "retest_hold_long",
        "direction": "CALL",
        "reference_price": 100.0,
        "atr": 2.0,
        "symbol": "frxXAUUSD",
        "tf": "M5",
    }
    res = compute_outcomes(bars, ev, cfg=cfg)
    assert res is not None
    outcomes, label, pv = res
    assert label == "success" and pv == cfg["version"]
    hz = {o["horizon"]: o for o in outcomes}
    assert set(hz) == set(lab_config.horizons_for_tf(cfg, "M5"))
    assert hz[6]["horizon_min"] == 30
    assert hz[1]["horizon_min"] == 5
    assert hz[1]["first_touch"] == "+1R_first"
    assert hz[1]["direction_win"] == 1
    assert hz[1]["close_price"] == 101.0
    assert hz[6]["direction_win"] == 1
    # no lookahead still holds
    bars_far = bars.copy()
    bars_far.iloc[55:, bars_far.columns.get_loc("high")] = 500.0
    res_far = compute_outcomes(bars_far, ev, cfg=cfg)
    assert res_far == res

    # M1: primary = 15 bars (15m)
    bars1 = _bars("2026-01-01 00:00", 100, "1min")
    bars1.iloc[11, bars1.columns.get_loc("high")] = 103.0
    ev1 = dict(ev, bar_open_utc=bars1.index[10].isoformat(), tf="M1")
    res1 = compute_outcomes(bars1, ev1, cfg=cfg)
    assert res1 is not None
    o1, lab1, _ = res1
    assert lab1 == "success"
    hz1 = {o["horizon"]: o for o in o1}
    assert hz1[15]["horizon_min"] == 15
    assert hz1[40]["horizon_min"] == 40
    assert "direction_win" in hz1[15] and "close_price" in hz1[15]


def test_ema200_db_saves_new_outcome_columns(tmp_path):
    path = tmp_path / "lab.db"
    cfg = lab_config.load_config()
    eid, ok = lab_db.insert_event(
        {
            "symbol": "frxXAUUSD",
            "tf": "M5",
            "event_type": "retest_hold_long",
            "direction": "CALL",
            "bar_open_utc": "2026-01-01T00:00:00+00:00",
            "bar_time_utc": "2026-01-01T00:05:00+00:00",
            "reference_price": 100.0,
            "atr": 2.0,
            "status": "resolved",
            "params_version": cfg["version"],
            "created_at": "2026-01-01T00:05:00+00:00",
        },
        [],
        db_path=path,
    )
    assert ok
    lab_db.save_outcomes_batch(
        [
            (
                eid,
                [
                    {
                        "horizon": 6,
                        "horizon_min": 30,
                        "close_price": 101.5,
                        "direction_win": 1,
                        "mfe_atr": 1.2,
                        "mae_atr": 0.4,
                        "close_ret_atr": 0.75,
                        "reclaimed": 0,
                        "bars_to_reclaim": None,
                        "first_touch": "+1R_first",
                    }
                ],
                "success",
                cfg["version"],
                "2026-01-01T01:00:00+00:00",
            )
        ],
        db_path=path,
    )
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    row = dict(
        conn.execute("SELECT * FROM ema200_event_outcomes WHERE event_id = ?", (eid,)).fetchone()
    )
    conn.close()
    assert row["horizon_min"] == 30
    assert row["close_price"] == 101.5
    assert row["direction_win"] == 1


def test_get_horizons_and_rescue(tmp_path):
    path = tmp_path / "lab.db"
    cfg = lab_config.load_config()
    now = "2026-01-01T01:00:00+00:00"
    for i in range(2):
        eid, _ = lab_db.insert_event(
            {
                "symbol": "frxXAUUSD",
                "tf": "M5",
                "event_type": "retest_hold_long",
                "direction": "CALL",
                "bar_open_utc": f"2026-01-01T00:{i:02d}:00+00:00",
                "bar_time_utc": f"2026-01-01T00:{i:02d}:05+00:00",
                "reference_price": 100.0 + i,
                "atr": 2.0,
                "status": "resolved",
                "label": "fail" if i == 0 else "success",
                "params_version": cfg["version"],
                "created_at": now,
            },
            [],
            db_path=path,
        )
        outcomes = [
            {
                "horizon": 1,
                "horizon_min": 5,
                "close_price": 101.0,
                "direction_win": 1,
                "mfe_atr": 0.8,
                "mae_atr": 0.1,
                "close_ret_atr": 0.5,
                "reclaimed": 0,
                "bars_to_reclaim": None,
                "first_touch": "+1R_first",
            },
            {
                "horizon": 6,
                "horizon_min": 30,
                "close_price": 99.0 if i == 0 else 102.0,
                "direction_win": 0 if i == 0 else 1,
                "mfe_atr": 0.9 if i == 0 else 1.5,
                "mae_atr": 1.1 if i == 0 else 0.2,
                "close_ret_atr": -0.5 if i == 0 else 1.0,
                "reclaimed": 0,
                "bars_to_reclaim": None,
                "first_touch": "-1R_first" if i == 0 else "+1R_first",
            },
        ]
        lab_db.save_outcomes_batch(
            [(eid, outcomes, "fail" if i == 0 else "success", cfg["version"], now)],
            db_path=path,
        )
    data = analytics.get_horizons(
        tf="M5", event_type="retest_hold_long", db_path=str(path), cfg=cfg
    )
    rows = [r for r in data["rows"] if r["period"] == "all"]
    h1 = next(r for r in rows if r["horizon"] == 1)
    h6 = next(r for r in rows if r["horizon"] == 6)
    assert h1["horizon_min"] == 5 and not h1["is_primary"]
    assert h6["horizon_min"] == 30 and h6["is_primary"]
    assert h6["n"] == 2
    assert h6["forex_rate"] == 50.0
    assert h6["option_rate"] == 50.0
    res = next(
        x
        for x in data["rescue"]
        if x["tf"] == "M5" and x["period"] == "all" and x["event_type"] == "retest_hold_long"
    )
    assert res["primary_horizon"] == 6 and res["primary_horizon_min"] == 30
    assert res["primary_forex_fail"] == 1 and res["primary_option_losses"] == 1
    sh1 = next(x for x in res["shorter"] if x["horizon"] == 1)
    assert sh1["horizon_min"] == 5
    assert sh1["forex_rescued"] == 1 and sh1["option_rescued"] == 1
    assert sh1["forex_rescue_pct"] == 100.0


def test_tick_touch_config_and_multi_horizon_recompute(temp_db, monkeypatch):
    cfg = load_tt_config()
    assert primary_minutes_for_tf(cfg, "M1") == 15
    assert primary_minutes_for_tf(cfg, "M5") == 30
    assert horizon_minutes_for_tf(cfg, "M5") == [5, 10, 15, 25, 30, 50, 100, 200]
    assert 1 in horizon_minutes_for_tf(cfg, "M1")

    sig = "2026-01-01T00:00:00+00:00"
    lid = db.insert_tick_touch_log(
        signal_time=sig,
        symbol="frxXAUUSD",
        touch_case="WICK_BOUNCE",
        direction="CALL",
        entry_price=100.0,
        ema200_price=99.9,
        horizon_min=90,  # legacy value — recompute must correct to primary 15
        target_time="2026-01-01T00:30:00+00:00",
        conditions_json="{}",
        passed_count=1,
    )
    # M1 bars: ts = bar open, close at ts+1m
    closes = {0: 101.0, 2: 99.0, 4: 101.0, 9: 99.0, 14: 99.0, 19: 102.0, 29: 99.0, 39: 101.0}
    conn = sqlite3.connect(temp_db)
    for m in range(45):
        ts = pd.Timestamp("2026-01-01T00:00:00+00:00") + pd.Timedelta(minutes=m)
        c = closes.get(m, 100.0)
        conn.execute(
            "INSERT OR REPLACE INTO prices (ts, open, high, low, close, symbol) VALUES (?,?,?,?,?,?)",
            (ts.isoformat(), 100.0, max(100.0, c), min(100.0, c), c, "frxXAUUSD"),
        )
    conn.commit()
    conn.close()

    res = recompute_all(db_path=str(temp_db), cfg=cfg)
    assert res["outcomes"] >= 6
    row = db.fetch_last_tick_touch("frxXAUUSD")
    assert row["id"] == lid
    assert row["tf"] == "M1"
    assert row["horizon_min"] == 15
    assert row["result"] == "LOSE"  # close at 15m = 99 < entry 100
    outs = db.fetch_tick_touch_outcomes([lid])[lid]
    assert outs[1]["result"] == "WIN"
    assert outs[3]["result"] == "LOSE"
    assert outs[5]["result"] == "WIN"
    assert outs[15]["result"] == "LOSE"
    assert outs[20]["result"] == "WIN"

    stats = db.fetch_tick_touch_stats()
    hz = {(h["tf"], h["horizon_min"]): h for h in stats["by_horizon"]}
    assert hz[("M1", 15)]["is_primary"] is True
    assert hz[("M1", 15)]["losses"] == 1
    assert hz[("M1", 1)]["wins"] == 1
    rc = next(r for r in stats["rescue"] if r["tf"] == "M1")
    assert rc["primary_horizon_min"] == 15
    assert rc["losses"] == 1
    short = {s["horizon_min"]: s for s in rc["shorter"]}
    assert short[1]["rescue_wins"] == 1 and short[1]["rescue_pct"] == 100.0
    assert short[3]["rescue_wins"] == 0
    assert short[5]["rescue_wins"] == 1
    assert stats["horizon_config"]["primary_horizon_min_by_tf"]["M5"] == 30


def test_tick_touch_live_resolver_partial_horizons(temp_db):
    sig = pd.Timestamp("2026-01-01T00:00:00+00:00")
    lid = db.insert_tick_touch_log(
        signal_time=sig.isoformat(),
        symbol="frxXAUUSD",
        touch_case="TICK_TOUCH",
        direction="PUT",
        entry_price=100.0,
        ema200_price=100.0,
        horizon_min=15,
        target_time=(sig + pd.Timedelta(minutes=15)).isoformat(),
        conditions_json="{}",
        passed_count=1,
    )
    now = sig + pd.Timedelta(minutes=16)
    n = resolve_live("frxXAUUSD", 99.5, now)
    assert n == 6  # horizons 1,2,3,5,10,15
    row = db.fetch_last_tick_touch("frxXAUUSD")
    assert row["id"] == lid and row["result"] == "WIN" and row["horizon_min"] == 15
    outs = db.fetch_tick_touch_outcomes([lid])[lid]
    assert set(outs) == {1, 2, 3, 5, 10, 15}
    assert all(o["result"] == "WIN" for o in outs.values())
    # later at 21 min → adds 20 only, primary stays
    resolve_live("frxXAUUSD", 99.0, sig + pd.Timedelta(minutes=21))
    outs2 = db.fetch_tick_touch_outcomes([lid])[lid]
    assert set(outs2) == {1, 2, 3, 5, 10, 15, 20}
    assert db.fetch_last_tick_touch("frxXAUUSD")["exit_price"] == 99.5


def test_horizons_api_endpoint(api_client):
    r = api_client.get("/api/ema200-lab/horizons", params={"tf": "M5"})
    assert r.status_code == 200
    body = r.json()
    assert "rows" in body and "rescue" in body
    r2 = api_client.get("/api/ticktouch/stats")
    assert r2.status_code == 200
    body2 = r2.json()
    assert "by_horizon" in body2 and "rescue" in body2 and "horizon_config" in body2
