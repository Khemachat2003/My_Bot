"""Phase B (7 ธ.ค. 2026) — เทสต์ structure features (swing/BOS/OB/FVG) + กันโมเดล stump

สิ่งที่ต้องพิสูจน์:
1. ทุก structure feature เป็น causal (แก้ข้อมูลอนาคตแล้วค่าในอดีตไม่เปลี่ยน)
2. คอลัมน์ครบ + ค่า finite หลัง warmup
3. BOS ตรวจจับการทะลุจริง
4. โมเดลเก่า (bundle เก็บลิสต์ 51 คอลัมน์เดิม) ยังทำงานกับ build ใหม่ (backward compat)
5. make_and_fit ไม่มีทางได้โมเดลเหลือต้นไม้ < MIN_TREES (เคสจริง: model_m1 = 2 ต้น)
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from backend.ml_forecaster.features import FEATURE_COLUMNS as FEATURE_COLUMNS_V1
from backend.ml_forecaster.features_v2 import (
    FEATURE_COLUMNS_V2,
    MEAN_REVERSION_COLUMNS,
    MTF_COLUMNS,
    STRUCTURE_COLUMNS,
    add_structure_features,
    build_features_v2,
    get_latest_features,
)


def _synth_ohlcv(n: int = 400, seed: int = 7, start: str = "2026-11-01T00:00:00Z") -> pd.DataFrame:
    rng = np.random.RandomState(seed)
    close = 4000 + np.cumsum(rng.normal(0, 1.5, n))
    open_ = close + rng.normal(0, 0.3, n)
    high = np.maximum(open_, close) + rng.uniform(0, 0.8, n)
    low = np.minimum(open_, close) - rng.uniform(0, 0.8, n)
    idx = pd.date_range(start, periods=n, freq="5min")
    idx.name = "datetime"  # contract ของโมดูล (merge_asof ใน add_multi_timeframe_features)
    return pd.DataFrame(
        {
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": rng.uniform(50, 200, n),
        },
        index=idx,
    )


def test_structure_columns_exist_and_finite_after_warmup():
    df = _synth_ohlcv(400)
    feat = build_features_v2(df)
    for col in STRUCTURE_COLUMNS:
        assert col in feat.columns, f"missing {col}"
    last = feat[STRUCTURE_COLUMNS].iloc[-1]
    # หลัง warmup 400 แท่ง ทุกค่าต้อง finite (กัน NaN ไหลเข้าโมเดล)
    assert last.notna().all(), f"NaN in {last[last.isna()].index.tolist()}"


def test_structure_features_are_causal_no_lookahead():
    df1 = _synth_ohlcv(400, seed=7)
    T = 350  # แก้ 50 แท่งท้ายให้เป็นอีกโลก
    df2 = _synth_ohlcv(400, seed=99)
    df2.iloc[:T] = df1.iloc[:T]
    df2.index = df1.index

    f1 = build_features_v2(df1)[STRUCTURE_COLUMNS]
    f2 = build_features_v2(df2)[STRUCTURE_COLUMNS]
    # ค่าที่ bar < T ต้องเหมือนกันทั้งสองโลก = ไม่มี feature ไหนแอบดูอนาคต
    np.testing.assert_allclose(
        f1.iloc[: T - 1].to_numpy(dtype=float),
        f2.iloc[: T - 1].to_numpy(dtype=float),
        equal_nan=True,
        err_msg="structure feature เปลี่ยนตามข้อมูลอนาคต = lookahead!",
    )


def test_bos_detects_break_of_swing_high():
    n = 120
    close = np.full(n, 100.0)
    high = close + 0.2
    low = close - 0.2
    open_ = close.copy()
    # spike ที่ bar 10 เป็น swing high (110) แล้วราคากลับมาเท่าเดิม
    high[10] = 110.0
    # ทะลุ swing high ที่ bar 30 แล้วไต่ต่อเนื่อง (กันแท่ง break กลายเป็น swing ใหม่เอง)
    ramp = np.arange(n - 30, dtype=float) * 0.1
    close[30:] = 130.0 + ramp
    high[30:] = close[30:] + 0.2
    low[30:] = close[30:] - 0.2
    open_[30:] = close[30:] - 0.05
    idx = pd.date_range("2026-11-01T00:00:00Z", periods=n, freq="5min")
    idx.name = "datetime"
    df = pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": 100.0}, index=idx
    )
    feat = add_structure_features(df)
    # หลัง bar 35 ต้องเห็น BOS ขาขึ้นคงอยู่ (close ทะลุ 110 และยังไม่มี swing ใหม่มาแทน)
    assert (feat["struct_bos_dir"].iloc[35:100] == 1).all()
    # ก่อนหน้า break ยังไม่มี BOS ขาขึ้น
    assert (feat["struct_bos_dir"].iloc[15:29] == 0).all()


def test_old_bundle_feature_list_still_works_backward_compat():
    """bundle เก่าเก็บลิสต์ 51 คอลัมน์ (ยังไม่มี struct_*) — build ใหม่ต้องยังผลิตครบ"""
    old_cols = FEATURE_COLUMNS_V1 + MTF_COLUMNS + MEAN_REVERSION_COLUMNS
    df = _synth_ohlcv(400)
    feat = build_features_v2(df)
    missing = [c for c in old_cols if c not in feat.columns]
    assert not missing, f"bundle เก่าจะพัง: หาย {missing}"

    latest = get_latest_features(df, feature_columns=old_cols, floor_minutes=5)
    assert latest is not None and not latest.empty
    # ตัดแท่งกำลังก่อตัวใช้ now — timestamp สังเคราะห์อยู่อดีตจึงไม่โดนตัด
    assert list(latest.columns) == old_cols


def test_new_feature_list_contains_structure():
    df = _synth_ohlcv(400)
    latest = get_latest_features(df, feature_columns=FEATURE_COLUMNS_V2, floor_minutes=5)
    assert latest is not None
    for col in STRUCTURE_COLUMNS:
        assert col in latest.columns


def test_make_and_fit_never_returns_stump():
    """กันเคสจริง: model_m1 production เคยเหลือ 2 ต้น (พยากรณ์ตายตัว 51.4%)"""
    import backend.ml_forecaster.train_validate_v2 as tv

    if not tv.HAS_LGB:
        return  # fallback sklearn ไม่มีปัญหา stump
    rng = np.random.RandomState(3)
    n = 600
    X = pd.DataFrame(rng.normal(0, 1, size=(n, 5)), columns=[f"f{i}" for i in range(5)])
    y = pd.Series(rng.binomial(1, 0.5, n))  # สัญญาณสุ่มล้วน = early stop จะตัดเร็ว
    i1, i2 = int(n * 0.6), int(n * 0.8)
    model = tv.make_and_fit(X.iloc[:i1], y.iloc[:i1], X.iloc[i1:i2], y.iloc[i1:i2])
    trees = model.booster_.num_trees()
    assert trees >= tv.MIN_TREES, f"โมเดลเหลือแค่ {trees} ต้น = stump!"
