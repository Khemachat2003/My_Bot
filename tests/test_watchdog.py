"""เทสต์ watchdog — เฝ้าระบบหยุดหายใจ (ops-resilience)

หลักการเดียวกับ test_backup: patch DB_PATH/temp DB + monkeypatch send_telegram
เป็นตัวเรียบเก็บข้อความ — ห้ามยิง network จริง ห้ามแตะ data/bot.db จริง
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import backend.db as db
import backend.watchdog as watchdog


@pytest.fixture(autouse=True)
def _reset_watchdog(monkeypatch):
    """แยกสถานะ rate-limit ต่อเทสต์ + ดักจับ Telegram ทุกเทสต์ (กันยิง network จริง)"""
    monkeypatch.setattr(watchdog, "_last_sent", {})
    yield
    watchdog._last_sent.clear()


@pytest.fixture()
def telegram_recorder(monkeypatch):
    sent: list[str] = []

    def fake_send(message, retries=3):
        sent.append(message)
        return True

    monkeypatch.setattr(watchdog, "send_telegram", fake_send)
    return sent


@pytest.fixture()
def market_always_open(monkeypatch):
    monkeypatch.setattr(watchdog, "market_open_now", lambda now=None: True)


@pytest.fixture()
def market_always_closed(monkeypatch):
    monkeypatch.setattr(watchdog, "market_open_now", lambda now=None: False)


def _seed_ml_latest(ts: str) -> None:
    db.upsert_ml_latest("M1", ts, 0.62, 0.38, "CALL", 0.62, 0.57)


def _seed_setup_score(ts: str, temp_setup_db) -> None:
    from backend import setup_db

    setup_db.insert_setup_score(
        ts,
        _dummy_result(),
        symbol="frxXAUUSD",
    )


def _dummy_result():
    from backend.setup_scorer import SetupResult

    return SetupResult(
        timeframe="M1",
        target_hold_minutes=15,
        score=10,
        max_score=15,
        tier="FIRE",
        direction="CALL",
        bias="BULL",
        entry_trigger=True,
        entry_trigger_note="test",
    )


def test_stale_alerts_once_then_rate_limited(
    temp_db, temp_setup_db, telegram_recorder, market_always_open
):
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    stale_ts = (now - timedelta(minutes=120)).isoformat()
    _seed_ml_latest(stale_ts)
    _seed_setup_score(stale_ts, temp_setup_db)

    watchdog.check_once(now)
    assert len(telegram_recorder) == 2  # stale ml_latest + stale setup_scores คนละประเด็น

    # รอบสอง (ยังเหลืองเท่าเดิม) — rate-limit 1 ชม. ต้องไม่ส่งซ้ำ
    watchdog.check_once(now + timedelta(minutes=5))
    assert len(telegram_recorder) == 2


def test_fresh_data_no_alert(temp_db, temp_setup_db, telegram_recorder, market_always_open):
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    _seed_ml_latest(now.isoformat())
    _seed_setup_score(now.isoformat(), temp_setup_db)

    watchdog.check_once(now)
    assert telegram_recorder == []


def test_no_data_alerts_when_market_open(temp_db, telegram_recorder, market_always_open):
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    watchdog.check_once(now)
    # ml_latest ว่าง + setup_scores ยังไม่มีตารางใน temp_db เดี่ยว → ทั้งคู่ต้องเตือน
    assert len(telegram_recorder) == 2
    assert "ไม่มีข้อมูลเลย" in telegram_recorder[0]


def test_market_closed_never_alerts_stale(temp_db, telegram_recorder, market_always_closed):
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    _seed_ml_latest((now - timedelta(days=2)).isoformat())

    watchdog.check_once(now)
    assert telegram_recorder == []


def test_gave_up_alerts_once_per_process(telegram_recorder):
    import threading

    gave_up = threading.Event()

    gave_up_names = ["notifier"]
    gave_up.set()
    watchdog._drain_gave_up(gave_up, gave_up_names)
    assert len(telegram_recorder) == 1
    assert "notifier" in telegram_recorder[0]
    assert gave_up_names == []  # drain เสร็จรายชื่อต้องถูกยกออก
    assert not gave_up.is_set()

    # ชื่อเดิมแจ้งแล้ว (rate-limit) — ชื่อใหม่ต้องแจ้งได้
    gave_up_names.append("auto_retrain")
    gave_up.set()
    watchdog._drain_gave_up(gave_up, gave_up_names)
    assert len(telegram_recorder) == 2


def test_backup_failure_alerts_after_grace(temp_db, telegram_recorder, monkeypatch):
    import time as _time

    from backend import backup

    # รอบล่าสุดรันไปนานแล้ว + ไม่เคย ok + มี error
    monkeypatch.setattr(
        backup,
        "STATE",
        {
            "last_run_ts": _time.time() - (backup.INTERVAL_HOURS * 3600 * 2),
            "last_ok_ts": None,
            "last_error": "ส่ง core export เข้า Telegram ไม่สำเร็จ",
        },
    )

    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    watchdog._check_backup(now)
    assert len(telegram_recorder) == 1
    assert "backup" in telegram_recorder[0].lower()

    # ส่งซ้ำในมุมเดียวกันต้องโดน rate-limit
    watchdog._check_backup(now)
    assert len(telegram_recorder) == 1


def test_backup_recent_ok_no_alert(temp_db, telegram_recorder, monkeypatch):
    import time as _time

    from backend import backup

    monkeypatch.setattr(
        backup,
        "STATE",
        {
            "last_run_ts": _time.time(),
            "last_ok_ts": _time.time(),
            "last_error": None,
        },
    )

    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    watchdog._check_backup(now)
    assert telegram_recorder == []
