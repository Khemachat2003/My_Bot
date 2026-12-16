"""Tick touch research log — ย้ายมาจาก backend/db.py เดิม (Phase B move-only)

เพิ่ม (v2): multi-horizon ตามเวลาถือ (config: backend/tick_touch_config.json)
- M1 หลัก 15 นาที / M5 หลัก 30 นาที + horizon สั้น/ยาว 1,2,3,5,10,15,20,30,40...
- ผลราย horizon เก็บที่ tick_touch_outcomes (log_id, horizon_min)
- คอลัมน์ result/exit_price/exit_time/horizon_min ของ tick_touch_log = ผลที่ primary horizon
  (คง API/หน้าเว็บเดิมใช้ต่อได้)
"""

from __future__ import annotations

import json

from backend.db.connection import get_conn
from backend.tick_touch_config import (
    horizon_minutes_for_tf,
    primary_minutes_for_tf,
)
from backend.tick_touch_config import (
    load_config as load_tt_config,
)

# ─── TICK TOUCH RESEARCH LOG ─────────────────────────────────────────────────


def insert_tick_touch_log(
    signal_time: str,
    symbol: str,
    touch_case: str,
    direction: str,
    entry_price: float,
    ema200_price: float,
    horizon_min: int,
    target_time: str,
    conditions_json: str,
    passed_count: int,
    tf: str = "M1",
    params_version: str | None = None,
) -> int:
    """บันทึกเหตุการณ์แตะ EMA200 (research — ไม่ส่งสัญญาณจริง ไม่ลง trade_journal)"""
    if params_version is None:
        params_version = str(load_tt_config().get("version") or "tick_touch_research_v2")
    conn = get_conn()
    cur = conn.execute(
        """INSERT INTO tick_touch_log
           (signal_time, symbol, touch_case, direction, entry_price, ema200_price,
            horizon_min, target_time, conditions_json, passed_count, tf, params_version)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            signal_time,
            symbol,
            touch_case,
            direction,
            entry_price,
            ema200_price,
            horizon_min,
            target_time,
            conditions_json,
            passed_count,
            str(tf or "M1").upper(),
            params_version,
        ),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return new_id


def fetch_last_tick_touch(symbol: str) -> dict | None:
    """แถวล่าสุดของ symbol (ใช้เช็ค cooldown)"""
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM tick_touch_log WHERE symbol = ? ORDER BY signal_time DESC LIMIT 1",
        (symbol,),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def fetch_pending_tick_touch(symbol: str) -> list[dict]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM tick_touch_log WHERE symbol = ? AND result = 'PENDING'",
        (symbol,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_tick_touch_result(log_id: int, exit_price: float, result: str, exit_time: str) -> None:
    conn = get_conn()
    row = conn.execute("SELECT horizon_min FROM tick_touch_log WHERE id = ?", (log_id,)).fetchone()
    conn.execute(
        "UPDATE tick_touch_log SET result = ?, exit_price = ?, exit_time = ? WHERE id = ?",
        (result, round(exit_price, 5), exit_time, log_id),
    )
    if row is not None:
        conn.execute(
            "INSERT OR REPLACE INTO tick_touch_outcomes "
            "(log_id, horizon_min, exit_price, result, exit_time, src) VALUES (?,?,?,?,?,?)",
            (log_id, int(row["horizon_min"]), round(exit_price, 5), result, exit_time, "legacy"),
        )
    conn.commit()
    conn.close()


# ─── multi-horizon outcomes (v2) ────────────────────────────────────────────


def upsert_tick_touch_outcome(
    log_id: int,
    horizon_min: int,
    exit_price: float,
    result: str,
    exit_time: str,
    src: str = "live",
) -> None:
    conn = get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO tick_touch_outcomes "
        "(log_id, horizon_min, exit_price, result, exit_time, src) VALUES (?,?,?,?,?,?)",
        (log_id, int(horizon_min), round(float(exit_price), 5), result, exit_time, src),
    )
    conn.commit()
    conn.close()


def update_tick_touch_primary(
    log_id: int,
    primary_min: int,
    exit_price: float,
    result: str,
    exit_time: str,
    target_time: str | None = None,
) -> None:
    conn = get_conn()
    if target_time is None:
        conn.execute(
            "UPDATE tick_touch_log SET horizon_min=?, result=?, exit_price=?, exit_time=? "
            "WHERE id=?",
            (int(primary_min), result, round(float(exit_price), 5), exit_time, log_id),
        )
    else:
        conn.execute(
            "UPDATE tick_touch_log SET horizon_min=?, target_time=?, result=?, exit_price=?, "
            "exit_time=? WHERE id=?",
            (
                int(primary_min),
                target_time,
                result,
                round(float(exit_price), 5),
                exit_time,
                log_id,
            ),
        )
    conn.commit()
    conn.close()


def fetch_tick_touch_active(
    symbol: str | None = None,
    since_iso: str | None = None,
) -> list[dict]:
    """แถวที่ยังต้องประเมิน horizon เพิ่ม: signal_time >= since หรือยัง PENDING"""
    conn = get_conn()
    sql = "SELECT * FROM tick_touch_log WHERE 1=1"
    params: list = []
    if symbol:
        sql += " AND symbol = ?"
        params.append(symbol)
    if since_iso:
        sql += " AND (signal_time >= ? OR result = 'PENDING')"
        params.append(since_iso)
    else:
        sql += " AND result = 'PENDING'"
    sql += " ORDER BY signal_time ASC"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def fetch_all_tick_touch(symbol: str | None = None, since_iso: str | None = None) -> list[dict]:
    conn = get_conn()
    sql = "SELECT * FROM tick_touch_log WHERE 1=1"
    params: list = []
    if symbol:
        sql += " AND symbol = ?"
        params.append(symbol)
    if since_iso:
        sql += " AND signal_time >= ?"
        params.append(since_iso)
    sql += " ORDER BY signal_time ASC"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def fetch_tick_touch_outcomes(log_ids: list[int] | None = None) -> dict[int, dict[int, dict]]:
    conn = get_conn()
    out: dict[int, dict[int, dict]] = {}
    try:
        if log_ids is None:
            rows = conn.execute(
                "SELECT log_id, horizon_min, exit_price, result, exit_time, src "
                "FROM tick_touch_outcomes"
            ).fetchall()
            for r in rows:
                out.setdefault(int(r["log_id"]), {})[int(r["horizon_min"])] = dict(r)
        else:
            ids = [int(i) for i in log_ids]
            for k in range(0, len(ids), 400):
                chunk = ids[k : k + 400]
                ph = ",".join(["?"] * len(chunk))
                rows = conn.execute(
                    "SELECT log_id, horizon_min, exit_price, result, exit_time, src "
                    f"FROM tick_touch_outcomes WHERE log_id IN ({ph})",
                    chunk,
                ).fetchall()
                for r in rows:
                    out.setdefault(int(r["log_id"]), {})[int(r["horizon_min"])] = dict(r)
    finally:
        conn.close()
    return out


def fetch_tick_touch_stats(limit_recent: int = 30) -> dict:
    """สถิติ research: winrate แยกตาม 3 เคส + น้ำหนักโหวตแต่ละ condition
    + ผลตามเวลาถือ (by_horizon) + rescue (หลักแพ้ แต่ถือสั้นกว่าชนะ)
    condition weight = WR เมื่อ cond นั้น pass ในเหตุการณ์แตะ EMA200"""
    cfg = load_tt_config()
    conn = get_conn()
    rows = conn.execute("SELECT * FROM tick_touch_log ORDER BY signal_time DESC").fetchall()
    conn.close()
    rows = [dict(r) for r in rows]
    outcomes_all = fetch_tick_touch_outcomes()

    def _row_outcomes(r: dict) -> dict[int, dict]:
        ev = outcomes_all.get(int(r["id"]), {})
        if not ev and r.get("result") in ("WIN", "LOSE", "DRAW"):
            ev = {
                int(r.get("horizon_min") or 0): {
                    "result": r.get("result"),
                    "exit_price": r.get("exit_price"),
                    "exit_time": r.get("exit_time"),
                }
            }
        return ev

    resolved = [r for r in rows if r["result"] in ("WIN", "LOSE")]

    # ── winrate แยกตาม case ──
    by_case: dict[str, dict] = {}
    for r in resolved:
        c = by_case.setdefault(r["touch_case"], {"n": 0, "wins": 0, "losses": 0, "wr": 0.0})
        c["n"] += 1
        c["wins"] += 1 if r["result"] == "WIN" else 0
    for c in by_case.values():
        c["losses"] = c["n"] - c["wins"]
        c["wr"] = round(100 * c["wins"] / c["n"], 1) if c["n"] else 0.0

    # ── น้ำหนักโหวตแต่ละ condition (เฉพาะ resolved) ──
    by_condition: dict[str, dict] = {}
    for r in resolved:
        try:
            conds = json.loads(r["conditions_json"] or "{}")
        except Exception:
            continue
        for key, val in conds.items():
            if not isinstance(val, dict) or "pass" not in val:
                continue
            d = by_condition.setdefault(
                key, {"true_n": 0, "true_wins": 0, "false_n": 0, "false_wins": 0}
            )
            won = 1 if r["result"] == "WIN" else 0
            if val["pass"]:
                d["true_n"] += 1
                d["true_wins"] += won
            else:
                d["false_n"] += 1
                d["false_wins"] += won
    for d in by_condition.values():
        d["wr_when_true"] = round(100 * d["true_wins"] / d["true_n"], 1) if d["true_n"] else 0.0
        d["wr_when_false"] = round(100 * d["false_wins"] / d["false_n"], 1) if d["false_n"] else 0.0

    total_resolved = len(resolved)
    total_wins = sum(1 for r in resolved if r["result"] == "WIN")

    # ── ผลตามเวลาถือ (by_horizon) ──
    tfs_present = sorted({str(r.get("tf") or "M1").upper() for r in rows})
    all_tfs = sorted(
        set(tfs_present) | {str(k).upper() for k in (cfg.get("primary_horizon_by_tf") or {})}
    )
    buckets: dict[tuple[str, int], dict] = {}
    for tf in all_tfs:
        for hmin in horizon_minutes_for_tf(cfg, tf):
            buckets[(tf, hmin)] = {
                "tf": tf,
                "horizon_min": hmin,
                "is_primary": hmin == primary_minutes_for_tf(cfg, tf),
                "n": 0,
                "wins": 0,
                "losses": 0,
                "draws": 0,
                "resolved": 0,
                "wr": 0.0,
            }
    for r in rows:
        tf = str(r.get("tf") or "M1").upper()
        for hmin, o in _row_outcomes(r).items():
            res = o.get("result")
            if res not in ("WIN", "LOSE", "DRAW"):
                continue
            b = buckets.setdefault(
                (tf, hmin),
                {
                    "tf": tf,
                    "horizon_min": hmin,
                    "is_primary": hmin == primary_minutes_for_tf(cfg, tf),
                    "n": 0,
                    "wins": 0,
                    "losses": 0,
                    "draws": 0,
                    "resolved": 0,
                    "wr": 0.0,
                },
            )
            b["n"] += 1
            if res == "WIN":
                b["wins"] += 1
            elif res == "LOSE":
                b["losses"] += 1
            else:
                b["draws"] += 1
    for b in buckets.values():
        b["resolved"] = b["wins"] + b["losses"]
        b["wr"] = round(100 * b["wins"] / b["resolved"], 1) if b["resolved"] else 0.0
    by_horizon = [buckets[k] for k in sorted(buckets, key=lambda x: (x[0], x[1]))]

    # ── rescue: primary horizon แพ้ แต่ถือสั้นกว่าชนะ ──
    rescue: list[dict] = []
    for tf in sorted(tfs_present or all_tfs):
        tf_rows = [r for r in rows if str(r.get("tf") or "M1").upper() == tf]
        if not tf_rows:
            continue
        primary_min = primary_minutes_for_tf(cfg, tf)
        hz_mins = horizon_minutes_for_tf(cfg, tf)
        shorter_mins = [h for h in hz_mins if h < primary_min]
        primary_pairs = []
        for r in tf_rows:
            o = _row_outcomes(r).get(primary_min)
            if o and o.get("result") in ("WIN", "LOSE", "DRAW"):
                primary_pairs.append((r, o["result"]))
        losses = [r for r, res in primary_pairs if res == "LOSE"]
        draws = [r for r, res in primary_pairs if res == "DRAW"]
        wins = [r for r, res in primary_pairs if res == "WIN"]
        short_rows = []
        for hmin in shorter_mins:
            n_h = 0
            rescued = 0
            for r in losses:
                o = _row_outcomes(r).get(hmin)
                if o and o.get("result") in ("WIN", "LOSE", "DRAW"):
                    n_h += 1
                    if o["result"] == "WIN":
                        rescued += 1
            short_rows.append(
                {
                    "horizon_min": hmin,
                    "n": n_h,
                    "rescue_wins": rescued,
                    "rescue_pct": round(100 * rescued / n_h, 1) if n_h else None,
                }
            )
        rescue.append(
            {
                "tf": tf,
                "primary_horizon_min": primary_min,
                "n": len(primary_pairs),
                "wins": len(wins),
                "losses": len(losses),
                "draws": len(draws),
                "shorter": short_rows,
            }
        )

    horizon_cfg = {
        "version": cfg.get("version"),
        "primary_horizon_min_by_tf": {tf: primary_minutes_for_tf(cfg, tf) for tf in ("M1", "M5")},
        "horizons_min_by_tf": {tf: horizon_minutes_for_tf(cfg, tf) for tf in ("M1", "M5")},
    }

    return {
        "total": len(rows),
        "pending": sum(1 for r in rows if r["result"] == "PENDING"),
        "resolved": total_resolved,
        "wins": total_wins,
        "wr": round(100 * total_wins / total_resolved, 1) if total_resolved else 0.0,
        "by_case": by_case,
        "by_condition": by_condition,
        "by_horizon": by_horizon,
        "rescue": rescue,
        "horizon_config": horizon_cfg,
        "recent": [
            {
                **{
                    k: r[k]
                    for k in (
                        "id",
                        "signal_time",
                        "symbol",
                        "touch_case",
                        "direction",
                        "entry_price",
                        "exit_price",
                        "passed_count",
                        "result",
                    )
                },
                "tf": r.get("tf") or "M1",
                "horizon_min": r.get("horizon_min"),
            }
            for r in rows[:limit_recent]
        ],
    }
