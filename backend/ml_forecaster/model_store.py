"""model_store — persistent storage for production ML model bundles.

โมเดล production ต้องอยู่บน volume (`/app/data/models` บน VPS) ไม่ใช่ใน image layer
ของ container เพราะการ deploy/restart จะล้างไฟล์ที่ auto_retrain เขียนทับไว้ใน
`backend/ml_forecaster/` กลับเป็นเวอร์ชัน baked ใน image (เคสจริง v1.0.36: accepted
15 ธ.ค. หายทั้งที่ registry ยังขึ้น ACCEPTED)

- อ่าน: persisted volume ก่อน → legacy `backend/ml_forecaster/` เป็น fallback
- เขียน: เขียนลง persisted volume แบบ atomic + เก็บ `.prev` ไว้ rollback
- migration: copy legacy → persisted ครั้งแรกถ้า persisted ยังไม่มี
"""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
LEGACY_DIR = Path(__file__).resolve().parent
MODEL_FILENAMES = ("model_m1.joblib", "model_m5.joblib")


def model_store_dir() -> Path:
    raw = os.getenv("ML_MODEL_DIR")
    if raw and raw.strip():
        return Path(raw.strip())
    return ROOT / "data" / "models"


def legacy_path(filename: str) -> Path:
    return LEGACY_DIR / filename


def staged_path(filename: str, directory: str | Path | None = None) -> Path:
    return Path(directory) / filename if directory is not None else model_store_dir() / filename


def prev_path(filename: str, directory: str | Path | None = None) -> Path:
    return staged_path(filename, directory).with_name(filename + ".prev")


def resolve_path(filename: str, directory: str | Path | None = None) -> Path:
    """เส้นทางไฟล์ที่ใช้งานจริง: persisted ถ้ามี ไม่งั้น legacy (ไม่ copy)."""
    staged = staged_path(filename, directory)
    if staged.exists():
        return staged
    legacy = legacy_path(filename)
    return legacy if legacy.exists() else staged


def ensure_migrated(filename: str, directory: str | Path | None = None) -> Path:
    """copy legacy → persisted ครั้งแรก (atomic) แล้วคืน path ที่ใช้งานจริง"""
    staged = staged_path(filename, directory)
    legacy = legacy_path(filename)
    if not staged.exists() and legacy.exists():
        try:
            staged.parent.mkdir(parents=True, exist_ok=True)
            tmp = staged.with_name(staged.name + ".migrate.tmp")
            shutil.copy2(legacy, tmp)
            os.replace(tmp, staged)
        except Exception:
            return legacy
    if staged.exists():
        return staged
    return legacy if legacy.exists() else staged


def migrate_all(directory: str | Path | None = None) -> dict:
    out = {}
    for name in MODEL_FILENAMES:
        try:
            out[name] = str(ensure_migrated(name, directory=directory))
        except Exception as e:
            out[name] = f"error: {e}"
    return out


def sha256_file(path: str | Path) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def save_model_bundle(
    filename: str,
    bundle: dict,
    directory: str | Path | None = None,
) -> Path:
    """บันทึกโมเดลลง persisted volume แบบ atomic + backup ตัวเดิมเป็น .prev"""
    import joblib

    ensure_migrated(filename, directory=directory)
    dest = staged_path(filename, directory)
    dest.parent.mkdir(parents=True, exist_ok=True)
    prev = prev_path(filename, directory)
    if dest.exists():
        try:
            tmp_prev = prev.with_name(prev.name + ".tmp")
            shutil.copy2(dest, tmp_prev)
            os.replace(tmp_prev, prev)
        except Exception:
            pass
    tmp = dest.with_name(dest.name + f".tmp{os.getpid()}")
    try:
        joblib.dump(bundle, tmp)
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return dest


def restore_prev_model(
    filename: str,
    directory: str | Path | None = None,
) -> bool:
    """rollback: เอา .prev กลับมาเป็นไฟล์ production (แล้วลบ .prev กันวนซ้ำ)"""
    dest = staged_path(filename, directory)
    prev = prev_path(filename, directory)
    if not prev.exists():
        return False
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".rollback.tmp")
        shutil.copy2(prev, tmp)
        os.replace(tmp, dest)
        prev.unlink()
        return True
    except Exception:
        return False


def load_bundle_meta(
    filename: str,
    directory: str | Path | None = None,
) -> dict | None:
    """อ่าน metadata ของ bundle (ไม่คืน model object) สำหรับ registry/gauge"""
    import joblib

    path = resolve_path(filename, directory=directory)
    if not path.exists():
        return None
    try:
        bundle = joblib.load(path)
    except Exception:
        return None
    if not isinstance(bundle, dict):
        return None
    meta = {k: v for k, v in bundle.items() if k != "model"}
    if "features" in meta and meta["features"] is not None:
        meta["n_features"] = len(meta["features"])
        meta["features"] = None
    return meta
