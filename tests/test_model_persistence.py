"""tests/test_model_persistence.py — model store persistence, active registry, threshold A, holdout/rollback."""

from __future__ import annotations

import pandas as pd
import pytest

from backend import db
from backend.db import registry as reg_db
from backend.ml_forecaster import auto_retrain as ar
from backend.ml_forecaster import model_store


@pytest.fixture()
def store(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    persisted = tmp_path / "models"
    monkeypatch.setenv("ML_MODEL_DIR", str(persisted))
    monkeypatch.setattr(model_store, "LEGACY_DIR", legacy)
    return legacy, persisted


def _dump(path, bundle):
    import joblib

    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, path)


def _load(path):
    import joblib

    return joblib.load(path)


def test_store_migrates_legacy_and_prefers_persisted(store):
    legacy, persisted = store
    _dump(legacy / "model_m5.joblib", {"version": "legacy_v", "chosen_conf": 0.52})
    assert model_store.resolve_path("model_m5.joblib") == legacy / "model_m5.joblib"
    migrated = model_store.ensure_migrated("model_m5.joblib")
    assert migrated == persisted / "model_m5.joblib"
    assert _load(migrated)["version"] == "legacy_v"
    # persisted wins over legacy even if both exist
    _dump(persisted / "model_m5.joblib", {"version": "new_v", "chosen_conf": 0.55})
    assert model_store.resolve_path("model_m5.joblib") == persisted / "model_m5.joblib"
    assert _load(model_store.resolve_path("model_m5.joblib"))["version"] == "new_v"


def test_save_model_backup_prev_and_rollback(store):
    legacy, persisted = store
    _dump(legacy / "model_m5.joblib", {"version": "old_v"})
    p = model_store.save_model_bundle("model_m5.joblib", {"version": "new_v"})
    assert p == persisted / "model_m5.joblib"
    assert _load(p)["version"] == "new_v"
    assert _load(model_store.prev_path("model_m5.joblib"))["version"] == "old_v"
    # rollback restores previous and consumes .prev (no loop)
    assert model_store.restore_prev_model("model_m5.joblib") is True
    assert _load(p)["version"] == "old_v"
    assert not model_store.prev_path("model_m5.joblib").exists()
    assert model_store.restore_prev_model("model_m5.joblib") is False


def test_registry_active_flags_and_mark_active(temp_db):
    reg_db.register_model(
        "M5",
        "old_v",
        "2026-12-01T00:00:00+00:00",
        6,
        1000,
        0.52,
        0.53,
        0.55,
        "v2",
        "ACCEPTED",
        is_active=1,
        model_hash="h1",
        artifact="/app/data/models/m5",
    )
    reg_db.register_model(
        "M5",
        "new_v",
        "2026-12-16T00:00:00+00:00",
        6,
        2000,
        0.56,
        0.57,
        0.55,
        "v2+setup",
        "ACCEPTED",
        is_active=1,
        model_hash="h2",
        artifact="/app/data/models/m5",
    )
    rows = db.fetch_model_registry(limit=10)
    by_v = {r["version"]: r for r in rows}
    assert by_v["old_v"]["is_active"] == 0
    assert by_v["new_v"]["is_active"] == 1
    assert by_v["new_v"]["model_hash"] == "h2"
    # mark existing/unknown active
    reg_db.mark_model_active(
        "M5",
        "manual_active",
        model_hash="h3",
        artifact="models/model_m5.joblib",
        meta={"trained_at": "2026-12-17T00:00:00+00:00", "chosen_conf": 0.55, "note": "ACTIVE"},
    )
    rows = db.fetch_model_registry(limit=10)
    assert sum(1 for r in rows if r["model_key"] == "M5" and r["is_active"] == 1) == 1
    act = next(r for r in rows if r["model_key"] == "M5" and r["is_active"] == 1)
    assert act["version"] == "manual_active" and act["model_hash"] == "h3"


def test_notifier_loads_persisted_model_first(store):
    legacy, persisted = store
    _dump(legacy / "model_m5.joblib", {"version": "legacy", "chosen_conf": 0.52, "model": None})
    _dump(
        persisted / "model_m5.joblib", {"version": "persisted", "chosen_conf": 0.65, "model": None}
    )
    # import notifier after env ML_MODEL_DIR set (MODELS loaded at import uses store)
    import backend.notifier as n

    bundle = n._load_model_bundle({"model_file": "model_m5.joblib", "train_horizon": 6})
    assert bundle["chosen_conf"] == 0.65


def test_fixed_threshold_policy_a(monkeypatch):
    monkeypatch.setenv("ML_CONF_THRESHOLD", "0.55")
    assert ar._fixed_threshold() == 0.55
    monkeypatch.setenv("ML_CONF_THRESHOLD", "0.72")
    assert ar._fixed_threshold() == 0.72
    monkeypatch.setenv("ML_CONF_THRESHOLD", "bad")
    assert ar._fixed_threshold() is None
    monkeypatch.delenv("ML_CONF_THRESHOLD", raising=False)
    assert ar._fixed_threshold() is None


def test_evaluate_proba_trades_and_holdout_gate(monkeypatch, tmp_path):
    idx = pd.date_range("2026-01-01", periods=60, freq="5min", tz="UTC")
    feat = pd.DataFrame({"close": [100.0 + i for i in range(60)]}, index=idx)
    proba = [0.7] * 60  # ทุกแท่ง CALL ถูกทาง (close เพิ่มขึ้น) → ชนะ 100%
    m = ar._evaluate_proba_trades(feat, idx, proba, 0.55, 2)
    assert m["n"] > 0 and m["wins"] == m["n"] and m["winrate_pct"] == 100.0
    assert m["net_units"] > 0


def test_run_auto_retrain_rejects_on_holdout_and_uses_fixed_threshold(monkeypatch, tmp_path):
    monkeypatch.setenv("ML_CONF_THRESHOLD", "0.55")
    monkeypatch.setattr(ar, "MIN_REAL_SIGNALS", 1)
    monkeypatch.setattr(ar, "_refresh_stale_csv", lambda: False)
    idx = pd.date_range("2026-01-01", periods=500, freq="5min", tz="UTC")
    df = pd.DataFrame(
        {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 0.0}, index=idx
    )
    monkeypatch.setattr(ar, "_load_price_data", lambda: df)
    monkeypatch.setattr(ar, "load_setup_features", lambda timeframe="M5": pd.DataFrame())
    monkeypatch.setattr(
        ar, "_load_real_signals", lambda: [{"timeframe": "M5"}, {"timeframe": "M5"}]
    )
    # fake features module function
    from backend.ml_forecaster import features_v2

    fake_feat = pd.DataFrame({c: [1.0] * 500 for c in features_v2.FEATURE_COLUMNS_V2}, index=idx)
    fake_feat["close"] = 100.0
    fake_feat["atr"] = 1.0
    fake_feat["future"] = fake_feat["close"].shift(-6)
    # make label vary (valid rows) by setting close random-ish pattern
    fake_feat["close"] = [100.0 + (i % 11) for i in range(500)]
    fake_feat["atr"] = 0.2
    monkeypatch.setattr(features_v2, "build_features_v2", lambda _df: fake_feat)

    captured = {}

    def fake_wf(feat, X, y, horizon, real, conf_grid=None):
        captured["grid"] = list(conf_grid)
        return {
            "summary": {
                0.55: {"n": 50, "wins": 30, "winrate_pct": 60.0, "net_units": 4.6},
                "_auc_avg": 0.56,
            }
        }

    monkeypatch.setattr(ar, "_walkforward_with_real", fake_wf)
    monkeypatch.setattr(
        ar,
        "_evaluate_holdout",
        lambda *a, **k: {
            "n": 50,
            "wins": 25,
            "winrate_pct": 50.0,
            "net_units": -7.5,
            "auc_test": 0.52,
            "n_train": 800,
            "n_test_rows": 200,
        },
    )
    monkeypatch.setattr(
        ar.db,
        "register_model",
        lambda **kwargs: captured.setdefault("registry", []).append(kwargs),
    )
    saved = []
    monkeypatch.setattr(
        model_store, "save_model_bundle", lambda *a, **k: saved.append(("save", a, k))
    )
    res = ar.run_auto_retrain(min_new_signals=0)
    assert res["trained"] is False and res["reason"] == "holdout_failed"
    assert captured["grid"] == [0.55]  # fixed policy A respected
    assert saved == []  # never overwrite production on failed holdout
    reg = captured["registry"][-1]
    assert "REJECTED" in reg["note"] and "holdout" in reg["note"]


def test_maybe_rollback_restores_prev_on_bad_recent_results(temp_db, store, monkeypatch):
    legacy, persisted = store
    _dump(persisted / "model_m5.joblib", {"version": "bad_v", "chosen_conf": 0.55})
    model_store.save_model_bundle("model_m5.joblib", {"version": "bad_v2", "chosen_conf": 0.55})
    # persisted now bad_v2, prev = bad_v
    conn = db.get_conn()
    for i in range(100):
        result = "WIN" if i < 40 else "LOSE"  # 40% WR → net ติดลบ
        hh, mm = divmod(i, 60)
        conn.execute(
            "INSERT INTO ml_signals "
            "(signal_time, timeframe, entry_price, direction, confidence, horizon_min, "
            " target_time, result) VALUES (?,?,?,?,?,?,?,?)",
            (
                f"2026-12-16T{hh:02d}:{mm:02d}:00+00:00",
                "M5",
                4000.0,
                "CALL",
                0.6,
                30,
                "2026-12-17T00:00:00+00:00",
                result,
            ),
        )
    conn.commit()
    conn.close()
    sent = []
    monkeypatch.setattr(ar, "send_telegram", lambda msg: sent.append(msg))
    info = ar._maybe_rollback()
    assert info and info["rolled_back"] is True
    assert info["n"] == 100 and info["winrate_pct"] == 40.0
    assert _load(persisted / "model_m5.joblib")["version"] == "bad_v"
    assert not model_store.prev_path("model_m5.joblib").exists()
    assert sent and "ROLLBACK" in sent[0]
    reg = db.fetch_model_registry(limit=10)
    assert any(r["version"] == "bad_v" and r["is_active"] == 1 for r in reg)
