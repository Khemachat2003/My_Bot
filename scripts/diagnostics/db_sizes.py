"""db_sizes.py — วัดขนาดจริงของ DB รายตาราง (read-only) เพื่อตัดสินจุดที่กินดิสก์

ทำไมมีไฟล์นี้: bot.db เคยโตถึง 1.85GB จนดิสก์ VPS 23GB เต็ม แต่ไม่มีเครื่องมือบอกว่า
"ตารางไหน" กินพื้นที่จริง — สคริปต์นี้รายงานให้เห็นทีเดียวจบก่อนตัดสิน prune อะไร

วิธีใช้ (local):
    ./venv/Scripts/python.exe -m scripts.diagnostics.db_sizes
    ./venv/Scripts/python.exe -m scripts.diagnostics.db_sizes --db data/bot.db

บน VPS (read-only ผ่าน docker exec):
    docker exec -i xauusd-bot python -m scripts.diagnostics.db_sizes

หลักการ: อ่านอย่างเดียว 100% — ไม่เขียน/แก้/ลบอะไรใน DB เด็ดขาด
ขนาดต่อตารางมาจาก virtual table "dbstat" (รวม index ของตารางนั้น);
ถ้า build ของ sqlite ไม่มี dbstat จะรายงานเฉพาะจำนวนแถวแทน
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _fmt_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def main() -> int:
    parser = argparse.ArgumentParser(description="รายงานขนาดตารางของ bot.db (read-only)")
    parser.add_argument(
        "--db",
        default=str(ROOT / "data" / "bot.db"),
        help="พาธไฟล์ DB (default: data/bot.db)",
    )
    args = parser.parse_args()
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"❌ ไม่พบไฟล์ DB: {db_path}")
        return 1

    # ขนาดไฟล์ db / -wal / -shm (wal ที่สะสมเป็นตัวกินพื้นที่แฝงที่คนมักลืม)
    print(f"DB: {db_path}")
    for suffix, label in (("", "ไฟล์หลัก"), ("-wal", "WAL"), ("-shm", "SHM")):
        p = Path(str(db_path) + suffix)
        if p.exists():
            print(f"  {label:9s} {p.name:20s} {_fmt_bytes(p.stat().st_size)}")
    print()

    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        tables = [
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        ]
        has_dbstat = bool(
            conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='dbstat'"
            ).fetchone()[0]
        )

        rows = []
        for t in tables:
            count = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            size = None
            if has_dbstat:
                try:
                    size = conn.execute(
                        "SELECT COALESCE(SUM(pgsize), 0) FROM dbstat WHERE name = ?", (t,)
                    ).fetchone()[0]
                except sqlite3.OperationalError:
                    size = None
            rows.append((t, count, size))

        if has_dbstat:
            rows.sort(key=lambda r: -(r[2] or 0))
            print(f"{'ตาราง':24s} {'ขนาด(รวม index)':>14s} {'แถว':>10s}")
            print("-" * 52)
            total = 0
            for t, count, size in rows:
                sz = size or 0
                total += sz
                print(f"{t:24s} {_fmt_bytes(sz):>14s} {count:>10,d}")
            print("-" * 52)
            print(f"{'รวม':24s} {_fmt_bytes(total):>14s}")
        else:
            rows.sort(key=lambda r: -r[1])
            print("(sqlite build นี้ไม่มี dbstat — รายงานเฉพาะจำนวนแถว)")
            print(f"{'ตาราง':24s} {'แถว':>10s}")
            for t, count, _ in rows:
                print(f"{t:24s} {count:>10,d}")
    finally:
        conn.close()

    print(
        "\nหมายเหตุ: หาก WAL ใหญ่ → backup รอบถัดไปจะ wal_checkpoint(TRUNCATE) ให้เอง"
        " · VACUUM ทำเฉพาะวันเสาร์ (ดู backend/backup.py)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
