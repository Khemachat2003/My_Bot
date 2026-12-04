"""เทสต์ backup 2 ชั้น (ops-resilience) — core export / full zip / checkpoint

หลักการเดียวกับ test_db_characterization: patch DB_PATH ไปยังไฟล์ชั่วคราว
+ patch โฟลเดอร์ของ backup (DATA_DIR/BACKUP_DIR/MODELS_DIR) ไปยัง tmp_path
— ห้ามแตะ data/bot.db และ data/backups/ จริงเด็ดขาด
"""

from __future__ import annotations

import sqlite3
import zipfile

import pytest

import backend.backup as backup
import backend.db as db

SIG_TIME = "2026-01-01T00:00:00+00:00"
TARGET_TIME = "2026-01-01T00:15:00+00:00"
ENTRY_PRICE = 2000.0


@pytest.fixture(autouse=True)
def _reset_backup_state():
    """คืน module state ของ backup (STATE / ตัวนับวัน VACUUM) หลังทุกเทสต์"""
    yield
    backup.STATE["last_run_ts"] = None
    backup.STATE["last_ok_ts"] = None
    backup.STATE["last_error"] = None
    backup._last_vacuum_day = None


@pytest.fixture()
def backup_dirs(temp_db, tmp_path, monkeypatch):
    """ชี้ DATA_DIR/BACKUP_DIR/MODELS_DIR ของ backup ไปยัง tmp_path (กันแตะของจริง)

    DATA_DIR = โฟลเดอร์ที่ temp_db อยู่ → full zip (DATA_DIR/bot.db) หาไฟล์เจอ
    """
    monkeypatch.setattr(backup, "DATA_DIR", temp_db.parent)
    monkeypatch.setattr(backup, "BACKUP_DIR", temp_db.parent / "backups")
    monkeypatch.setattr(backup, "MODELS_DIR", tmp_path / "models")
    return temp_db.parent


def _seed(temp_db):
    """ใส่ข้อมูลตัวอย่างทุกตารางสำคัญ: สัญญาณ (ต้องอยู่ใน core) + prices/ticks (ต้องถูกตัด)"""
    db.insert_setup_signal(
        signal_time=SIG_TIME,
        entry_price=ENTRY_PRICE,
        direction="CALL",
        confidence=0.6,
        horizon_min=15,
        target_time=TARGET_TIME,
    )
    db.insert_ml_signal(
        signal_time=SIG_TIME,
        entry_price=ENTRY_PRICE,
        direction="PUT",
        confidence=0.6,
        horizon_min=15,
        target_time=TARGET_TIME,
    )
    db.insert_price("2026-01-01T00:00:00+00:00", 1.0, 2.0, 0.5, 1.5)
    db.insert_tick("2026-01-01T00:00:05+00:00", 1.5)
    conn = db.get_conn()
    conn.execute(
        "INSERT INTO tick_touch_log (signal_time, symbol, touch_case, direction,"
        " entry_price, ema200_price, horizon_min, target_time, conditions_json,"
        " passed_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (SIG_TIME, "frxXAUUSD", "WICK_BOUNCE", "PUT", 2000.0, 1999.0, 30, TARGET_TIME, "{}", 5),
    )
    conn.commit()
    conn.close()


def test_core_export_excludes_regenerable_tables(temp_db, backup_dirs):
    _seed(temp_db)

    core_path = backup.create_core_export()
    assert core_path is not None and core_path.exists()

    with zipfile.ZipFile(core_path) as zf:
        assert zf.namelist() == ["core.db"]
        with zf.open("core.db") as f:
            tmp_db = backup_dirs / "unpacked.db"
            tmp_db.write_bytes(f.read())

    conn = sqlite3.connect(tmp_db)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        # ตัดตารางที่โตเร็วและสร้างใหม่ได้
        assert "prices" not in tables
        assert "ticks" not in tables
        assert "setup_scores" not in tables
        # ตารางแก่ที่ต้องเก็บครบ (โดยเฉพาะ tick_touch_log = ข้อมูลวิจัย V2)
        for must in (
            "setup_signals",
            "ml_signals",
            "ml_latest",
            "trade_journal",
            "trading_config",
            "macro_1h",
            "tick_touch_log",
            "model_registry",
        ):
            assert must in tables, f"core export ต้องมีตาราง {must}"
        assert conn.execute("SELECT COUNT(*) FROM setup_signals").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM ml_signals").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM tick_touch_log").fetchone()[0] == 1
    finally:
        conn.close()

    # DB ต้นทางไม่ถูกแตะ: prices/ticks ยังอยู่ครบ
    conn = db.get_conn()
    try:
        assert conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM ticks").fetchone()[0] == 1
    finally:
        conn.close()

    # ไฟล์ .db ชั่วคราวต้องถูกลบ (กันสะสมใน data/backups)
    assert not list(backup.BACKUP_DIR.glob("_core_*.db"))


def test_core_export_warns_when_oversize(temp_db, backup_dirs, monkeypatch, capsys):
    _seed(temp_db)
    monkeypatch.setattr(backup, "CORE_ZIP_WARN_MB", 0.0)  # บังคับให้เกินเพื่อทดสอบเส้นเตือน
    core_path = backup.create_core_export()
    assert core_path is not None
    assert "เกิน" in capsys.readouterr().out


def test_run_backup_once_sends_core_and_keeps_full_local(temp_db, backup_dirs, monkeypatch):
    _seed(temp_db)

    sent: list[str] = []

    def fake_send(path, caption, retries=3):
        sent.append(str(path))
        return True

    monkeypatch.setattr(backup, "send_telegram_document", fake_send)
    # ข้าม checkpoint/vacuum ในเทสต์ (จับ DB จริงผ่าน get_conn ของ temp — ไม่จำเป็นต้องทดสอบที่นี่)
    monkeypatch.setattr(backup, "_wal_checkpoint", lambda: None)
    monkeypatch.setattr(backup, "_weekly_vacuum", lambda: None)

    ok = backup.run_backup_once()
    assert ok is True
    assert len(sent) == 1  # ส่งเฉพาะ core export ทาง Telegram

    # full zip ยังถูกสร้างเก็บ local
    full_zips = list(backup.BACKUP_DIR.glob("xauusd_2*.zip"))
    assert len(full_zips) == 1

    # state สำหรับ watchdog ถูกอัปเดต
    assert backup.STATE["last_ok_ts"] is not None
    assert backup.STATE["last_error"] is None


def test_run_backup_once_updates_state_on_send_failure(temp_db, backup_dirs, monkeypatch):
    _seed(temp_db)
    monkeypatch.setattr(backup, "send_telegram_document", lambda *a, **k: False)
    monkeypatch.setattr(backup, "_wal_checkpoint", lambda: None)
    monkeypatch.setattr(backup, "_weekly_vacuum", lambda: None)

    ok = backup.run_backup_once()
    assert ok is False
    assert backup.STATE["last_ok_ts"] is None
    assert backup.STATE["last_error"] is not None


def test_weekly_vacuum_runs_once_per_saturday(monkeypatch, capsys):
    calls: list[str] = []

    class FakeConn:
        def execute(self, sql):
            calls.append(sql)
            return None

        def close(self):
            pass

    import backend.db.connection as conn_mod

    # backup ใช้ from backend.db.connection import get_conn แบบ local-import — patch ที่ module ต้นทาง
    monkeypatch.setattr(conn_mod, "get_conn", lambda: FakeConn())

    from datetime import datetime, timezone

    sat = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)  # เสาร์
    monkeypatch.setattr(backup, "_utcnow", lambda: sat)

    backup._last_vacuum_day = None
    backup._weekly_vacuum()
    backup._weekly_vacuum()  # รอบสองในวันเดียวกันต้องไม่รันซ้ำ

    vacuums = [c for c in calls if c.strip().upper().startswith("VACUUM")]
    assert len(vacuums) == 1
