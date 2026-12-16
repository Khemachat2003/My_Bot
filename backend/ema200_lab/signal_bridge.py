"""ema200_lab.signal_bridge — Phase 4 (feature flag default OFF).

ส่งเฉพาะ retest_hold_long / retest_hold_short ที่ live observer เพิ่งบันทึก ผ่านท่อ
setup_signals เดิม (setup_signals + cfd_paper_trades + Telegram; setup_feed จะ resolve
ผลและ mirror trade_journal ต่อเอง). ปิดเป็นค่าเริ่มต้น — เปิดด้วย
EMA200_LAB_SIGNAL_ENABLED=1 หรือ config retest_signal_enabled=true.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pandas as pd

from backend import db
from backend.ema200_lab.config import load_config, signal_enabled
from backend.telegram import send_telegram

_RETEST_TYPES = {"retest_hold_long", "retest_hold_short"}


def _build_conditions_log(
    features: list[dict], event: dict, event_id: int
) -> tuple[dict, int, int]:
    log: dict = {
        "_source": "ema200_lab",
        "_ema200_lab_event_id": int(event_id),
        "_event_type": event.get("event_type"),
        "_touch_case": "RETEST_HOLD",
    }
    passed = 0
    total = 0
    passed_feature = None
    for f in features or []:
        key = str(f.get("key") or "")
        if f.get("kind") == "checklist" and key.startswith("c"):
            ok = bool(f.get("passed"))
            log[key] = {"pass": ok, "note": f.get("note") or ""}
            total += 1
            passed += 1 if ok else 0
        elif key == "checklist_passed" and f.get("value") is not None:
            passed_feature = int(round(float(f["value"])))
    if total == 0:
        total = 11
        passed = passed_feature or 0
    return log, passed, total


def emit_retest_signal(
    event: dict,
    features: list[dict],
    event_id: int,
    cfg: dict | None = None,
    db_path: str | None = None,
) -> dict:
    """คืน {'sent': bool, ...}; ไม่ throw ออกไปข้างนอก (observer ต้องไม่ล้มระบบหลัก)."""
    cfg = cfg or load_config()
    if not signal_enabled(cfg):
        return {"sent": False, "reason": "flag_off"}
    try:
        if (event.get("event_type") or "") not in _RETEST_TYPES:
            return {"sent": False, "reason": "not_retest"}
        if int(event.get("duplicate_flag") or 0) == 1:
            return {"sent": False, "reason": "duplicate_cooldown"}
        symbol = event.get("symbol")
        tf = str(event.get("tf") or "M5")
        direction = event.get("direction") or "CALL"
        entry = float(event.get("reference_price"))
        signal_time = str(event.get("bar_time_utc") or datetime.now(timezone.utc).isoformat())
        horizon = 30 if tf == "M5" else 15
        target_time = (pd.Timestamp(signal_time) + pd.Timedelta(minutes=horizon)).isoformat()

        log, passed, total = _build_conditions_log(features or [], event, event_id)
        # กัน duplicate ข้าม restart: event_id เดียวกันไม่ส่งซ้ำ
        try:
            recent = db.fetch_recent_setup_signals(limit=100, symbol=symbol)
            for r in recent:
                try:
                    old = json.loads(r.get("conditions_log_json") or "{}")
                except Exception:
                    continue
                if old.get("_source") == "ema200_lab" and int(
                    old.get("_ema200_lab_event_id") or -1
                ) == int(event_id):
                    return {"sent": False, "reason": "already_sent", "event_id": event_id}
        except Exception:
            pass

        ema200 = float(event.get("ema200") or 0.0)
        dist_pct = abs(entry - ema200) / ema200 * 100.0 if ema200 else 0.0
        conf = round(passed / float(total or 11), 4)
        new_id = db.insert_setup_signal(
            signal_time=signal_time,
            entry_price=entry,
            direction=direction,
            confidence=conf,
            horizon_min=horizon,
            target_time=target_time,
            timeframe=tf,
            score=passed,
            total=total,
            tier="FIRE",
            symbol=symbol,
            ema200_price=ema200,
            dist200_pct=round(dist_pct, 4),
            near_ema200=True,
            crossed_ema100=False,
            importance=1,
            conditions_passed=passed,
            conditions_log_json=json.dumps(log, ensure_ascii=False, default=str),
        )
        try:
            db.insert_cfd_paper_trade(
                signal_id=new_id,
                signal_type="SETUP",
                symbol=symbol,
                direction=direction,
                entry_price=entry,
                entry_time=signal_time,
            )
        except Exception:
            pass
        passed_names = [
            (f.get("key") or "").replace("c", "").replace("_", " ")
            for f in (features or [])
            if f.get("kind") == "checklist" and f.get("passed")
        ]
        msg = (
            f"🔬 [EMA200 LAB RETEST] {event.get('event_type')}\n"
            f"Symbol: {symbol} | TF: {tf} | Direction: {direction}\n"
            f"Entry: {entry:.5f} | EMA200: {ema200:.5f} | Dist: {dist_pct:.3f}%\n"
            f"Score: {passed}/{total} | Hold: {horizon}m\n"
            f"Checklist: {', '.join(passed_names) or 'none'}\n"
            f"เวลาแท่ง: {signal_time}\n"
            f"※ EMA200 Lab research signal (feature flag) — โปรดตรวจสอบก่อนตัดสินใจ"
        )
        try:
            send_telegram(msg)
        except Exception:
            pass
        print(
            f"[ema200_lab] Phase4 signal #{new_id} ({event.get('event_type')}) "
            f"{symbol} {tf} {direction} score={passed}/{total}"
        )
        return {"sent": True, "signal_id": new_id, "event_id": event_id}
    except Exception as e:
        print(f"[ema200_lab] Phase4 signal bridge error: {e}")
        return {"sent": False, "reason": "error", "error": str(e)}
