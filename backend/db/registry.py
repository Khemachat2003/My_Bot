"""db.registry — model registry (version โมเดลที่เคยเทรน) — ย้ายจาก db.py แบบ move-only"""

from __future__ import annotations

from backend.db.connection import get_conn

# ─── MODEL REGISTRY ──────────────────────────────────────────────────────────


def register_model(
    model_key: str,
    version: str,
    trained_at: str,
    horizon: int,
    n_rows: int | None,
    auc_val: float | None,
    auc_test: float | None,
    chosen_conf: float | None,
    feature_set: str | None = None,
    note: str | None = None,
    is_active: int = 0,
    model_hash: str | None = None,
    artifact: str | None = None,
) -> None:
    conn = get_conn()
    try:
        if is_active:
            conn.execute(
                "UPDATE model_registry SET is_active = 0 WHERE model_key = ?", (model_key,)
            )
        conn.execute(
            """INSERT INTO model_registry
               (model_key, version, trained_at, horizon, n_rows, auc_val, auc_test,
                chosen_conf, feature_set, note, is_active, model_hash, artifact)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(model_key, version) DO UPDATE SET
                 trained_at=excluded.trained_at, n_rows=excluded.n_rows,
                 auc_val=excluded.auc_val, auc_test=excluded.auc_test,
                 chosen_conf=excluded.chosen_conf, feature_set=excluded.feature_set,
                 note=excluded.note, is_active=excluded.is_active,
                 model_hash=excluded.model_hash, artifact=excluded.artifact""",
            (
                model_key,
                version,
                trained_at,
                horizon,
                n_rows,
                auc_val,
                auc_test,
                chosen_conf,
                feature_set,
                note,
                int(bool(is_active)),
                model_hash,
                artifact,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def mark_model_active(
    model_key: str,
    version: str,
    model_hash: str | None = None,
    artifact: str | None = None,
    meta: dict | None = None,
) -> None:
    """ตั้งโมเดล production ตัวจริง (active) — ถ้าไม่มีแถวใน registry ให้สร้างแถว ACTIVE"""
    meta = meta or {}
    conn = get_conn()
    try:
        conn.execute("UPDATE model_registry SET is_active = 0 WHERE model_key = ?", (model_key,))
        cur = conn.execute(
            "UPDATE model_registry SET is_active = 1, model_hash = COALESCE(?, model_hash), "
            "artifact = COALESCE(?, artifact) WHERE model_key = ? AND version = ?",
            (model_hash, artifact, model_key, version),
        )
        if cur.rowcount == 0:
            conn.execute(
                """INSERT INTO model_registry
                   (model_key, version, trained_at, horizon, n_rows, auc_val, auc_test,
                    chosen_conf, feature_set, note, is_active, model_hash, artifact)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                (
                    model_key,
                    version,
                    meta.get("trained_at") or "",
                    meta.get("horizon") if meta.get("horizon") is not None else 0,
                    meta.get("n_rows"),
                    meta.get("auc_val"),
                    meta.get("auc_test"),
                    meta.get("chosen_conf"),
                    meta.get("feature_set"),
                    meta.get("note") or "ACTIVE — โมเดลที่กำลังใช้งาน",
                    model_hash,
                    artifact,
                ),
            )
        conn.commit()
    finally:
        conn.close()


def fetch_model_registry(limit: int = 20) -> list[dict]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM model_registry ORDER BY trained_at DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]
