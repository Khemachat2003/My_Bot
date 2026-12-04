"""
watchdog.py — เฝ้า "ระบบหยุดหายใจ" แล้วแจ้ง Telegram (แก้โรคไฟไหม้เงียบ)
=====================================================================================
บทเรียนจากประวัติ (ดู WORKLOG):
  - notifier ตายเงียบ 3 วันกว่าจะมีใครรู้ (system python ไม่มี joblib + supervisor ยอมแพ้)
  - โมเดลค้าง 117 วันไม่มีใครจับ (auto_retrain ตาย = ไม่มีสัญญาณใหม่)
  - backup ตีกลับ 413 หลายรอบไม่มีการแจ้ง (แค่ print ใน console ที่ไม่มีใครดู)

วิธีเฝ้า (เช็คทุก WATCHDOG_INTERVAL_MIN นาที):
  1. ความสดของข้อมูล — ml_latest / setup_scores ไม่มีแถวใหม่เกิน WATCHDOG_STALE_MIN
     นาที **เฉพาะตอนตลาดเปิด** (อ่าน market_hours.py อย่างเดียว — กันโรง false alarm
     สุดสัปดาห์/ปิดรายวัน 21:00-22:00 UTC)
  2. supervisor ยอมแพ้ — run_live ส่ง Event+ชื่อ process ที่ restart เกิน MAX_RESTART มาให้
  3. backup พัง — อ่าน STATE ของ backend/backup.py (ไม่ ok เกิน 1.5 × ช่วง backup)

ทุกกรณีส่ง Telegram ผ่าน send_telegram โดยจำกัด 1 แจ้ง/ชม./ประเด็น (กันสแปม)

รันเป็น thread ใน run_live.py (เทียบ backup_loop):
    from backend.watchdog import watchdog_loop
    watchdog_loop(stop_event, gave_up_event, gave_up_names)

ตั้งค่าใน .env (ดู .env.example):
    WATCHDOG_ENABLED=true · WATCHDOG_STALE_MIN=30 · WATCHDOG_INTERVAL_MIN=5

⚠️ โมดูลนี้อ่านอย่างเดียวทั้งหมด (DB อ่านผ่าน SELECT เท่านั้น) — ไม่แตะ logic เทรดใด ๆ
"""

from __future__ import annotations

import os
import sys
import threading
import time
from datetime import datetime, timezone

try:
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except Exception:
    pass

from backend.market_hours import market_open_now
from backend.telegram import send_telegram

ENABLED = os.getenv("WATCHDOG_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")
STALE_MIN = float(os.getenv("WATCHDOG_STALE_MIN", "30"))
INTERVAL_MIN = float(os.getenv("WATCHDOG_INTERVAL_MIN", "5"))

ALERT_COOLDOWN_SEC = 3600  # เด็ดขาด: 1 แจ้ง/ชม./ประเด็น (กัน Telegram โดนถล่ม)
BACKUP_GRACE_MULT = 1.5  # backup หลังช่วงปกติ 1.5 × ยังไม่ ok = เตือน

_last_sent: dict[str, float] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_ts(value: str | None) -> datetime | None:
    """แปลง ts ของ DB (ISO เช่น 2026-01-01T00:00:00+00:00) → datetime UTC (None ถ้าเพี้ยน)"""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _read_latest_ts(query: str) -> str | None:
    """SELECT ค่า MAX(ts) จากตาราง (อ่านอย่างเดียว — ตารางไม่มี = None ไม่ crash)"""
    from backend.db.connection import get_conn

    try:
        conn = get_conn()
        try:
            row = conn.execute(query).fetchone()
        finally:
            conn.close()
    except Exception:
        return None  # ตารางยังไม่ถูกสร้าง (เครื่องใหม่/setup_db ยังไม่รัน) = ยังไม่มีข้อมูล
    return row[0] if row else None


def _alert(key: str, message: str) -> bool:
    """ส่ง Telegram พร้อม rate-limit 1 ครั้ง/ชม./key — คืน True เมื่อส่งจริงรอบนี้"""
    now_ts = time.time()
    if now_ts - _last_sent.get(key, 0) < ALERT_COOLDOWN_SEC:
        return False
    sent = send_telegram(message)
    # จำเวลาเมื่อส่งสำเร็จ (หรือส่งไม่ได้ก็จำ — กัน retry ถี่เกินไปจนเป็นสแปมเหมือนกัน)
    _last_sent[key] = now_ts
    print(f"[Watchdog] {'ส่งแล้ว' if sent else 'ส่งไม่สำเร็จ'}: {key}")
    return sent


def _check_staleness(now: datetime | None = None) -> None:
    """เตือนเมื่อข้อมูลเหลืองเกิน STALE_MIN นาที — เฉพาะตอนตลาดเปิดเท่านั้น"""
    now = now or _now()
    if not market_open_now(now):
        return  # ตลาดปิด (สุดสัปดาห์/ปิดรายวัน) — ข้อมูลเหลืองเป็นเรื่องปกติ ไม่เตือน

    checks = [
        ("ml_latest", "SELECT MAX(ts) FROM ml_latest", "🟢 ML (ml_latest) ไม่มีการทายใหม่"),
        (
            "setup_scores",
            "SELECT MAX(ts) FROM setup_scores",
            "🔵 Setup (setup_scores) ไม่มี score ใหม่",
        ),
    ]
    for key, query, label in checks:
        latest = _parse_ts(_read_latest_ts(query))
        if latest is None or (now - latest).total_seconds() > STALE_MIN * 60:
            age = "ไม่มีข้อมูลเลย" if latest is None else f"ล่าสุด {latest:%Y-%m-%d %H:%M} UTC"
            _alert(
                f"stale:{key}",
                f"⚠️ [WATCHDOG] {label} เกิน {STALE_MIN:g} นาที ({age})\n"
                f"ตลาดกำลังเปิด — เช็ค process ของ engine นั้น (อาจตาย/ค้าง) · {now:%Y-%m-%d %H:%M} UTC",
            )


def _check_backup(now: datetime | None = None) -> None:
    """เตือนเมื่อ backup ไม่ ok เกิน 1.5 × ช่วงปกติ (อ่าน STATE ของ backup.py)"""
    if os.getenv("BACKUP_ENABLED", "true").strip().lower() in ("0", "false", "no", "off"):
        return  # ปิด backup ไว้ = ผู้ใช้ตั้งใจ ไม่เตือน

    from backend import backup

    state = backup.STATE
    last_run = state.get("last_run_ts")
    if last_run is None:
        return  # ยังไม่เคยรันเลย (เพิ่งสตาร์ต) — backup_loop จะรันรอบแรกในไม่กี่วินาที
    last_ok = state.get("last_ok_ts")
    limit = backup.INTERVAL_HOURS * 3600 * BACKUP_GRACE_MULT
    if last_ok is not None and (time.time() - last_ok) < limit:
        return  # รอบล่าสุด (หรือรอบก่อน) ยัง ok อยู่
    if (time.time() - last_run) < limit:
        return  # กำลังอยู่ใน grace window ของรอบที่ยังไม่จบ — ให้เวลาก่อน

    err = state.get("last_error") or "ไม่ทราบสาเหตุ"
    _alert(
        "backup:failed",
        "⚠️ [WATCHDOG] backup core export ไม่ส่งสำเร็จเกิน "
        f"{backup.INTERVAL_HOURS:g}×{BACKUP_GRACE_MULT:g} ชม.\nสาเหตุล่าสุด: {err}\n"
        "เช็ค: TELEGRAM_BOT_TOKEN/CHAT_ID · ดิสก์ · log ในหน้าต่าง run_live",
    )


def check_once(now: datetime | None = None) -> None:
    """รอบตรวจเดียว (แยกเป็นฟังก์ชันเพื่อเทสต์ได้)"""
    _check_staleness(now)
    _check_backup(now)


def _drain_gave_up(gave_up_event, gave_up_names: list[str]) -> None:
    """ถ้า supervisor ยอมแพ้ process ไหน → แจ้ง 1 ครั้ง/ชื่อ"""
    if not gave_up_event.is_set():
        return
    while gave_up_names:
        name = gave_up_names.pop(0)
        _alert(
            f"gave-up:{name}",
            f"🛑 [WATCHDOG] supervisor ยอมแพ้แล้ว — process `{name}` restart เกินเพดานและถูกทิ้ง\n"
            "process นี้จะไม่กลับมาเองจน restart run_live — ตามดู log ในหน้าต่าง run_live",
        )
    gave_up_event.clear()


def watchdog_loop(stop_event, gave_up_event=None, gave_up_names: list[str] | None = None) -> None:
    """thread หลัก: เช็คเป็นรอบ + รับฟังเหตุการณ์ supervisor ยอมแพ้"""
    if not ENABLED:
        print("[Watchdog] WATCHDOG_ENABLED=false — ข้ามการเฝ้าระบบ")
        return

    if gave_up_event is None:
        gave_up_event = threading.Event()
    gave_up_names = gave_up_names if gave_up_names is not None else []
    print(
        f"[Watchdog] เริ่มเฝ้า: ความสดของข้อมูล >{STALE_MIN:g} นาที (ตลาดเปิดเท่านั้น)"
        f" · supervisor ยอมแพ้ · backup พัง — เช็คทุก {INTERVAL_MIN:g} นาที"
    )

    while not stop_event.is_set():
        try:
            _drain_gave_up(gave_up_event, gave_up_names)
            check_once()
        except Exception as e:
            print(f"[Watchdog] รอบตรวจ error (ข้ามไปรอบหน้า): {e}")

        # รอเป็นช่วงสั้น ๆ เพื่อรับเหตุการณ์ supervisor ยอมแพ้แบบทันที
        deadline = time.time() + INTERVAL_MIN * 60
        while time.time() < deadline and not stop_event.is_set():
            if gave_up_event.wait(2.0):
                break
