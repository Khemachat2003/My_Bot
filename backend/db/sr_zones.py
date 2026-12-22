"""db.sr_zones — S/R zone log จากแท่งสัญญาณที่ PA ผ่าน (2026-12-18)"""

from __future__ import annotations

from datetime import datetime, timezone

from backend.db.connection import get_conn


def insert_sr_zone(
    signal_id: int | None,
    symbol: str,
    timeframe: str,
    direction: str,
    signal_time: str,
    zone_low: float,
    zone_high: float,
    pa_type: str | None = None,
    pa_bar_time: str | None = None,
    pa_zone_low: float | None = None,
    pa_zone_high: float | None = None,
    pa_bars_back: int | None = None,
    pa_kind: str | None = None,
    pa_proof_bar_time: str | None = None,
    pa_proof_close: float | None = None,
    pa_proof_ref_open: float | None = None,
    pa_relation: str | None = None,
) -> int:
    conn = get_conn()
    try:
        cur = conn.execute(
            "INSERT INTO sr_zones "
            "(signal_id, symbol, timeframe, direction, signal_time, zone_low, zone_high, "
            " pa_type, pa_bar_time, pa_zone_low, pa_zone_high, pa_bars_back, "
            " pa_kind, pa_proof_bar_time, pa_proof_close, pa_proof_ref_open, pa_relation, "
            " created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                signal_id,
                symbol,
                timeframe,
                str(direction).upper(),
                signal_time,
                float(min(zone_low, zone_high)),
                float(max(zone_low, zone_high)),
                pa_type,
                pa_bar_time,
                pa_zone_low,
                pa_zone_high,
                pa_bars_back,
                pa_kind,
                pa_proof_bar_time,
                pa_proof_close,
                pa_proof_ref_open,
                pa_relation,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def fetch_recent_sr_zones(
    symbol: str | None = None,
    timeframe: str | None = None,
    limit: int = 200,
) -> list[dict]:
    conn = get_conn()
    try:
        sql = "SELECT * FROM sr_zones WHERE 1=1"
        params: list = []
        if symbol:
            sql += " AND symbol = ?"
            params.append(symbol)
        if timeframe:
            sql += " AND timeframe = ?"
            params.append(timeframe)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(int(limit))
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()
