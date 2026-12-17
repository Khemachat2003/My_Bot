"""
auto_retrain.py — Auto-Retrain Loop: เรียนรู้จากสัญญาณจริงที่แพ้/ชนะ
=====================================================================
ตอบโจทย์: "ระบบ ML ต้องเรียนรู้จากความผิดพลาดของการให้สัญญาณ ไม่ใช่เทรนครั้งเดียวจบ"

วิธีทำงาน:
  1. อ่าน ml_signals ที่มีผล WIN/LOSE จริง (มี features_json ตอนยิง)
  2. อ่านข้อมูลราคาย้อนหลัง M5 (จาก CSV / cache ในเครื่อง)
  3. เทรนโมเดลใหม่ แบบ walk-forward (expanding window) เหมือน feedback_train
  4. เพิ่มน้ำหนัก feedback ให้ตัวอย่างที่เคยยิงพลาดจริง (จากผลจริงใน DB)
  5. เทียบผล (AUC / winrate @threshold) กับโมเดลที่รันอยู่ → ถ้าดีกว่า
     จึงทับ model_m5.joblib + chosen_conf ใหม่ แล้วแจ้ง Telegram
  6. ถ้ายังไม่ดีพอ → เก็บผลไว้ ไม่แตะโมเดล production (กันโมเดลถดถอย)

รันด้วยมือ (ตอนมีข้อมูลพอ หรือต้องการเทรนใหม่ทันที):
    ./venv/Scripts/python.exe -m backend.ml_forecaster.auto_retrain

เรียกจาก supervisor (อัตโนมัติทุก N ชม. ตรวจว่ามีสัญญาณจริงใหม่พอ):
    from backend.ml_forecaster.auto_retrain import run_auto_retrain
    result = run_auto_retrain(min_new_signals=10)

เงื่อนไขเริ่มเทรนอัตโนมัติ:
  - มีสัญญาณจริง (ml_signals ที่มี features_json + result) อย่างน้อย MIN_REAL_SIGNALS
  - และมีสัญญาณใหม่เพิ่มตั้งแต่ครั้งเทรนล่าสุด ≥ min_new_signals
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

try:
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import db, setup_db  # noqa: E402
from backend.ml_forecaster import model_store  # noqa: E402
from backend.ml_forecaster.features_v2 import FEATURE_COLUMNS_V2  # noqa: E402
from backend.ml_forecaster.setup_features import (  # noqa: E402
    SETUP_FEATURE_COLUMNS,
    flatten_setup_dict,
)
from backend.telegram import send_telegram  # noqa: E402

MODEL_DIR = Path(__file__).resolve().parent
MODEL_FILE_M5 = MODEL_DIR / "model_m5.joblib"
HORIZON_M5 = 6  # M5: พยากรณ์ 6 แท่ง = 30 นาที
DEADZONE = 0.25
# symbol เดียวสำหรับเทรน — ห้ามให้ไฟล์ symbol อื่นปนเข้า dataset เด็ดขาด
# (เคสจริง: เดิมมี deriv_R_100_60s.csv เป็น "ตัวสำรอง" → ราคา ~600 ต่อท้าย XAUUSD ~4,000
#  ทำให้ซีรีส์กระโดด 85% และ feature ท้ายชุดเพี้ยน — ตรวจพบด้วย scripts/diagnostics/ml_audit.py)
TRAIN_SYMBOL = "frxXAUUSD"
PRICE_LEVEL_TOL = 1.5  # ไฟล์ที่มี median ราคาต่างจากไฟล์แรกเกินเท่านี้ = สงสัยคนละ symbol → ข้าม
MIN_REAL_SIGNALS = 10  # สัญญาณจริงขั้นต่ำก่อนคิดเทรนอัตโนมัติ
MIN_TRAIN = 400
MIN_SIGNALS_PER_CONF = 5
CONF_GRID = [0.52, 0.55, 0.58, 0.60, 0.62, 0.65]

# ── Validation/rollback guardrails (Phase 3) ───────────────────────────────
HOLDOUT_FRAC = float(os.getenv("ML_HOLDOUT_FRAC", "0.2"))
HOLDOUT_MIN_N = int(os.getenv("ML_HOLDOUT_MIN_N", "100"))
HOLDOUT_MIN_WINRATE = float(os.getenv("ML_HOLDOUT_MIN_WINRATE", "57.0"))
HOLDOUT_MIN_AUC = float(os.getenv("ML_HOLDOUT_MIN_AUC", "0.55"))
ROLLBACK_MIN_TRADES = int(os.getenv("ML_ROLLBACK_MIN_TRADES", "100"))
ROLLBACK_WINRATE_PCT = float(os.getenv("ML_ROLLBACK_WINRATE_PCT", "50.0"))
ACTIVE_FILENAME_M5 = "model_m5.joblib"


def _fixed_threshold() -> float | None:
    """Threshold แบบ fixed จาก env (นโยบาย A): ใช้ค่าเดียวกันทั้ง retrain และ live"""
    raw = os.getenv("ML_CONF_THRESHOLD")
    if raw and raw.strip():
        try:
            v = float(raw.strip())
            if 0.0 < v < 1.0:
                return v
        except ValueError:
            pass
    return None


STATE_FILE = ROOT / "data" / "auto_retrain_state.json"
CHECK_INTERVAL_SEC = int(os.getenv("AUTO_RETRAIN_INTERVAL_SECONDS", str(6 * 3600)))
DEFAULT_INTERVAL_HOURS = os.getenv("AUTO_RETRAIN_INTERVAL_HOURS")
if DEFAULT_INTERVAL_HOURS:
    try:
        CHECK_INTERVAL_SEC = int(float(DEFAULT_INTERVAL_HOURS) * 3600)
    except Exception:
        pass
MIN_NEW_SIGNALS = 5  # มีสัญญาณจริงใหม่ (resolved) ≥ นี้จึงเริ่มเทรน
# อายุสูงสุดของ CSV cache ก่อนเทรน — เก่าเกินนี้ให้ refresh จาก Deriv ก่อน (ปิดช่อง
# "CSV cache ค้างเป็นเดือน → โมเดลเทรนบนข้อมูลเก่า" เคสจริง VPS: โมเดลค้าง 117 วัน)
CSV_MAX_AGE_HOURS = float(os.getenv("AUTO_RETRAIN_CSV_MAX_AGE_HOURS", "24"))
# อายุโมเดลสูงสุด (วัน) — เกินนี้ให้เทรนตามเวลา แม้ยังไม่มีสัญญาณใหม่พอ
# (ปิดช่อง deadlock: โมเดลยิงน้อย → สัญญาณใหม่ไม่ถึง min_new_signals → ไม่มีวัน retrain
#  เคสจริง VPS: ค้างรุ่น 30 พ.ย. เพราะยิง ~1 ไม้/สัปดาห์ — log "ยังไม่พอ (3/10)" ทุก 6 ชม.)
# ตั้ง 0 เพื่อปิด trigger เวลา (กลับไปนับสัญญาณอย่างเดียวเหมือนพฤติกรรมเดิม)
AUTO_RETRAIN_MAX_AGE_DAYS = float(os.getenv("AUTO_RETRAIN_MAX_AGE_DAYS", "3"))

# ── Setup-context features (Hybrid): ML เรียนรู้บริบทเดียวกับ Rule-Based ──
# (SETUP_FEATURE_COLUMNS / flatten_setup_dict import จาก setup_features.py)
# 10 checklist ใน details ของ score_setup → flatten เป็นคอลัมน์ตัวเลข


def load_setup_features(timeframe: str = "M5") -> pd.DataFrame:
    """ดึง setup_scores ทั้งหมด → DataFrame[index=ts, columns=setup features]
    (index เป็น bar time — ใช้ merge_asof กับราคา M5 ได้)"""
    setup_db.init_setup_db()
    rows = setup_db.fetch_setup_scores_range(timeframe, symbol="frxXAUUSD")
    if not rows:
        return pd.DataFrame(columns=SETUP_FEATURE_COLUMNS)
    recs = []
    for r in rows:
        rec = flatten_setup_dict(r)
        rec["ts"] = pd.to_datetime(r["ts"], utc=True)
        recs.append(rec)
    df = pd.DataFrame(recs).set_index("ts").sort_index()
    return df[SETUP_FEATURE_COLUMNS].drop_duplicates(keep="last")


try:
    import lightgbm as lgb

    HAS_LGB = True
except ImportError:
    HAS_LGB = False
    from sklearn.ensemble import HistGradientBoostingClassifier as _HG

from sklearn.metrics import roc_auc_score  # noqa: E402


def _load_prices_from_db(symbol: str = "frxXAUUSD", limit: int = 50000) -> pd.DataFrame:
    """ดึงแท่งราคา M1 ล่าสุดจากตาราง prices ใน bot.db (ข้อมูลสด — setup_feed อัปเดตทุก poll)

    ตาราง prices เก็บได้สูงสุด MAX_PRICE_ROWS (50,000) แถว/symbol ≈ 34 วันของแท่ง M1
    — ใช้เป็นแหล่งข้อมูลหลักล่าสุด เพราะ CSV cache ใน data/ จะค้างเมื่อไม่มีใครเขียนทับ
    """
    empty = pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    try:
        conn = db.get_conn()
        rows = conn.execute(
            """SELECT ts, open, high, low, close FROM prices
               WHERE symbol = ? ORDER BY ts DESC LIMIT ?""",
            (symbol, limit),
        ).fetchall()
        conn.close()
    except Exception as e:
        print(f"  [auto_retrain] อ่าน prices จาก DB ไม่สำเร็จ → ข้าม ({e})")
        return empty

    if not rows:
        return empty

    recs = []
    for r in rows:
        try:
            ts = pd.to_datetime(r["ts"], errors="coerce", utc=True)
            if ts is pd.NaT or pd.isna(ts):
                continue
            o, h, lo, c = (
                float(r["open"]),
                float(r["high"]),
                float(r["low"]),
                float(r["close"]),
            )
        except Exception:
            continue
        recs.append((ts, o, h, lo, c))

    if not recs:
        return empty
    df = pd.DataFrame(recs, columns=["datetime", "open", "high", "low", "close"])
    df = df.set_index("datetime")
    df["volume"] = 0.0
    return df[~df.index.duplicated(keep="last")]


def _load_price_data(data_dir: Path | None = None) -> pd.DataFrame:
    """รวมข้อมูล M5 จาก CSV/cache ของ symbol เดียว (TRAIN_SYMBOL) + ตาราง prices ใน DB

    🛡️ symbol lock: เดิมลิสต์มี deriv_R_100_60s.csv เป็นตัวสำรอง ทำให้ข้อมูล R_100 (~600)
    ถูก concat ต่อท้าย XAUUSD (~4,000) → ซีรีส์กระโดด 85% ที่ปลายชุด = feature เพี้ยน
    ตอนนี้สร้างชื่อไฟล์จาก TRAIN_SYMBOL เท่านั้น + ตรวจระดับราคาต่อไฟล์ (PRICE_LEVEL_TOL)
    เทียบกับราคาอ้างอิง (median ของ DB ถ้ามี, ไม่งั้นไฟล์แรก) — ต่างเกิน 1.5× จะข้ามพร้อมเตือน

    🛡️ กันแถวขยะ CSV: เดิม parse_dates=["datetime"] ตรง ๆ — ถ้าไฟล์มีแถวเสียแม้แถวเดียว
    (เช่น เคสจริงบน VPS: แถว "0" ใน deriv_R_100_60s.csv ตั้งแต่ 10 ต.ค. 2026) index จะกลายเป็น
    object แล้ว `df.index.tz` crash เป็น AttributeError → auto_retrain ตายทุกรอบ
    → ตอนนี้ coerce เป็น NaT แล้ว dropna ทิ้งเอง + ตัวเลขเพี้ยนก็ถูกกรองด้วย to_numeric
    """
    data_dir = data_dir or ROOT / "data"
    candidate_names = [
        f"deriv_{TRAIN_SYMBOL}_60s_60d.csv",
        f"deriv_{TRAIN_SYMBOL}_60s_90d.csv",
        f"deriv_{TRAIN_SYMBOL}_60s.csv",
        f"deriv_{TRAIN_SYMBOL}_300s_120d.csv",
        f"deriv_{TRAIN_SYMBOL}_300s.csv",
    ]
    candidates = [data_dir / name for name in candidate_names]
    # โหลด DB ก่อน — ใช้เป็นราคาอ้างอิงของ symbol (DB ถูกกรองด้วย symbol อยู่แล้ว)
    df_db = _load_prices_from_db(TRAIN_SYMBOL)
    price_reference: float | None = float(df_db["close"].median()) if not df_db.empty else None
    if not df_db.empty:
        print(f"  [auto_retrain] ราคาอ้างอิงจาก DB: {price_reference:,.2f}")

    parts = []
    for p in candidates:
        if not p.exists():
            continue
        try:
            raw_csv = pd.read_csv(p)
        except Exception as e:
            print(f"  [auto_retrain] อ่าน {p.name} ไม่สำเร็จ → ข้าม ({e})")
            continue
        if raw_csv.empty or "datetime" not in raw_csv.columns:
            continue
        ts = pd.to_datetime(raw_csv["datetime"], errors="coerce", utc=True)
        raw_csv["datetime"] = ts
        raw_csv = raw_csv.dropna(subset=["datetime"])
        for col in ("open", "high", "low", "close", "volume"):
            if col not in raw_csv.columns:
                raw_csv[col] = 0.0
            else:
                raw_csv[col] = pd.to_numeric(raw_csv[col], errors="coerce")
        raw_csv = raw_csv.dropna(subset=["open", "high", "low", "close"])
        if raw_csv.empty:
            continue
        df = raw_csv.set_index("datetime")
        df = df[["open", "high", "low", "close", "volume"]].astype(float)
        median_price = float(df["close"].median())
        if price_reference is None:
            price_reference = median_price
            print(f"  [auto_retrain] ราคาอ้างอิงจาก {p.name}: {median_price:,.2f}")
        elif (
            median_price > price_reference * PRICE_LEVEL_TOL
            or median_price < price_reference / PRICE_LEVEL_TOL
        ):
            print(
                f"  [auto_retrain] ⚠️ ข้าม {p.name}: median {median_price:,.2f}"
                f" ต่างจาก {price_reference:,.2f} เกิน {PRICE_LEVEL_TOL:g}×"
                " (สงสัยคนละ symbol)"
            )
            continue
        parts.append(df)
        print(f"  [auto_retrain] ใช้ข้อมูล {p.name} → {len(df)} แท่ง")

    # DB prices (ข้อมูลสดจาก setup_feed) ใส่ท้ายสุดเพื่อให้ทับแท่งซ้ำตอน dedupe keep="last"
    if not df_db.empty:
        parts.append(df_db)
        print(f"  [auto_retrain] ใช้ข้อมูล DB prices → {len(df_db)} แท่ง")

    if not parts:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

    raw = pd.concat(parts).sort_index()
    raw = raw[~raw.index.duplicated(keep="last")]

    # resample → M5 (ถ้ามี M1 ให้รวมเป็น M5; ข้อมูล R_100 = 1m)
    rule = "5min"
    o = raw["open"].resample(rule, label="left", closed="left").first()
    h = raw["high"].resample(rule, label="left", closed="left").max()
    lo = raw["low"].resample(rule, label="left", closed="left").min()
    c = raw["close"].resample(rule, label="left", closed="left").last()
    v = raw["volume"].resample(rule, label="left", closed="left").sum()
    out = pd.concat([o, h, lo, c, v], axis=1).dropna()
    out.columns = ["open", "high", "low", "close", "volume"]
    print(f"  [auto_retrain] resample → M5: {len(out)} แท่ง")
    if len(out) < 1000:
        print(
            "  [auto_retrain] ⚠️ ข้อมูลน้อยผิดปกติ (<1,000 แท่ง)"
            " — ตรวจ symbol/ไฟล์ก่อนเทรน (ดู scripts/diagnostics/ml_audit.py)"
        )
    return out


def _load_real_signals() -> list[dict]:
    """อ่าน ml_signals ที่มีผลจริง (WIN/LOSE) + features_json (ตอนยิง)"""
    db.init_db()
    rows = db.fetch_recent_ml_signals(limit=5000)
    out = []
    for r in rows:
        if r.get("result") not in ("WIN", "LOSE"):
            continue
        fjson = r.get("features_json")
        if not fjson:
            continue
        try:
            feats = json.loads(fjson)
        except Exception:
            continue
        if not feats:
            continue
        out.append(
            {
                "signal_time": pd.to_datetime(r["signal_time"]),
                "timeframe": r.get("timeframe", "M5"),
                "direction": r.get("direction"),
                "result": r.get("result"),
                "features": feats,
                "confidence": r.get("confidence"),
            }
        )
    return out


def _make_model():
    if HAS_LGB:
        return lgb.LGBMClassifier(
            n_estimators=300,
            learning_rate=0.03,
            num_leaves=15,
            max_depth=4,
            min_child_samples=50,
            subsample=0.8,
            colsample_bytree=0.8,
            reg_alpha=0.1,
            reg_lambda=0.1,
            random_state=42,
            verbosity=-1,
        )
    return _HG(
        max_iter=300,
        learning_rate=0.03,
        max_depth=4,
        min_samples_leaf=50,
        l2_regularization=0.1,
        random_state=42,
    )


def _trade_outcome(row_ts, direction, df_tf, hold_bars):
    loc = df_tf.index.get_indexer([row_ts], method="nearest")[0]
    entry = float(df_tf["close"].iloc[loc])
    exit_i = loc + hold_bars
    if exit_i >= len(df_tf):
        return None
    exit_px = float(df_tf["close"].iloc[exit_i])
    win = (exit_px > entry) if direction == "CALL" else (exit_px < entry)
    return {"entry": entry, "exit": exit_px, "result": "WIN" if win else "LOSE"}


def _evaluate_proba_trades(
    feat: pd.DataFrame,
    idx: pd.Index,
    proba_up: np.ndarray,
    threshold: float,
    horizon: int,
) -> dict:
    """จำลองเทรดจาก probability บน index ที่กำหนด → n/wins/net/winrate"""
    n = 0
    wins = 0
    if len(idx) < 2:
        return {"n": 0, "wins": 0, "winrate_pct": 0.0, "net_units": 0.0}
    bar_sec = (feat.index[1] - feat.index[0]).total_seconds()
    last_trade_ts = None
    for j, ts in enumerate(idx):
        prob_up = float(proba_up[j])
        prob_down = 1.0 - prob_up
        best = max(prob_up, prob_down)
        if best < threshold:
            continue
        if last_trade_ts is not None and bar_sec > 0:
            bars_since = (ts - last_trade_ts).total_seconds() / bar_sec
            if bars_since < horizon:
                continue
        direction = "CALL" if prob_up >= prob_down else "PUT"
        out = _trade_outcome(ts, direction, feat, horizon)
        last_trade_ts = ts
        if out is not None:
            n += 1
            wins += 1 if out["result"] == "WIN" else 0
    wr = wins / n * 100 if n else 0.0
    net = wins * 0.82 - (n - wins) * 1.0 if n else 0.0
    return {
        "n": n,
        "wins": wins,
        "winrate_pct": round(wr, 2),
        "net_units": round(net, 2),
    }


def _evaluate_holdout(
    feat_df: pd.DataFrame,
    X_full: pd.DataFrame,
    y_full: pd.Series,
    threshold: float,
    horizon: int,
) -> dict | None:
    """ประเมินผู้สมัครบนช่วงท้าย (holdout) ที่ไม่ถูกใช้เลือก threshold"""
    n = len(X_full)
    cut = int(n * (1.0 - HOLDOUT_FRAC))
    if cut < MIN_TRAIN or n - cut < 20:
        return None
    X_tr, y_tr = X_full.iloc[:cut], y_full.iloc[:cut]
    X_te, y_te = X_full.iloc[cut:], y_full.iloc[cut:]
    val_cut = int(len(X_tr) * 0.9)
    X_fit, y_fit = X_tr.iloc[:val_cut], y_tr.iloc[:val_cut]
    X_val, y_val = X_tr.iloc[val_cut:], y_tr.iloc[val_cut:]
    model = _make_model()
    if HAS_LGB and len(X_val) >= 10 and y_val.nunique() >= 2:
        model.fit(
            X_fit,
            y_fit,
            eval_set=[(X_val, y_val)],
            callbacks=[lgb.early_stopping(30, verbose=False)],
        )
    else:
        model.fit(X_tr, y_tr)
    proba = model.predict_proba(X_te)[:, 1]
    metrics = _evaluate_proba_trades(feat_df, X_te.index, proba, threshold, horizon)
    auc_test = None
    try:
        if y_te.nunique() >= 2:
            auc_test = round(float(roc_auc_score(y_te, proba)), 4)
    except Exception:
        auc_test = None
    metrics.update(
        {
            "auc_test": auc_test,
            "n_train": int(len(X_tr)),
            "n_test_rows": int(len(X_te)),
            "holdout_start": str(X_te.index[0]) if len(X_te) else None,
            "holdout_end": str(X_te.index[-1]) if len(X_te) else None,
        }
    )
    return metrics


def _walkforward_with_real(
    feat: pd.DataFrame,
    X_full,
    y_full,
    horizon: int,
    real_signals: list[dict],
    conf_grid: list[float] | None = None,
) -> dict:
    """Walk-forward + ผสานสัญญาณจริงเป็น feedback weight
    คืน dict {threshold: {n, wins, net_units, winrate_pct}, _auc_avg}"""
    grid = sorted({round(float(c), 6) for c in (conf_grid or CONF_GRID)})
    n = len(feat)
    kfold = 6
    fold_edges = np.linspace(0, n, kfold + 1, dtype=int)
    if fold_edges[1] < MIN_TRAIN:
        fold_edges[1] = MIN_TRAIN

    results: dict = {c: {"n": 0, "wins": 0} for c in grid}
    aucs = []

    for k in range(1, kfold):
        tr_end = fold_edges[k]
        te_start = fold_edges[k]
        te_end = fold_edges[k + 1] if k + 1 < kfold else n
        if te_end - te_start < 20:
            continue

        tr_idx = feat.index[:tr_end]
        X_tr = X_full.loc[X_full.index.intersection(tr_idx)]
        y_tr = y_full.loc[y_full.index.intersection(tr_idx)]
        if len(X_tr) < MIN_TRAIN or y_tr.nunique() < 2:
            continue

        cut = int(len(X_tr) * 0.9)
        X_val, y_val = X_tr.iloc[cut:], y_tr.iloc[cut:]
        X_tr_f, y_tr_f = X_tr.iloc[:cut], y_tr.iloc[:cut]

        sw = np.ones(len(X_tr_f))
        hit = 0
        bar_sec = (feat.index[1] - feat.index[0]).total_seconds()
        for s in real_signals:
            if s["timeframe"] != "M5":
                continue
            # label จากผลจริง (WIN=1) — แทรกเป็นตัวอย่าง train ใน window นั้น
            near = (X_tr_f.index - s["signal_time"]).total_seconds()
            mask = (near >= 0) & (near <= 3 * bar_sec)
            if mask.any():
                sw[mask] *= 2.0
                hit += 1
        if hit:
            print(f"    [fold {k}] feedback จากสัญญาณจริง {hit} ตัวอย่าง")

        model = _make_model()
        if HAS_LGB:
            model.fit(
                X_tr_f,
                y_tr_f,
                sample_weight=sw,
                eval_set=[(X_val, y_val)],
                callbacks=[lgb.early_stopping(30, verbose=False)],
            )
        else:
            model.fit(X_tr_f, y_tr_f, sample_weight=sw)

        proba_val = model.predict_proba(X_val)[:, 1]
        try:
            aucs.append(roc_auc_score(y_val, proba_val))
        except ValueError:
            pass

        te_idx = feat.index[te_start:te_end]
        X_te = X_full.loc[X_full.index.intersection(te_idx)]
        if X_te.empty:
            continue
        proba = model.predict_proba(X_te)[:, 1]
        X_te_idx = X_te.index

        last_trade_ts = None
        for j, ts in enumerate(X_te_idx):
            prob_up = float(proba[j])
            prob_down = 1.0 - prob_up
            best = max(prob_up, prob_down)
            if best < min(grid):
                continue
            if last_trade_ts is not None:
                bars_since = (ts - last_trade_ts).total_seconds() / bar_sec
                if bars_since < horizon:
                    continue
            direction = "CALL" if prob_up >= prob_down else "PUT"
            for c in grid:
                if best >= c:
                    out = _trade_outcome(ts, direction, feat, horizon)
                    if out is not None:
                        results[c]["n"] += 1
                        results[c]["wins"] += 1 if out["result"] == "WIN" else 0
            last_trade_ts = ts

    summary = {}
    for c, r in results.items():
        n = r["n"]
        wr = r["wins"] / n * 100 if n else 0.0
        net = r["wins"] * 0.82 - (n - r["wins"]) * 1.0 if n else 0.0
        summary[c] = {
            "n": n,
            "wins": r["wins"],
            "winrate_pct": round(wr, 2),
            "net_units": round(net, 2),
            "breakeven": round(1 / 1.82 * 100, 2),
        }
    summary["_auc_avg"] = round(float(np.nanmean(aucs)), 4) if aucs else None
    return {"summary": summary}


def _refresh_stale_csv() -> bool:
    """refresh CSV cache ของ TRAIN_SYMBOL ถ้าไม่มีไฟล์เลย หรือใหม่สุดเก่าเกิน CSV_MAX_AGE_HOURS

    ใช้ backfill ของระบบหลัก (เดียวกับที่ใช้ตอนเทรนเข้า VPS) — เขียนทับ
    data/deriv_{TRAIN_SYMBOL}_60s.csv แล้วรวมของเก่าให้เอง
    network พัง = log แล้วใช้ของเดิมต่อ (ไม่ทำให้รอบเทรนตาย) — คืน True เมื่อได้ refresh"""
    data_dir = ROOT / "data"
    candidates = [
        data_dir / f"deriv_{TRAIN_SYMBOL}_60s.csv",
        data_dir / f"deriv_{TRAIN_SYMBOL}_60s_60d.csv",
        data_dir / f"deriv_{TRAIN_SYMBOL}_60s_90d.csv",
        data_dir / f"deriv_{TRAIN_SYMBOL}_300s.csv",
    ]
    newest = 0.0
    for p in candidates:
        try:
            if p.exists():
                newest = max(newest, p.stat().st_mtime)
        except OSError:
            continue

    if newest > 0 and (time.time() - newest) < CSV_MAX_AGE_HOURS * 3600:
        return False  # ข้อมูลยังสดอยู่ — ไม่ต้อง refresh

    if newest > 0:
        age_h = (time.time() - newest) / 3600
        print(
            f"  [auto_retrain] CSV cache เก่า {age_h:.1f} ชม. (เกิน {CSV_MAX_AGE_HOURS:g})"
            " → refresh จาก Deriv ก่อนเทรน"
        )
    else:
        print("  [auto_retrain] ไม่มี CSV cache → ดึงจาก Deriv ก่อนเทรน")

    try:
        from backend.data_feed.backfill import backfill

        backfill(symbol=TRAIN_SYMBOL, granularity=60, days=14)
        return True
    except Exception as e:
        print(f"  [auto_retrain] ⚠️ refresh CSV ไม่สำเร็จ ({e}) — ใช้ข้อมูลเดิมเทรนต่อ")
        return False


def run_auto_retrain(min_new_signals: int = 5) -> dict:
    """ตรวจเงื่อนไข → เทรนใหม่ → เทียบกับโมเดล production → ทับถ้าดีกว่า
    คืน dict สำหรับ supervisor/log"""
    print("=== Auto-Retrain Loop เริ่มทำงาน ===")

    real = _load_real_signals()
    real_m5 = [s for s in real if s["timeframe"] == "M5"]
    print(f"  สัญญาณจริงทั้งหมด: {len(real)} (M5: {len(real_m5)})")

    if len(real_m5) < MIN_REAL_SIGNALS:
        msg = (
            f"  ⏸️ มีสัญญาณจริง {len(real_m5)}/{MIN_REAL_SIGNALS} ยังไม่พอเทรนอัตโนมัติ "
            f"— เก็บข้อมูลก่อน (เหลืออีก {MIN_REAL_SIGNALS - len(real_m5)} ไม้)"
        )
        print(msg)
        return {
            "trained": False,
            "reason": "not_enough_signals",
            "n_real_m5": len(real_m5),
            "msg": msg,
        }

    _refresh_stale_csv()
    df_tf = _load_price_data()
    if len(df_tf) < 200:
        msg = "  ⏸️ ข้อมูลราคา M5 ในเครื่องไม่พอ (น้อยกว่า 200 แท่ง) — ข้ามเทรน"
        print(msg)
        return {"trained": False, "reason": "not_enough_price", "msg": msg}

    from backend.ml_forecaster.features_v2 import build_features_v2

    feat_df = build_features_v2(df_tf)

    y = pd.Series(np.nan, index=feat_df.index)
    future_close = feat_df["close"].shift(-HORIZON_M5)
    delta = future_close - feat_df["close"]
    thr = feat_df["atr"] * DEADZONE
    y[delta > thr] = 1
    y[delta < -thr] = 0

    X = feat_df[FEATURE_COLUMNS_V2]
    valid = X.notna().all(axis=1) & y.notna()
    X_full, y_full = X[valid], y[valid]

    # ── Hybrid: merge setup-context features (10 checklist + score/direction/tier)
    # ML เรียนบริบทเดียวกับ Rule-Based ที่ชนะ 59% — ไม่ใช่แค่ราคาล้วน
    setup_feats = load_setup_features(timeframe="M5")
    if not setup_feats.empty and len(X_full):
        merged = pd.merge_asof(
            X_full.sort_index(),
            setup_feats.sort_index(),
            left_index=True,
            right_index=True,
            direction="backward",
            tolerance=pd.Timedelta(minutes=6),
        )
        n_hit = merged[SETUP_FEATURE_COLUMNS].notna().sum().sum()
        merged[SETUP_FEATURE_COLUMNS] = merged[SETUP_FEATURE_COLUMNS].fillna(0.0)
        X_full = merged
        print(
            f"  [Hybrid] ผสาน setup features เข้า dataset: {n_hit} ค่า ({len(setup_feats)} แถว setup)"
        )

    MODEL_FEATURES = list(FEATURE_COLUMNS_V2)
    if not setup_feats.empty:
        MODEL_FEATURES = list(X_full.columns)
    MODEL_FEATURES = [c for c in MODEL_FEATURES if c in X_full.columns]

    print(
        f"  Dataset M5: {len(X_full)} แถว | {df_tf.index[0]} → {df_tf.index[-1]} "
        f"| features: {len(MODEL_FEATURES)} (price+setup)"
    )
    fixed_conf = _fixed_threshold()
    eval_grid = [fixed_conf] if fixed_conf is not None else list(CONF_GRID)
    policy_txt = (
        f"fixed env ML_CONF_THRESHOLD={fixed_conf}"
        if fixed_conf is not None
        else "เลือกจาก CONF_GRID ตาม chosen_conf ของโมเดล"
    )
    print(f"  นโยบาย threshold: {policy_txt}")
    res = _walkforward_with_real(feat_df, X_full, y_full, HORIZON_M5, real_m5, conf_grid=eval_grid)

    print("\n" + "=" * 70)
    print(f"  Walk-Forward AUC_avg = {res['summary']['_auc_avg']}")
    print(f"  {'Conf':>6} | {'n':>4} | {'Winrate':>8} | {'Net(0.82)':>10}")
    print("  " + "-" * 45)
    for c in eval_grid:
        s = res["summary"][c]
        print(f"  {c:>6.2f} | {s['n']:>4} | {s['winrate_pct']:>7.2f}% | {s['net_units']:>+10.2f}")

    # ── เทียบกับโมเดลปัจจุบัน ──
    best_c, best_s = None, None
    for c in eval_grid:
        s = res["summary"][c]
        if s["n"] < MIN_SIGNALS_PER_CONF:
            continue
        if s["winrate_pct"] > (1 / 1.82 * 100) and s["net_units"] > 0:
            if best_s is None or s["net_units"] > best_s["net_units"]:
                best_c, best_s = c, s

    if best_c is None:
        msg = f"  ⏸️ ไม่พบ threshold ที่ทำกำไรบน walk-forward ({policy_txt}) — ไม่แตะ production"
        print(msg)
        try:
            _now = pd.Timestamp.now(tz="UTC")
            db.register_model(
                model_key="M5",
                version="wf_" + _now.strftime("%Y%m%d_%H%M%S"),
                trained_at=_now.isoformat(),
                horizon=HORIZON_M5,
                n_rows=len(X_full),
                auc_val=res["summary"]["_auc_avg"],
                auc_test=None,
                chosen_conf=None,
                feature_set="v2_meanrev+setup_context",
                note=(
                    "REJECTED — ไม่มี threshold ทำกำไรบน walk-forward "
                    f"({policy_txt}; ไม่แตะ production)"
                ),
            )
        except Exception as _e:
            print(f"  registry error: {_e}")
        return {
            "trained": False,
            "reason": "no_profitable_conf",
            "summary": res["summary"],
            "msg": msg,
        }

    print(
        f"\n  ✅ เลือก conf={best_c} winrate={best_s['winrate_pct']}% "
        f"net={best_s['net_units']} (n={best_s['n']})"
    )

    # ── Holdout gate (ท่อนท้ายไม่ถูกใช้เลือก threshold) ──
    holdout = _evaluate_holdout(feat_df, X_full, y_full, float(best_c), HORIZON_M5)
    holdout_reasons: list[str] = []
    if holdout is None:
        holdout_reasons.append("ข้อมูล holdout ไม่พอ")
    else:
        print(
            f"  Holdout: n={holdout['n']} winrate={holdout['winrate_pct']}% "
            f"net={holdout['net_units']:+.2f} auc_test={holdout.get('auc_test')} "
            f"(rows={holdout['n_train']}/{holdout['n_test_rows']})"
        )
        if holdout["n"] < HOLDOUT_MIN_N:
            holdout_reasons.append(f"n={holdout['n']} < {HOLDOUT_MIN_N}")
        if holdout["winrate_pct"] < HOLDOUT_MIN_WINRATE:
            holdout_reasons.append(f"winrate={holdout['winrate_pct']}% < {HOLDOUT_MIN_WINRATE}%")
        if holdout["net_units"] <= 0:
            holdout_reasons.append(f"net={holdout['net_units']:+.2f} <= 0")
        auc_t = holdout.get("auc_test")
        if auc_t is None or auc_t < HOLDOUT_MIN_AUC:
            holdout_reasons.append(f"auc_test={auc_t} < {HOLDOUT_MIN_AUC}")
    if holdout_reasons:
        reason_txt = "; ".join(holdout_reasons)
        msg = f"  ⏸️ holdout ไม่ผ่าน ({reason_txt}) — ไม่แตะ production"
        print(msg)
        try:
            _now = pd.Timestamp.now(tz="UTC")
            db.register_model(
                model_key="M5",
                version="wf_" + _now.strftime("%Y%m%d_%H%M%S"),
                trained_at=_now.isoformat(),
                horizon=HORIZON_M5,
                n_rows=len(X_full),
                auc_val=res["summary"]["_auc_avg"],
                auc_test=(holdout or {}).get("auc_test"),
                chosen_conf=None,
                feature_set="v2_meanrev+setup_context",
                note=(f"REJECTED — holdout ไม่ผ่าน ({reason_txt}; {policy_txt}; ไม่แตะ production)"),
            )
        except Exception as _e:
            print(f"  registry error: {_e}")
        return {
            "trained": False,
            "reason": "holdout_failed",
            "reasons": holdout_reasons,
            "holdout": holdout,
            "summary": res["summary"],
            "msg": msg,
        }

    # ── เทรนโมเดล production ใหม่ด้วยชุดข้อมูลทั้งหมด ──
    final_model = _make_model()
    if HAS_LGB:
        cut = int(len(X_full) * 0.9)
        X_val, y_val = X_full.iloc[cut:], y_full.iloc[cut:]
        final_model.fit(
            X_full,
            y_full,
            eval_set=[(X_val, y_val)],
            callbacks=[lgb.early_stopping(30, verbose=False)],
        )
    else:
        final_model.fit(X_full, y_full)

    import joblib

    old = None
    old_path = model_store.resolve_path(ACTIVE_FILENAME_M5)
    if old_path.exists():
        try:
            old = joblib.load(old_path)
            print(
                f"  โมเดลเดิม: version={old.get('version')} conf={old.get('chosen_conf')} "
                f"auc_test={old.get('auc_test')} path={old_path}"
            )
        except Exception:
            old = None

    now_ts = pd.Timestamp.now(tz="UTC")
    ver = "auto_" + now_ts.strftime("%Y%m%d_%H%M%S")
    bundle = {
        "model": final_model,
        "features": MODEL_FEATURES,
        "horizon": HORIZON_M5,
        "deadzone_atr_mult": DEADZONE,
        "chosen_conf": float(best_c),
        "auc_val": res["summary"]["_auc_avg"],
        "auc_test": holdout.get("auc_test"),
        "holdout_n": holdout["n"],
        "holdout_winrate_pct": holdout["winrate_pct"],
        "holdout_net_units": holdout["net_units"],
        "holdout_start": holdout.get("holdout_start"),
        "holdout_end": holdout.get("holdout_end"),
        "n_rows": len(X_full),
        "n_real_signals": len(real_m5),
        "n_setup_features": len(SETUP_FEATURE_COLUMNS) if "setup_feats" in dir() else 0,
        "version": ver,
        "feature_set": "v2_meanrev+setup_context",
        "conf_grid": eval_grid,
        "threshold_policy": policy_txt,
        "retrained_at": now_ts.isoformat(),
        "note": "auto_retrain — เรียนรู้จากสัญญาณจริง + setup context (Hybrid)",
    }
    saved_path = model_store.save_model_bundle(ACTIVE_FILENAME_M5, bundle)
    model_hash = model_store.sha256_file(saved_path)
    print(f"  💾 บันทึก {ACTIVE_FILENAME_M5} → {saved_path} (conf={best_c})")

    try:
        db.register_model(
            model_key="M5",
            version=ver,
            trained_at=now_ts.isoformat(),
            horizon=HORIZON_M5,
            n_rows=len(X_full),
            auc_val=res["summary"]["_auc_avg"],
            auc_test=holdout.get("auc_test"),
            chosen_conf=float(best_c),
            feature_set="v2_meanrev+setup_context",
            note=(
                f"ACCEPTED → production (conf {best_c} · WF winrate "
                f"{best_s['winrate_pct']}% net {best_s['net_units']:.2f} n={best_s['n']} · "
                f"holdout n={holdout['n']} WR {holdout['winrate_pct']}% net "
                f"{holdout['net_units']:+.2f} AUC {holdout.get('auc_test')} · {policy_txt})"
            ),
            is_active=1,
            model_hash=model_hash,
            artifact=str(saved_path),
        )
    except Exception as _e:
        print(f"  registry error: {_e}")

    msg = (
        f"🤖 [AUTO-RETRAIN] ML model_m5 อัปเดตแล้ว\n"
        f"• สัญญาณจริง: {len(real_m5)} ไม้ | Dataset: {len(X_full)} แถว\n"
        f"• Walk-forward AUC: {res['summary']['_auc_avg']}\n"
        f"• เลือก conf {best_c} → winrate {best_s['winrate_pct']}% "
        f"net {best_s['net_units']:.2f} (n={best_s['n']})\n"
        f"• Holdout: n={holdout['n']} WR {holdout['winrate_pct']}% "
        f"net {holdout['net_units']:+.2f} AUC {holdout.get('auc_test')}\n"
        f"• นโยบาย: {policy_txt}\n"
        f"• model เดิม: {old.get('version') if old else 'N/A'} | ไฟล์: {saved_path.name}"
    )
    try:
        ok = send_telegram(msg)
        print(f"  Telegram: {'ส่งสำเร็จ' if ok else 'ส่งไม่สำเร็จ'}")
    except Exception as e:
        print(f"  Telegram error: {e}")

    return {
        "trained": True,
        "reason": "ok",
        "chosen_conf": best_c,
        "winrate_pct": best_s["winrate_pct"],
        "net_units": best_s["net_units"],
        "n_signals": best_s["n"],
        "auc": res["summary"]["_auc_avg"],
        "holdout": holdout,
        "n_real": len(real_m5),
        "summary": res["summary"],
        "model_path": str(saved_path),
        "model_hash": model_hash,
        "msg": msg,
    }


def _count_resolved_since(last_id: int) -> tuple[int, int]:
    """นับ ml_signals ที่มี result (WIN/LOSE) + features_json หลัง id ที่ให้
    คืน: (ทั้งหมด, ที่เป็น M5)"""
    db.init_db()
    conn = db.get_conn()
    rows = conn.execute(
        """SELECT id, timeframe FROM ml_signals
           WHERE result IN ('WIN','LOSE') AND features_json IS NOT NULL
             AND features_json != '' AND id > ?""",
        (last_id,),
    ).fetchall()
    conn.close()
    total = len(rows)
    m5 = sum(1 for r in rows if r["timeframe"] == "M5")
    return total, m5


def _load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"last_id": 0, "last_run": None}


def _state_age_days(last_run, now=None) -> float | None:
    """อายุ (วัน) ตั้งแต่ retrain ล่าสุดจาก state['last_run'] (ISO 8601) —
    None ถ้าไม่มีค่า/อ่านไม่ได้ (= ระบบใหม่ ยังไม่เคยเทรนผ่าน loop)"""
    if not last_run:
        return None
    try:
        then = pd.Timestamp(last_run)
        if then.tzinfo is None:
            then = then.tz_localize("UTC")
        ref = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
        return max((ref - then).total_seconds(), 0.0) / 86400.0
    except Exception:
        return None


def _retrain_due(state: dict, total: int, min_new_signals: int, max_age_days: float, now=None):
    """(ควรเทรน?, เหตุผล) — trigger 2 ทาง: จำนวนสัญญาณใหม่ ('new_signals') หรือ
    อายุโมเดลเกินเกณฑ์เวลา ('age') — ตัวไหนมาก่อนใช้ตัวนั้น"""
    if total >= min_new_signals:
        return True, "new_signals"
    if max_age_days > 0:
        age_days = _state_age_days(state.get("last_run"), now=now)
        if age_days is None or age_days >= max_age_days:
            return True, "age"
    return False, "not_due"


def _save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def _sync_active_registry() -> list[dict]:
    """ประสาน registry กับไฟล์โมเดล production จริง (persisted volume → legacy)"""
    import joblib

    out: list[dict] = []
    for key, fname in (("M1", "model_m1.joblib"), ("M5", ACTIVE_FILENAME_M5)):
        path = model_store.resolve_path(fname)
        if not path.exists():
            continue
        try:
            bundle = joblib.load(path)
        except Exception:
            continue
        if not isinstance(bundle, dict):
            continue
        version = str(bundle.get("version") or fname)
        mtime_iso = pd.Timestamp(path.stat().st_mtime, unit="s", tz="UTC").isoformat()
        meta = {
            "trained_at": bundle.get("retrained_at") or mtime_iso,
            "horizon": bundle.get("horizon"),
            "n_rows": bundle.get("n_rows"),
            "auc_val": bundle.get("auc_val"),
            "auc_test": bundle.get("auc_test"),
            "chosen_conf": bundle.get("chosen_conf"),
            "feature_set": bundle.get("feature_set"),
            "note": f"ACTIVE — โมเดลที่กำลังใช้งาน ({fname})",
        }
        mhash = model_store.sha256_file(path)
        try:
            db.mark_model_active(
                key,
                version,
                model_hash=mhash,
                artifact=str(path),
                meta=meta,
            )
        except Exception as _e:
            print(f"[auto_retrain] sync active registry error ({key}): {_e}")
        out.append(
            {
                "model_key": key,
                "version": version,
                "path": str(path),
                "model_hash": mhash,
                "chosen_conf": meta["chosen_conf"],
            }
        )
    return out


def _maybe_rollback() -> dict | None:
    """Rollback อัตโนมัติ: 100 ไม้ M5 ล่าสุด WR < 50% หรือ net ติดลบ → คืนไฟล์ .prev"""
    if not model_store.prev_path(ACTIVE_FILENAME_M5).exists():
        return None
    try:
        rows = db.fetch_recent_ml_signals(limit=max(ROLLBACK_MIN_TRADES * 3, 100))
    except Exception:
        return None
    resolved = [
        r
        for r in rows
        if str(r.get("timeframe") or "M5") == "M5" and r.get("result") in ("WIN", "LOSE")
    ][:ROLLBACK_MIN_TRADES]
    n = len(resolved)
    if n < ROLLBACK_MIN_TRADES:
        return None
    wins = sum(1 for r in resolved if r.get("result") == "WIN")
    losses = n - wins
    wr = wins / n * 100
    net = wins * 0.82 - losses
    if not (wr < ROLLBACK_WINRATE_PCT or net < 0):
        return None
    if not model_store.restore_prev_model(ACTIVE_FILENAME_M5):
        return None
    info = {"rolled_back": True, "n": n, "winrate_pct": round(wr, 2), "net_units": round(net, 2)}
    print(f"[auto_retrain] ⏪ ROLLBACK model_m5 → .prev (n={n} WR={wr:.2f}% net={net:+.2f})")
    try:
        sent_ok = send_telegram(
            "⏪ [AUTO-ROLLBACK] ML model_m5 ถูกย้อนกลับเป็นเวอร์ชันก่อนหน้า\n"
            f"• ผล 100 ไม้ล่าสุด: WR {wr:.2f}% · net {net:+.2f} (n={n})\n"
            "• เงื่อนไข: WR < 50% หรือ net ติดลบ"
        )
        print(f"  Telegram: {'ส่งสำเร็จ' if sent_ok else 'ส่งไม่สำเร็จ'}")
    except Exception as e:
        print(f"  Telegram error: {e}")
    try:
        _sync_active_registry()
    except Exception:
        pass
    return info


def run_loop(
    min_new_signals: int = MIN_NEW_SIGNALS, check_interval_sec: int = CHECK_INTERVAL_SEC
) -> None:
    """Worker อัตโนมัติ: ทุก N ชม. ตรวจ trigger 2 ทาง — สัญญาณจริงใหม่ ≥ min_new_signals
    หรือโมเดลอายุเกิน AUTO_RETRAIN_MAX_AGE_DAYS → เทรน → อัปเดตโมเดล
    (กลไกเทียบเดิม: เทรนแล้วทับ production เฉพาะเมื่อ walk-forward มี conf กำไร)
    คล้ายโครงสร้าง thread ใน supervisor (กัน error ตายแล้ว restart)"""
    print(
        f"=== Auto-Retrain worker เริ่ม (ตรวจทุก {check_interval_sec / 3600:.0f} ชม., "
        f"สัญญาณใหม่ขั้นต่ำ {min_new_signals} ไม้ · เทรนตามเวลาเมื่อโมเดลอายุเกิน "
        f"{AUTO_RETRAIN_MAX_AGE_DAYS:g} วัน) ==="
    )
    while True:
        try:
            rb = _maybe_rollback()
            if rb:
                print(f"[auto_retrain] rollback result: {rb}")
            state = _load_state()
            total, m5 = _count_resolved_since(state.get("last_id", 0))
            age_days = _state_age_days(state.get("last_run"))
            due, why = _retrain_due(state, total, min_new_signals, AUTO_RETRAIN_MAX_AGE_DAYS)
            age_txt = "ไม่ทราบ" if age_days is None else f"{age_days:.1f} วัน"
            print(f"[auto_retrain] ตรวจ: สัญญาณจริงใหม่ {total} ไม้ (M5={m5}) · โมเดลอายุ {age_txt}")
            if not due:
                print(f"[auto_retrain] ยังไม่พอ ({total}/{min_new_signals}) — รอรอบถัดไป")
            else:
                if why == "age":
                    print(
                        f"[auto_retrain] trigger เวลา: โมเดลอายุ {age_txt} "
                        f"≥ {AUTO_RETRAIN_MAX_AGE_DAYS:g} วัน — เทรนแม้สัญญาณใหม่ไม่พอ"
                    )
                res = run_auto_retrain(min_new_signals=0)
                if res.get("trained"):
                    _save_state(
                        {
                            "last_id": state.get("last_id", 0) + total,
                            "last_run": pd.Timestamp.now(tz="UTC").isoformat(),
                        }
                    )
                elif res.get("reason") in ("no_profitable_conf", "holdout_failed"):
                    # เทรนครบแต่ไม่ผ่าน validation — ไม่แตะ production
                    # ประทับเวลา/last_id กันลอยเทรนซ้ำทุก 6 ชม. (ทั้ง age และ new_signals)
                    _save_state(
                        {
                            "last_id": state.get("last_id", 0) + total,
                            "last_run": pd.Timestamp.now(tz="UTC").isoformat(),
                        }
                    )
                    print(f"[auto_retrain] {res.get('reason')} — เก็บโมเดล production เดิม รอรอบถัดไป")
        except Exception:
            import traceback

            print("[auto_retrain] error ในรอบนี้:")
            traceback.print_exc()

        time.sleep(check_interval_sec)


def main():
    parser = argparse.ArgumentParser(description="Auto-Retrain ML จากสัญญาณจริง")
    parser.add_argument(
        "--min-signals", type=int, default=MIN_REAL_SIGNALS, help="สัญญาณจริงขั้นต่ำก่อนเริ่มเทรน"
    )
    parser.add_argument(
        "--force", action="store_true", help="บังคับเทรนแม้สัญญาณจริงยังไม่พอ (ใช้กับข้อมูลจำลอง/ทดสอบ)"
    )
    parser.add_argument("--once", action="store_true", help="รันเทรนครั้งเดียวแล้วจบ (ไม่ใช่ worker loop)")
    parser.add_argument(
        "--interval-hours",
        type=float,
        default=CHECK_INTERVAL_SEC / 3600,
        help="ระยะเวลา (ชม.) ที่ตรวจสัญญาณใหม่ในโหมด worker",
    )
    args = parser.parse_args()

    if args.force:
        import backend.ml_forecaster.auto_retrain as m

        m.MIN_REAL_SIGNALS = 0

    # persistence + active registry (ทำก่อนเริ่มตรวจ/เทรน)
    try:
        db.init_db()
    except Exception as e:
        print(f"[auto_retrain] db.init_db error: {e}")
    try:
        migrated = model_store.migrate_all()
        print(f"[auto_retrain] persisted models: {migrated}")
    except Exception as e:
        print(f"[auto_retrain] migrate models error: {e}")
    if not args.once:
        try:
            active = _sync_active_registry()
            print(f"[auto_retrain] active registry synced: {active}")
        except Exception as e:
            print(f"[auto_retrain] sync active registry error: {e}")

    if args.once:
        res = run_auto_retrain(min_new_signals=0)
        print("\n=== สรุป ===")
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
        return

    run_loop(
        min_new_signals=max(1, int(args.min_signals)),
        check_interval_sec=int(args.interval_hours * 3600),
    )


if __name__ == "__main__":
    main()
