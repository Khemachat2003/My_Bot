"""breakout_watch — เฝ้า BREAKOUT EMA200 ตามกติกาเจ้าของ (2026-12-18)

- แท่งเบรก (เปิด/ปิดคนละฝั่ง EMA200) ห้าม FIRE ทันที (ยกเว้น fast-call rule ใน setup_scorer)
- สร้าง watch แล้วเฝ้า 15 แท่งของ TF นั้น (M5 = 75 นาที)
- ทะลุลง (side=DOWN):
    fake  : close > EMA200                     → CALL  (ปิดกลับเหนือ = เบรกหลอก)
    true  : high ≥ EMA200 และ close < EMA200   → PUT   (กลับมา reject ที่เส้น)
- ทะลุขึ้น (side=UP) กระจก:
    fake  : close < EMA200                     → PUT
    true  : low ≤ EMA200 และ close > EMA200    → CALL
- ครบ 15 แท่งไม่เข้าเงื่อนไข → EXPIRED (ไม่ยิง)
- state เก็บในตาราง `breakout_watches` → รอด deploy/restart และตรวจย้อนหลังได้
"""

from __future__ import annotations

from datetime import datetime, timezone

from backend.db.connection import get_conn

DEFAULT_MAX_BARS = 15


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def evaluate_bar(
    side: str,
    high: float,
    low: float,
    close: float,
    ema200: float,
) -> tuple[str | None, str | None, str | None]:
    """คืน (status, rule, direction) หรือ (None,None,None) ถ้ายังไม่ยืนยัน"""
    side = str(side or "").upper()
    if side == "DOWN":
        if close > ema200:
            return "FAKE_BREAK", "FAKE_BREAKOUT_RECLAIM", "CALL"
        if high >= ema200 and close < ema200:
            return "TRUE_BREAK", "TRUE_BREAKOUT_RETEST", "PUT"
    elif side == "UP":
        if close < ema200:
            return "FAKE_BREAK", "FAKE_BREAKOUT_RECLAIM", "PUT"
        if low <= ema200 and close > ema200:
            return "TRUE_BREAK", "TRUE_BREAKOUT_RETEST", "CALL"
    return None, None, None


def fetch_active_watch(symbol: str, timeframe: str) -> dict | None:
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM breakout_watches WHERE symbol=? AND timeframe=? "
            "AND status='ACTIVE' ORDER BY id DESC LIMIT 1",
            (symbol, timeframe),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def fetch_watch_by_bar(symbol: str, timeframe: str, bar_close_utc: str) -> dict | None:
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM breakout_watches WHERE symbol=? AND timeframe=? "
            "AND breakout_bar_close_utc=?",
            (symbol, timeframe, bar_close_utc),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_watch(
    symbol: str,
    timeframe: str,
    side: str,
    breakout_bar_open_utc: str,
    breakout_bar_close_utc: str,
    breakout_ema: float,
    max_bars: int = DEFAULT_MAX_BARS,
    note: str | None = None,
) -> int:
    existing = fetch_watch_by_bar(symbol, timeframe, breakout_bar_close_utc)
    if existing:
        return int(existing["id"])
    conn = get_conn()
    try:
        now = _now_iso()
        cur = conn.execute(
            "INSERT INTO breakout_watches "
            "(symbol, timeframe, side, breakout_bar_open_utc, breakout_bar_close_utc, "
            " breakout_ema, max_bars, bars_seen, status, note, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                symbol,
                timeframe,
                str(side).upper(),
                breakout_bar_open_utc,
                breakout_bar_close_utc,
                float(breakout_ema),
                int(max_bars),
                0,
                "ACTIVE",
                note,
                now,
                now,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def update_watch_progress(
    watch_id: int,
    bars_seen: int,
    last_eval_bar_close_utc: str,
    note: str | None = None,
) -> None:
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE breakout_watches SET bars_seen=?, last_eval_bar_close_utc=?, "
            "note=COALESCE(?, note), updated_at=? WHERE id=?",
            (int(bars_seen), last_eval_bar_close_utc, note, _now_iso(), int(watch_id)),
        )
        conn.commit()
    finally:
        conn.close()


def finish_watch(
    watch_id: int,
    status: str,
    bars_seen: int,
    resolved_bar_close_utc: str,
    note: str | None = None,
    signal_id: int | None = None,
) -> None:
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE breakout_watches SET status=?, bars_seen=?, "
            "resolved_bar_close_utc=?, last_eval_bar_close_utc=?, "
            "note=COALESCE(?, note), signal_id=COALESCE(?, signal_id), updated_at=? "
            "WHERE id=?",
            (
                status,
                int(bars_seen),
                resolved_bar_close_utc,
                resolved_bar_close_utc,
                note,
                signal_id,
                _now_iso(),
                int(watch_id),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def set_watch_signal(watch_id: int, signal_id: int) -> None:
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE breakout_watches SET signal_id=?, updated_at=? WHERE id=?",
            (int(signal_id), _now_iso(), int(watch_id)),
        )
        conn.commit()
    finally:
        conn.close()


def list_watches(
    symbol: str | None = None,
    timeframe: str | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[dict]:
    conn = get_conn()
    try:
        sql = "SELECT * FROM breakout_watches WHERE 1=1"
        params: list = []
        if symbol:
            sql += " AND symbol=?"
            params.append(symbol)
        if timeframe:
            sql += " AND timeframe=?"
            params.append(timeframe)
        if status:
            sql += " AND status=?"
            params.append(status)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(int(limit))
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()
