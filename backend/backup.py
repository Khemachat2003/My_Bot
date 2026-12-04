"""
backup.py — สำรองข้อมูลอัตโนมัติแบบ 2 ชั้น (แก้ปัญหา Telegram 413 ไฟล์ใหญ่เกิน 50MB)
=====================================================================================
รันเป็น thread ใน run_live.py:
  - ครั้งแรกตอน bot สตาร์ต (delay ไม่กี่วิ เพื่อให้ DB พร้อม)
  - แล้วซ้ำทุก BACKUP_INTERVAL_HOURS ชั่วโมง (default 6)

ชั้นที่ 1 — Core export → Telegram (ส่งสำเร็จแน่นอน):
  คัดลอก DB ผ่าน sqlite3 backup API แล้วตัดตารางที่โตเร็วและ "สร้างใหม่ได้"
  (prices / ticks / setup_scores — เป็นข้อมูลราคา/score log ที่เดินเก็บใหม่ตลอด)
  เหลือเฉพาะตารางแก่: สัญญาณ, journal, settings, macro, tick_touch_log (งานวิจัย V2),
  model_registry, daily_stats, cfd paper → zip เล็ก → ส่ง Telegram

ชั้นที่ 2 — Full zip → เก็บ local อย่างเดียว (หมุนเก็บ BACKUP_KEEP_LOCAL ไฟล์):
  bot.db + โมเดล ML + CSV candles ทั้งหมดตามเดิม — ไม่ส่ง Telegram แล้ว
  (เคยส่งแล้วโดน 413 Request Entity Too Large เพราะ DB GB-level เกินลิมิต ~50MB)

การดูแล DB (ทุกรอบ backup):
  - PRAGMA wal_checkpoint(TRUNCATE) — คืนพื้นที่ไฟล์ -wal ที่สะสม
  - VACUUM สัปดาห์ละครั้ง (วันเสาร์ UTC) — คืนพื้นที่จากแถวที่ถูกลบ; ถ้า DB busy จะข้าม
    ไปก่อนแบบ log ไว้ ไม่ crash (ระบบเปิด SQLite WAL หลาย process พร้อมกัน)

ตั้งค่าใน .env (ดู .env.example):
    BACKUP_ENABLED=true
    BACKUP_INTERVAL_HOURS=6
    BACKUP_KEEP_LOCAL=10     (เก็บไฟล์ zip เต็มไว้กี่อันใน data/backups/)

สถานะรอบล่าสุดเก็บที่ตัวแปร STATE ให้ backend/watchdog.py อ่านเตือนเมื่อ backup พัง
"""

from __future__ import annotations

import os
import sqlite3
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

try:
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except Exception:
    pass

from backend.telegram import send_telegram_document

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
MODELS_DIR = ROOT_DIR / "backend" / "ml_forecaster"
BACKUP_DIR = DATA_DIR / "backups"

INTERVAL_HOURS = float(os.getenv("BACKUP_INTERVAL_HOURS", "6"))
KEEP_LOCAL = int(os.getenv("BACKUP_KEEP_LOCAL", "10"))
FIRST_DELAY_SEC = 10

# ตารางที่ตัดออกจาก core export (โตเร็ว + เดินสร้างใหม่เองได้ — เก็บแล้ว zip จะลอยเกิน 50MB)
# ⚠️ ห้ามใส่ tick_touch_log ตรงนี้เด็ดขาด: เป็นชุดข้อมูลวิจัย V2 shadow ที่กำลังวัดผลอยู่
CORE_EXCLUDE_TABLES = ("prices", "ticks", "setup_scores")

# เกณฑ์เตือน (Telegram Bot API รับไฟล์ได้จริง ~50MB — เผื่อช่วงไว้ที่ 45)
CORE_ZIP_WARN_MB = 45

# สถานะรอบล่าสุด — watchdog อ่านค่านี้ (ไม่ต้องมี IPC อะไรเพิ่ม)
STATE: dict = {
    "last_run_ts": None,  # time.time() ของรอบล่าสุดที่รัน (สำเร็จหรือไม่ก็ตาม)
    "last_ok_ts": None,  # time.time() ของรอบล่าสุดที่ core export ส่งเข้า Telegram สำเร็จ
    "last_error": None,  # ข้อความ error รอบล่าสุด (None = ไม่มี)
}

_last_vacuum_day: str | None = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _collect_files() -> list[tuple[Path, str]]:
    """รวบรวมไฟล์ที่จะสำรอง (ชั้นที่ 2 — full zip) → [(เส้นทางจริง, ชื่อใน zip)]"""
    files: list[tuple[Path, str]] = []

    db_path = DATA_DIR / "bot.db"
    if db_path.exists():
        files.append((db_path, "bot.db"))

    for f in sorted(MODELS_DIR.glob("*.joblib")):
        files.append((f, f"models/{f.name}"))

    for f in sorted(DATA_DIR.glob("*.csv")):
        files.append((f, f"data/{f.name}"))

    return files


def create_backup() -> Path | None:
    """ชั้นที่ 2: สร้าง full zip (DB+โมเดล+CSV) ที่ data/backups/xauusd_*.zip เก็บ local
    คืน Path ของไฟล์ที่สร้าง (หรือ None ถ้าไม่มีอะไรจะสำรอง)"""
    files = _collect_files()
    if not files:
        print("[Backup] ไม่พบไฟล์ที่จะสำรอง (data/bot.db หาย?)")
        return None

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = _utcnow().strftime("%Y%m%d_%H%M%S")
    out_path = BACKUP_DIR / f"xauusd_{stamp}.zip"

    total = 0
    try:
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for real_path, arcname in files:
                zf.write(real_path, arcname)
                total += real_path.stat().st_size
    except Exception as e:
        print(f"[Backup] สร้าง zip ไม่สำเร็จ: {e}")
        try:
            out_path.unlink(missing_ok=True)
        except Exception:
            pass
        return None

    print(
        f"[Backup] full zip {out_path.name} ({total / 1e6:.1f} MB, {len(files)} ไฟล์) — เก็บ local อย่างเดียว"
    )
    _prune_old_backups()
    return out_path


def create_core_export() -> Path | None:
    """ชั้นที่ 1: คัดลอก DB ผ่าน sqlite3 backup API (ปลอดภัยกับ WAL หลาย writer)
    แล้วตัดตารางที่โตเร็วใน "สำเนา" (ไม่แตะ DB จริง) → VACUUM สำเนา → zip เล็ก
    คืน Path ของ core zip (หรือ None ถ้าทำไม่สำเร็จ)"""
    from backend.db.connection import get_conn

    stamp = _utcnow().strftime("%Y%m%d_%H%M%S")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    tmp_db = BACKUP_DIR / f"_core_{stamp}.db"
    out_path = BACKUP_DIR / f"xauusd_core_{stamp}.zip"

    src = None
    dst = None
    try:
        src = get_conn()
        dst = sqlite3.connect(tmp_db)
        src.backup(dst)  # snapshot สมบูรณ์แม้มี writer อื่นรันอยู่
    except Exception as e:
        print(f"[Backup] คัดลอก DB สำหรับ core export ไม่สำเร็จ: {e}")
        tmp_db.unlink(missing_ok=True)
        return None
    finally:
        # close เป็น idempotent — ปิดทั้งสองทางกันไฟล์ค้างในมือบน Windows
        for conn in (dst, src):
            try:
                if conn is not None:
                    conn.close()
            except Exception:
                pass

    try:
        drop_conn = sqlite3.connect(tmp_db)
        try:
            for table in CORE_EXCLUDE_TABLES:
                drop_conn.execute(f"DROP TABLE IF EXISTS {table}")
            drop_conn.commit()
        finally:
            drop_conn.close()

        # VACUUM สำเนา (ไฟล์ชั่วคราว — ไม่มีใครแย่ง รันได้เสมอ) ให้ zip เล็กสุด
        vacuum_conn = sqlite3.connect(tmp_db)
        try:
            vacuum_conn.execute("VACUUM")
        finally:
            vacuum_conn.close()

        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            zf.write(tmp_db, "core.db")
    except Exception as e:
        print(f"[Backup] สร้าง core export ไม่สำเร็จ: {e}")
        try:
            out_path.unlink(missing_ok=True)
        except Exception:
            pass
        return None
    finally:
        tmp_db.unlink(missing_ok=True)

    size_mb = out_path.stat().st_size / 1e6
    if size_mb > CORE_ZIP_WARN_MB:
        print(
            f"[Backup] ⚠️ core zip ใหญ่ {size_mb:.1f} MB (เกิน {CORE_ZIP_WARN_MB} MB)"
            " — เสี่ยงโดน Telegram 413 ควรตรวจตารางที่โตผิดปกติ (scripts/diagnostics/db_sizes.py)"
        )
    print(
        f"[Backup] core export {out_path.name} ({size_mb:.2f} MB) — ตัด {', '.join(CORE_EXCLUDE_TABLES)}"
    )
    return out_path


def _prune_old_backups():
    """ลบไฟล์ zip เต็มเก่าเกิน KEEP_LOCAL ไฟล์ (เก็บเฉพาะล่าสุด)"""
    try:
        zips = sorted(BACKUP_DIR.glob("xauusd_*.zip"), key=lambda p: p.stat().st_mtime)
        for old in zips[:-KEEP_LOCAL]:
            old.unlink(missing_ok=True)
            print(f"[Backup] ลบ backup เก่า: {old.name}")
    except Exception as e:
        print(f"[Backup] prune ไม่สำเร็จ: {e}")


def _wal_checkpoint() -> None:
    """คืนพื้นที่ไฟล์ -wal (ทุกรอบ backup) — fail แค่ log ไม่ crash"""
    from backend.db.connection import get_conn

    try:
        conn = get_conn()
        try:
            busy, _, _ = conn.execute("PRAGMA wal_checkpoint(TRUNCATE);").fetchone()
            if busy:
                print("[Backup] wal_checkpoint: มี reader ค้าง (busy) — คืนพื้นที่ไม่ครบ ไว้รอบหน้า")
            else:
                print("[Backup] wal_checkpoint(TRUNCATE) เรียบร้อย")
        finally:
            conn.close()
    except Exception as e:
        print(f"[Backup] wal_checkpoint ไม่สำเร็จ (ข้าม): {e}")


def _weekly_vacuum() -> None:
    """VACUUM DB จริงสัปดาห์ละครั้ง (วันเสาร์ UTC) — ถ้า DB busy ข้ามไปรอบหน้า ไม่ crash

    VACUUM กับ SQLite WAL ที่มีหลาย process เขียนพร้อมกันอาจโดน lock — บรรจุ
    try/except ไว้แล้ว ผิดหวังรอบนี้ยังมีรอบถัดไป (ทุก 6 ชม. ในวันเสาร์)
    """
    global _last_vacuum_day
    now = _utcnow()
    if now.weekday() != 5:  # 5 = เสาร์
        return
    today = now.strftime("%Y-%m-%d")
    if _last_vacuum_day == today:
        return

    from backend.db.connection import get_conn

    _last_vacuum_day = today  # กันซ้ำในวันเดียวกัน แม้รอบนี้จะ fail
    try:
        conn = get_conn()
        try:
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("VACUUM;")
            print("[Backup] VACUUM สัปดาห์ละครั้ง เรียบร้อย")
        finally:
            conn.close()
    except Exception as e:
        print(f"[Backup] VACUUM ไม่สำเร็จ (DB busy?) — ไว้รอบถัดไป: {e}")


def run_backup_once() -> bool:
    """รอบ backup เต็ม: full zip (local) → checkpoint/VACUUM → core export ส่ง Telegram
    คืน True เมื่อ core export ส่งเข้า Telegram สำเร็จ"""
    STATE["last_run_ts"] = time.time()

    # ชั้นที่ 2 ก่อน: full zip เก็บ local (ล้มไม่ blocking — core export ยังต้องส่งได้)
    if create_backup() is None:
        STATE["last_error"] = "create_backup ล้มเหลว (full zip local)"
        print("[Backup] ⚠️ full zip ล้มเหลว — ยังทำ core export ต่อ")

    _wal_checkpoint()
    _weekly_vacuum()

    core_path = create_core_export()
    if core_path is None:
        STATE["last_error"] = "create_core_export ล้มเหลว"
        print("[Backup] ❌ core export ล้มเหลว — ไม่มีอะไรส่ง Telegram รอบนี้")
        return False

    size_mb = core_path.stat().st_size / 1e6
    caption = (
        f"📦 [BACKUP CORE] XAUUSD Bot\n"
        f"ไฟล์: {core_path.name}\n"
        f"ขนาด: {size_mb:.2f} MB\n"
        f"เวลา: {_utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC\n"
        f"ตัดตารางราคา/score ที่สร้างใหม่ได้: {', '.join(CORE_EXCLUDE_TABLES)}\n"
        f"เก็บครบ: สัญญาณ · journal · settings · macro · tick_touch (V2) · registry"
    )
    ok = send_telegram_document(core_path, caption)
    if ok:
        STATE["last_ok_ts"] = time.time()
        STATE["last_error"] = None
        print(f"[Backup] ส่ง core export เข้า Telegram สำเร็จ — รอบถัดไปใน {INTERVAL_HOURS:g} ชม.")
    else:
        STATE["last_error"] = "ส่ง core export เข้า Telegram ไม่สำเร็จ"
        print(
            "[Backup] ❌ ส่ง core export ไม่สำเร็จ (ยังไม่มี TELEGRAM config หรือ network?) — ลองใหม่รอบหน้า"
        )
    return ok


def backup_loop(stop_event) -> None:
    """thread หลัก: backup ตอนเริ่ม + รอทุก INTERVAL_HOURS"""
    # รอสักครู่หลัง bot สตาร์ต ให้ DB สร้าง/พร้อมก่อน
    deadline = time.time() + FIRST_DELAY_SEC
    while time.time() < deadline:
        if stop_event.wait(min(1.0, max(0, deadline - time.time()))):
            return

    while not stop_event.is_set():
        try:
            run_backup_once()
        except Exception as e:
            STATE["last_error"] = f"exception: {e}"
            print(f"[Backup] error: {e}")
        try:
            stop_event.wait(INTERVAL_HOURS * 3600)
        except Exception:
            pass
