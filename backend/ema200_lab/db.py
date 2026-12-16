"""ema200_lab.db — SQLite tables + idempotent writers for EMA200 research events."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from backend.db import connection as _conn


def _resolve_db_path(db_path: str | Path | None = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    # ใช้ DB เดียวกับระบบหลัก และเคารพ monkeypatch ของ tests (backend.db.connection.DB_PATH)
    return Path(_conn.DB_PATH)


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    path = _resolve_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.row_factory = sqlite3.Row
    return conn


def init_ema200_lab_db(db_path: str | Path | None = None) -> None:
    conn = connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS ema200_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                tf TEXT NOT NULL,
                event_type TEXT NOT NULL,
                direction TEXT NOT NULL,
                bar_time_utc TEXT NOT NULL,
                bar_open_utc TEXT NOT NULL,
                state_before TEXT,
                bars_in_state_before INTEGER,
                reference_price REAL,
                ema50 REAL,
                ema100 REAL,
                ema200 REAL,
                atr REAL,
                touch_bar_open_utc TEXT,
                touch_depth_atr REAL,
                decisive INTEGER,
                duplicate_flag INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'pending',
                params_version TEXT NOT NULL,
                label TEXT,
                label_params_version TEXT,
                resolved_at TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(symbol, tf, event_type, bar_time_utc)
            );
            CREATE INDEX IF NOT EXISTS idx_ema200_events_lookup
                ON ema200_events (symbol, tf, event_type, bar_time_utc);
            CREATE INDEX IF NOT EXISTS idx_ema200_events_status
                ON ema200_events (status);

            CREATE TABLE IF NOT EXISTS ema200_event_features (
                event_id INTEGER NOT NULL,
                key TEXT NOT NULL,
                value REAL,
                threshold REAL,
                passed INTEGER,
                kind TEXT NOT NULL DEFAULT 'indicator',
                note TEXT,
                PRIMARY KEY (event_id, key),
                FOREIGN KEY (event_id) REFERENCES ema200_events(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_ema200_features_key
                ON ema200_event_features (key);

            CREATE TABLE IF NOT EXISTS ema200_event_outcomes (
                event_id INTEGER NOT NULL,
                horizon INTEGER NOT NULL,
                horizon_min INTEGER,
                close_price REAL,
                direction_win INTEGER,
                mfe_atr REAL,
                mae_atr REAL,
                close_ret_atr REAL,
                reclaimed INTEGER,
                bars_to_reclaim INTEGER,
                first_touch TEXT,
                params_version TEXT,
                created_at TEXT,
                PRIMARY KEY (event_id, horizon),
                FOREIGN KEY (event_id) REFERENCES ema200_events(id) ON DELETE CASCADE
            );
            """
        )
        # Migration: Phase 2 columns (ตารางเดิมที่สร้างจาก Phase 1)
        ev_cols = {r["name"] for r in conn.execute("PRAGMA table_info(ema200_events)").fetchall()}
        for col in ("label", "label_params_version", "resolved_at"):
            if col not in ev_cols:
                conn.execute(f"ALTER TABLE ema200_events ADD COLUMN {col} TEXT")
        out_cols = {
            r["name"] for r in conn.execute("PRAGMA table_info(ema200_event_outcomes)").fetchall()
        }
        for col, typ in (
            ("params_version", "TEXT"),
            ("horizon_min", "INTEGER"),
            ("close_price", "REAL"),
            ("direction_win", "INTEGER"),
        ):
            if col not in out_cols:
                conn.execute(f"ALTER TABLE ema200_event_outcomes ADD COLUMN {col} {typ}")
        conn.commit()
    finally:
        conn.close()


_EVENT_COLS = (
    "symbol",
    "tf",
    "event_type",
    "direction",
    "bar_time_utc",
    "bar_open_utc",
    "state_before",
    "bars_in_state_before",
    "reference_price",
    "ema50",
    "ema100",
    "ema200",
    "atr",
    "touch_bar_open_utc",
    "touch_depth_atr",
    "decisive",
    "duplicate_flag",
    "status",
    "params_version",
    "created_at",
)


def _insert_event_and_features(
    conn: sqlite3.Connection,
    event: dict,
    features: list[dict],
    created_at: str | None = None,
) -> tuple[int, bool]:
    now = created_at or datetime.now(timezone.utc).isoformat()
    vals = []
    for c in _EVENT_COLS[:-1]:
        v = event.get(c)
        if c == "duplicate_flag" and v is None:
            v = 0
        if c == "status" and not v:
            v = "pending"
        vals.append(v)
    vals.append(now)
    cur = conn.execute(
        f"INSERT OR IGNORE INTO ema200_events ({', '.join(_EVENT_COLS)}) "
        f"VALUES ({', '.join(['?'] * len(_EVENT_COLS))})",
        vals,
    )
    if cur.rowcount == 0:
        row = conn.execute(
            "SELECT id FROM ema200_events WHERE symbol=? AND tf=? AND event_type=? "
            "AND bar_time_utc=?",
            (
                event.get("symbol"),
                event.get("tf"),
                event.get("event_type"),
                event.get("bar_time_utc"),
            ),
        ).fetchone()
        return (int(row["id"]) if row else 0), False
    event_id = int(cur.lastrowid)
    if features:
        conn.executemany(
            "INSERT OR REPLACE INTO ema200_event_features "
            "(event_id, key, value, threshold, passed, kind, note) VALUES (?,?,?,?,?,?,?)",
            [
                (
                    event_id,
                    f["key"],
                    f.get("value"),
                    f.get("threshold"),
                    None if f.get("passed") is None else int(bool(f.get("passed"))),
                    f.get("kind", "indicator"),
                    f.get("note"),
                )
                for f in features
            ],
        )
    return event_id, True


def insert_event(
    event: dict,
    features: list[dict],
    db_path: str | Path | None = None,
) -> tuple[int, bool]:
    init_ema200_lab_db(db_path)
    conn = connect(db_path)
    try:
        event_id, inserted = _insert_event_and_features(conn, event, features)
        conn.commit()
        return event_id, inserted
    finally:
        conn.close()


def insert_events_batch(
    pairs: list[tuple[dict, list[dict]]],
    db_path: str | Path | None = None,
) -> tuple[int, int]:
    """Insert many (event, features) in one short transaction. Returns (inserted, skipped)."""
    if not pairs:
        return 0, 0
    init_ema200_lab_db(db_path)
    conn = connect(db_path)
    inserted = skipped = 0
    try:
        for event, features in pairs:
            _, ok = _insert_event_and_features(conn, event, features)
            if ok:
                inserted += 1
            else:
                skipped += 1
        conn.commit()
        return inserted, skipped
    finally:
        conn.close()


def existing_event_keys(
    symbol: str,
    tf: str,
    db_path: str | Path | None = None,
) -> set[tuple[str, str]]:
    init_ema200_lab_db(db_path)
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT event_type, bar_time_utc FROM ema200_events WHERE symbol=? AND tf=?",
            (symbol, tf),
        ).fetchall()
        return {(r["event_type"], r["bar_time_utc"]) for r in rows}
    finally:
        conn.close()


def fetch_ml_latest_snapshot(db_path: str | Path | None = None) -> dict:
    """คืนค่าล่าสุดของ ml_latest ต่อ TF (ถ้ามี) สำหรับแนบใน live snapshot."""
    path = _resolve_db_path(db_path)
    if not path.exists():
        return {}
    try:
        conn = sqlite3.connect(path, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                "SELECT timeframe, ts, prob_up, prob_down FROM ml_latest"
            ).fetchall()
        finally:
            conn.close()
        return {r["timeframe"]: dict(r) for r in rows}
    except Exception:
        return {}


def fetch_pending_events(
    db_path: str | Path | None = None,
    symbol: str | None = None,
    tf: str | None = None,
) -> list[dict]:
    init_ema200_lab_db(db_path)
    conn = connect(db_path)
    try:
        sql = "SELECT * FROM ema200_events WHERE status = 'pending'"
        params: list = []
        if symbol:
            sql += " AND symbol = ?"
            params.append(symbol)
        if tf:
            sql += " AND tf = ?"
            params.append(tf)
        sql += " ORDER BY bar_time_utc"
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def fetch_all_events(
    db_path: str | Path | None = None,
    symbol: str | None = None,
    tf: str | None = None,
    status: str | None = None,
) -> list[dict]:
    init_ema200_lab_db(db_path)
    conn = connect(db_path)
    try:
        sql = "SELECT * FROM ema200_events WHERE 1=1"
        params: list = []
        if symbol:
            sql += " AND symbol = ?"
            params.append(symbol)
        if tf:
            sql += " AND tf = ?"
            params.append(tf)
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY bar_time_utc"
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def save_outcomes_batch(
    results: list[tuple[int, list[dict], str, str, str]],
    db_path: str | Path | None = None,
) -> int:
    """results = [(event_id, outcomes, label, label_params_version, resolved_at), ...]"""
    if not results:
        return 0
    init_ema200_lab_db(db_path)
    conn = connect(db_path)
    try:
        for event_id, outcomes, label, label_params_version, resolved_at in results:
            conn.executemany(
                "INSERT OR REPLACE INTO ema200_event_outcomes "
                "(event_id, horizon, horizon_min, close_price, direction_win, "
                " mfe_atr, mae_atr, close_ret_atr, reclaimed, bars_to_reclaim, "
                " first_touch, params_version, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        event_id,
                        int(o["horizon"]),
                        o.get("horizon_min"),
                        o.get("close_price"),
                        None if o.get("direction_win") is None else int(o.get("direction_win")),
                        o.get("mfe_atr"),
                        o.get("mae_atr"),
                        o.get("close_ret_atr"),
                        None if o.get("reclaimed") is None else int(bool(o.get("reclaimed"))),
                        o.get("bars_to_reclaim"),
                        o.get("first_touch"),
                        label_params_version,
                        resolved_at,
                    )
                    for o in outcomes
                ],
            )
            conn.execute(
                "UPDATE ema200_events SET status='resolved', label=?, label_params_version=?, "
                "resolved_at=? WHERE id=?",
                (label, label_params_version, resolved_at, event_id),
            )
        conn.commit()
        return len(results)
    finally:
        conn.close()


def count_events(db_path: str | Path | None = None) -> dict:
    init_ema200_lab_db(db_path)
    conn = connect(db_path)
    try:
        events = conn.execute("SELECT COUNT(*) AS n FROM ema200_events").fetchone()["n"]
        features = conn.execute("SELECT COUNT(*) AS n FROM ema200_event_features").fetchone()["n"]
        outcomes = conn.execute("SELECT COUNT(*) AS n FROM ema200_event_outcomes").fetchone()["n"]
        return {"events": int(events), "features": int(features), "outcomes": int(outcomes)}
    finally:
        conn.close()
