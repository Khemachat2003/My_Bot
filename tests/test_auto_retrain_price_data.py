"""test_auto_retrain_price_data.py — กันแถวขยะ CSV ทำ auto_retrain crash

บั๊กจริงบน VPS (10 ต.ค. 2026): deriv_R_100_60s.csv มีแถวขยะ "0" หนึ่งแถว
→ pd.read_csv(parse_dates=["datetime"]) ได้ index เป็น object
→ `df.index.tz` crash AttributeError → auto_retrain ตายทุกรอบทุก 6 ชม.
→ โมเดลไม่ถูกเทรนใหม่ตั้งแต่ 2 ส.ค. — เทสต์นี้การันตีว่าแถวเสียถูกข้ามเงียบ ๆ
"""

from __future__ import annotations

import pandas as pd

import backend.ml_forecaster.auto_retrain as ar


def _write_csv(path, body: str) -> None:
    path.write_text("datetime,open,high,low,close,volume\n" + body, encoding="utf-8")


def test_garbage_row_does_not_crash(tmp_path, monkeypatch):
    """แถวขยะ "0" + วันที่เพี้ยน ต้องถูกข้าม ไม่ crash และได้ index tz-aware UTC"""
    _write_csv(
        tmp_path / "deriv_frxXAUUSD_60s.csv",
        (
            "2026-10-01 00:00:00+00:00,4000.0,4001.0,3999.0,4000.5,0\n"
            "0\n"  # แถวขยะแบบเดียวกับที่เจอบน VPS
            "bad-date,x,x,x,x,0\n"  # วันที่เพี้ยน + ตัวเลขเพี้ยน
            "2026-10-01 00:05:00+00:00,4000.5,4002.0,4000.0,4001.0,0\n"
        ),
    )
    monkeypatch.setattr(
        ar,
        "_load_prices_from_db",
        lambda *a, **k: pd.DataFrame(columns=["open", "high", "low", "close", "volume"]),
    )
    df = ar._load_price_data(data_dir=tmp_path)
    # 2 แท่งจริง (00:00 + 00:05) — หลัง resample M5 ยังแยกกัน
    assert len(df) == 2
    assert isinstance(df.index, pd.DatetimeIndex)
    assert df.index.tz is not None


def test_empty_and_missing_files_return_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(
        ar,
        "_load_prices_from_db",
        lambda *a, **k: pd.DataFrame(columns=["open", "high", "low", "close", "volume"]),
    )
    df = ar._load_price_data(data_dir=tmp_path)
    assert df.empty
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]


def test_numeric_garbage_filtered(tmp_path, monkeypatch):
    """ตัวเลขเพี้ยน (text ในคอลัมน์ OHLC) ต้องถูกกรองออก"""
    _write_csv(
        tmp_path / "deriv_frxXAUUSD_60s.csv",
        (
            "2026-10-01 00:00:00+00:00,not-num,4001,3999,4000,0\n"
            "2026-10-01 00:05:00+00:00,500,501,499,500.5,0\n"
        ),
    )
    monkeypatch.setattr(
        ar,
        "_load_prices_from_db",
        lambda *a, **k: pd.DataFrame(columns=["open", "high", "low", "close", "volume"]),
    )
    df = ar._load_price_data(data_dir=tmp_path)
    assert len(df) == 1
    assert float(df["close"].iloc[0]) == 500.5


def test_other_symbol_file_is_never_loaded(tmp_path, monkeypatch):
    """ไฟล์ deriv_R_100_60s.csv ต้องไม่ถูกอ่านเลย (เดิมเคยถูกใช้เป็น 'ตัวสำรอง')"""
    _write_csv(
        tmp_path / "deriv_R_100_60s.csv",
        "2026-10-01 00:00:00+00:00,500,501,499,500.5,0\n",
    )
    monkeypatch.setattr(
        ar,
        "_load_prices_from_db",
        lambda *a, **k: pd.DataFrame(columns=["open", "high", "low", "close", "volume"]),
    )
    df = ar._load_price_data(data_dir=tmp_path)
    assert df.empty


def test_mislabeled_price_level_is_skipped(tmp_path, monkeypatch):
    """ไฟล์ที่ตั้งชื่อ XAUUSD แต่ราคา ~600 (คนละ symbol) ต้องถูกข้าม ไม่ปนเข้า dataset"""
    _write_csv(
        tmp_path / "deriv_frxXAUUSD_60s.csv",
        "2026-10-01 00:00:00+00:00,500,501,499,500.5,0\n"
        "2026-10-01 00:05:00+00:00,500,501,499,500.5,0\n",
    )
    _write_csv(
        tmp_path / "deriv_frxXAUUSD_300s.csv",
        "2026-10-01 00:00:00+00:00,4000,4002,3998,4001,0\n"
        "2026-10-01 00:05:00+00:00,4001,4003,3999,4002,0\n",
    )
    monkeypatch.setattr(
        ar,
        "_load_prices_from_db",
        lambda *a, **k: pd.DataFrame(
            {
                "open": [4000.0],
                "high": [4001.0],
                "low": [3999.0],
                "close": [4000.5],
                "volume": [0.0],
            },
            index=pd.DatetimeIndex(["2026-10-01 01:00:00+00:00"], name="datetime"),
        ),
    )
    df = ar._load_price_data(data_dir=tmp_path)
    assert not df.empty
    # ต้องเหลือเฉพาะระดับราคา XAUUSD (~4,000) — ไม่มี 500 หลุดเข้ามา
    assert (df["close"] > 3000).all()


def test_load_prices_from_db(temp_db):
    """_load_prices_from_db ดึงจากตาราง prices จริง (patch DB ชั่วคราวตาม conftest)"""
    import backend.db as db

    db.insert_price("2026-10-30T10:00:00+00:00", 4000.0, 4001.0, 3999.0, 4000.5, symbol="frxXAUUSD")
    db.insert_price("2026-10-30T10:01:00+00:00", 4000.5, 4002.0, 4000.0, 4001.0, symbol="frxXAUUSD")
    df = ar._load_prices_from_db()
    assert len(df) == 2
    assert isinstance(df.index, pd.DatetimeIndex)
    assert df.index.tz is not None
    # query ORDER BY ts DESC → แถวใหม่สุด (10:01) อยู่แถวแรก
    assert float(df["close"].iloc[0]) == 4001.0
    assert float(df["close"].iloc[-1]) == 4000.5
    # volume เติม 0.0 ให้ครบ schema เดียวกับ CSV
    assert float(df["volume"].iloc[-1]) == 0.0


# ── refresh CSV cache ก่อนเทรน (ปิดช่องโมเดลค้างเป็นเดือน — ops-resilience) ──


def _patch_backfill_recorder(monkeypatch):
    """ดักการเรียก backfill ให้เป็น recorder (ไม่ยิง network จริง)"""
    calls: list[dict] = []

    def fake_backfill(symbol, granularity=60, days=14, chunk_size=5000, pause_sec=1.0):
        calls.append({"symbol": symbol, "granularity": granularity, "days": days})
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

    import backend.data_feed.backfill as backfill_mod

    monkeypatch.setattr(backfill_mod, "backfill", fake_backfill)
    return calls


def test_refresh_stale_csv_missing_files_triggers_backfill(tmp_path, monkeypatch):
    """ไม่มี CSV เลย → ต้องเรียก backfill (เคสเครื่องใหม่/VPS เพิ่ง boot)"""
    calls = _patch_backfill_recorder(monkeypatch)
    monkeypatch.setattr(ar, "ROOT", tmp_path)  # data/ ของ tmp ไม่มีไฟล์
    assert ar._refresh_stale_csv() is True
    assert len(calls) == 1
    assert calls[0]["symbol"] == ar.TRAIN_SYMBOL
    assert calls[0]["granularity"] == 60


def test_refresh_stale_csv_fresh_file_skips_backfill(tmp_path, monkeypatch):
    """CSV ใหม่ (mtime ตอนนี้) → ไม่ต้อง refresh"""
    import os

    calls = _patch_backfill_recorder(monkeypatch)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    csv = data_dir / f"deriv_{ar.TRAIN_SYMBOL}_60s.csv"
    csv.write_text("datetime,open,high,low,close,volume\n", encoding="utf-8")
    os.utime(csv, None)  # mtime = ตอนนี้
    monkeypatch.setattr(ar, "ROOT", tmp_path)
    assert ar._refresh_stale_csv() is False
    assert calls == []


def test_refresh_stale_csv_old_file_triggers_backfill(tmp_path, monkeypatch):
    """CSV เก่าเกิน CSV_MAX_AGE_HOURS → ต้อง refresh (เคสจริง VPS: cache ค้างเป็นเดือน)"""
    import os
    import time as _time

    calls = _patch_backfill_recorder(monkeypatch)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    csv = data_dir / f"deriv_{ar.TRAIN_SYMBOL}_60s.csv"
    csv.write_text("datetime,open,high,low,close,volume\n", encoding="utf-8")
    old = _time.time() - (ar.CSV_MAX_AGE_HOURS * 3600 * 2)
    os.utime(csv, (old, old))
    monkeypatch.setattr(ar, "ROOT", tmp_path)
    assert ar._refresh_stale_csv() is True
    assert len(calls) == 1


def test_refresh_stale_csv_network_failure_does_not_raise(tmp_path, monkeypatch):
    """backfill พัง (network) → ต้อง log แล้วใช้ของเดิมต่อ ไม่ทำให้รอบเทรนตาย"""
    import backend.data_feed.backfill as backfill_mod

    def broken_backfill(*a, **k):
        raise RuntimeError("Deriv API error: network")

    monkeypatch.setattr(backfill_mod, "backfill", broken_backfill)
    monkeypatch.setattr(ar, "ROOT", tmp_path)  # ไม่มี CSV เลย → ต้องพยายาม refresh
    assert ar._refresh_stale_csv() is False  # ไม่ raise, คืน False = ใช้ของเดิมต่อ
