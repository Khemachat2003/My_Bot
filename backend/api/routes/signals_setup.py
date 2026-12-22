"""routes/signals_setup — สัญญาณ Rule-Based (🔵 System 1): /api/signals,
/api/signals/markers, /api/ticktouch/stats, /api/stats*, /api/setup/*
(ย้ายจาก backend/api.py แบบ move-only)"""

from __future__ import annotations

import json
import os

from fastapi import APIRouter, Depends, Query

from backend import db, setup_db
from backend.api import require_auth
from backend.setup_scorer import derive_entry_pattern

router = APIRouter()


def _ml_signal_symbol() -> str:
    """ML model เทรน/เทรดเฉพาะ symbol หลัก (DERIV_SYMBOL) — markers ML ต้องอยู่เฉพาะกราฟนั้น"""
    return (os.getenv("DERIV_SYMBOL") or "frxXAUUSD").strip()


@router.get("/api/signals")
def get_signals(
    limit: int = Query(100, ge=1, le=1000),
    symbol: str | None = Query(None),
    _auth=Depends(require_auth),
):
    return db.fetch_recent_setup_signals(limit=limit, symbol=symbol, exclude_tick=True)


@router.get("/api/ticktouch/stats")
def get_tick_touch_stats(_auth=Depends(require_auth)):
    """สถิติ research แตะ EMA200 3 เคส + น้ำหนักโหวต checklist"""
    return db.fetch_tick_touch_stats()


@router.get("/api/sr-zones")
def get_sr_zones(
    symbol: str | None = Query(None),
    timeframe: str | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    _auth=Depends(require_auth),
):
    """S/R zone log ที่บันทึกจากแท่งสัญญาณที่ PA ผ่าน (2026-12-18)"""
    return db.fetch_recent_sr_zones(symbol=symbol, timeframe=timeframe, limit=limit)


def _extract_marker_pa_items(c6: dict, pz: dict) -> tuple[list[dict], dict]:
    """ดึง PA A/B แยกกันสำหรับ marker — รองรับ log ใหม่ (pa_a/pa_b) และ flat เดิม"""
    for src in (c6, pz):
        if isinstance(src, dict) and ("pa_a" in src or "pa_b" in src):
            items: list[dict] = []
            for key, kind in (("pa_a", "A"), ("pa_b", "B")):
                it = src.get(key)
                if not isinstance(it, dict) or not it.get("pass"):
                    continue
                items.append(
                    {
                        "pa_kind": it.get("pa_kind") or kind,
                        "pa_type": it.get("pa_type"),
                        "pa_bar": it.get("pa_bar"),
                        "pa_bars_back": it.get("pa_bars_back"),
                        "pa_zone_low": it.get("pa_zone_low"),
                        "pa_zone_high": it.get("pa_zone_high"),
                        "sr_zone_low": it.get("sr_zone_low", src.get("sr_zone_low")),
                        "sr_zone_high": it.get("sr_zone_high", src.get("sr_zone_high")),
                        "pa_proof_bar": it.get("pa_proof_bar"),
                        "pa_proof_close": it.get("pa_proof_close"),
                        "pa_proof_ref_open": it.get("pa_proof_ref_open"),
                        "pa_proof_pass": it.get("pa_proof_pass"),
                        "pa_relation": it.get("pa_relation"),
                    }
                )
            return items, src
    for src in (pz, c6):
        if isinstance(src, dict) and src.get("pass") and src.get("pa_bar"):
            return [dict(src, pa_kind=src.get("pa_kind") or "PA")], src
    return [], {}


@router.get("/api/signals/markers")
def get_signal_markers(
    symbol: str = Query("frxXAUUSD"),
    limit: int = Query(50, ge=1, le=200),
    _auth=Depends(require_auth),
):
    """ส่งสัญญาณทั้ง SETUP + ML + CFD สำหรับแสดง entry markers + levels บนกราฟ

    กรองตาม symbol ที่ขอ: SETUP มีคอลัมน์ symbol ในตาราง; ML เทรดเฉพาะ
    DERIV_SYMBOL (ตาราง ml_signals ไม่มีคอลัมน์ symbol) → คืน ML เฉพาะกราฟของ symbol นั้น
    เพิ่ม field ต่อท้าย: symbol (ทุก marker) · timeframe/score/total (SETUP)
    """
    setup_rows = db.fetch_recent_setup_signals(limit=limit, symbol=symbol, exclude_tick=True)
    ml_symbol = _ml_signal_symbol()
    ml_rows = db.fetch_recent_ml_signals(limit=limit) if symbol == ml_symbol else []

    # CFD trades: PENDING + resolved → map signal_id → cfd data
    conn = db.get_conn()
    cfd_rows = conn.execute(
        "SELECT signal_id, signal_type, direction, entry_price, effective_entry, "
        "sl_price, tp1_price, tp2_price, result, exit_price, pnl "
        "FROM cfd_paper_trades ORDER BY id DESC LIMIT 200"
    ).fetchall()
    conn.close()
    cfd_map = {}
    for cr in cfd_rows:
        key = (cr["signal_type"], cr["signal_id"])
        if key not in cfd_map:
            cfd_map[key] = dict(cr)

    markers = []
    for r in setup_rows:
        try:
            _log_rb = json.loads(r.get("conditions_log_json") or "{}")
        except Exception:
            _log_rb = {}
        _c6 = _log_rb.get("c6_pa") or {}
        _pz = _log_rb.get("_pa_zone") or {}
        _c12 = _log_rb.get("c12_sr_zone") or {}
        _pa_items, _pa_src = _extract_marker_pa_items(_c6, _pz)
        _pa = _pa_items[0] if _pa_items else {}
        m = {
            "type": "SETUP",
            "ts": r.get("signal_time"),
            "price": r.get("entry_price"),
            "direction": r.get("direction"),
            "result": r.get("result"),
            "importance": r.get("importance"),
            "touch_case": _log_rb.get("_touch_case", ""),
            "id": r.get("id"),
        }
        cfd = cfd_map.get(("SETUP", r.get("id")), {})
        if cfd:
            m["cfd"] = {
                "effective_entry": cfd.get("effective_entry"),
                "sl": cfd.get("sl_price"),
                "tp1": cfd.get("tp1_price"),
                "tp2": cfd.get("tp2_price"),
                "pnl": cfd.get("pnl"),
                "cfd_result": cfd.get("result"),
            }
        m["symbol"] = r.get("symbol") or symbol
        # additive (ต่อท้าย): ใช้ให้กราฟวางลูกศรที่แท่งสัญญาณจริง + tooltip แสดงบริบท RB
        m["timeframe"] = r.get("timeframe")
        m["score"] = r.get("score")
        m["total"] = r.get("total")
        m["entry_pattern"] = r.get("entry_pattern") or derive_entry_pattern(
            _log_rb, r.get("importance")
        )
        # additive (2026-12-18): PA / S-R zone สำหรับวาดกราฟ + ตรวจย้อนหลัง
        # additive (2026-12-21): pa_items แยก PA A/B ประเภทละ 1 ตัว; fields เดิมคงไว้ (ตัวแรก)
        m["pa_passed"] = bool(_pa_items)
        m["pa_kind"] = _pa.get("pa_kind")
        m["pa_type"] = _pa.get("pa_type")
        m["pa_bar"] = _pa.get("pa_bar")
        m["sr_zone_low"] = _pa.get("sr_zone_low", _pa_src.get("sr_zone_low"))
        m["sr_zone_high"] = _pa.get("sr_zone_high", _pa_src.get("sr_zone_high"))
        m["pa_zone_low"] = _pa.get("pa_zone_low")
        m["pa_zone_high"] = _pa.get("pa_zone_high")
        m["pa_bars_back"] = _pa.get("pa_bars_back")
        m["pa_items"] = _pa_items
        m["pa_has_a"] = any(i.get("pa_kind") == "A" for i in _pa_items)
        m["pa_has_b"] = any(i.get("pa_kind") == "B" for i in _pa_items)
        m["sr_zone_logged"] = bool(_c12.get("pass"))
        markers.append(m)
    for r in ml_rows:
        m = {
            "type": "ML",
            "ts": r.get("signal_time"),
            "price": r.get("entry_price"),
            "direction": r.get("direction"),
            "result": r.get("result"),
            "confidence": r.get("confidence"),
            "id": r.get("id"),
        }
        cfd = cfd_map.get(("ML", r.get("id")), {})
        if cfd:
            m["cfd"] = {
                "effective_entry": cfd.get("effective_entry"),
                "sl": cfd.get("sl_price"),
                "tp1": cfd.get("tp1_price"),
                "tp2": cfd.get("tp2_price"),
                "pnl": cfd.get("pnl"),
                "cfd_result": cfd.get("result"),
            }
        m["symbol"] = ml_symbol
        markers.append(m)
    markers.sort(key=lambda x: x.get("ts") or "", reverse=True)
    return markers[:limit]


@router.get("/api/stats")
def get_stats(payout: float = Query(0.82, ge=0.0, le=5.0), _auth=Depends(require_auth)):
    return db.compute_setup_stats(payout=payout)


@router.get("/api/stats/by_timeframe")
def get_stats_by_timeframe(
    payout: float = Query(0.82, ge=0.0, le=5.0), _auth=Depends(require_auth)
):
    """Winrate แยกตาม timeframe (M1/M5) แบบ real-time — {"M1": {...}, "M5": {...}}"""
    return db.compute_setup_stats_by_timeframe(payout=payout)


@router.get("/api/setup/latest")
def get_setup_latest(symbol: str = Query("frxXAUUSD"), _auth=Depends(require_auth)):
    """ผลล่าสุดของ setup_scorer checklist ต่อ timeframe ของสัญลักษณ์
    → {"M1": {...}, "M5": {...}}"""
    return setup_db.fetch_latest_setup_scores(symbol=symbol)


@router.get("/api/setup/latest-all")
def get_setup_latest_all(_auth=Depends(require_auth)):
    """ผลล่าสุดของ setup_scorer checklist ทุกสัญลักษณ์ × ทุก timeframe
    → {"frxXAUUSD": {"M5": {...}}, "frxEURUSD": {"M5": {...}}, ...}"""
    return setup_db.fetch_latest_setup_all_symbols()


@router.get("/api/setup/history")
def get_setup_history(
    timeframe: str = Query("M1", pattern="^(M1|M5)$"),
    limit: int = Query(50, ge=1, le=500),
    symbol: str = Query("frxXAUUSD"),
    _auth=Depends(require_auth),
):
    return setup_db.fetch_recent_setup_scores(timeframe, limit=limit, symbol=symbol)
