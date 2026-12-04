# Runbook — เริ่ม/หยุด/ตรวจสุขภาพระบบ

> คำสั่งทั้งหมดรันจาก root ของโปรเจกต์ บน VPS (Linux)

## เริ่มระบบ

```bash
# วิธีที่ 1 — Docker (deploy ปกติ, อ่าน DEPLOY.md)
docker compose up -d --build

# วิธีที่ 2 — systemd (host process)
sudo systemctl start xauusd-bot

# วิธีที่ 3 — รันตรงๆ (ทดสอบ)
./venv/Scripts/python.exe run_live.py        # Windows
./venv/bin/python run_live.py                # Linux
```

## หยุดระบบ

```bash
docker compose down               # Docker
sudo systemctl stop xauusd-bot    # systemd
```

## ตรวจสุขภาพ (จากในเครื่อง VPS)

```bash
curl -s -u "$DASHBOARD_USER:$DASHBOARD_PASS" http://127.0.0.1:8000/api/health  # API ตอบไหม
docker compose ps                     # supervisor ครบไหม
docker compose logs --tail 50 setup_feed   # ตัว feed ผิดพลาดล่าสุด
```

- ครบ 5 supervisor: setup_feed / notifier / api / macro_feed / backup (ดู `docker compose ps`)

## สัญญาณว่าระบบกำลังทำงานถูกต้อง

1. `data/bot.db` มีแถวใหม่ใน `setup_signals` ตามรอบตลาด (M1/M5)
2. Dashboard login ได้ + กราฟวิ่ง (Deriv feed ตอบ)
3. Telegram ได้รับแจ้งเมื่อมีสัญญาณ FIRE ใหม่
4. `executor/mt5_executor.py` (เครื่อง Windows) มี log รับสัญญาณเมื่อมี FIRE

## ปัญหาที่พบบ่อย

| อาการ | เช็ค | แก้ |
|---|---|---|
| Deriv feed หลุดวน reconnect | `docker compose logs deriv_feed` | ดู `scripts/diagnostics/test_connection.py` / firewall |
| API 401 จากภายนอก | .env DASHBOARD_USER/PASS ยังเป็นค่าเริ่มต้น | ตั้งค่าใหม่ (ระบบบล็อกภายนอกเมื่อใช้ค่าเริ่มต้น) |
| ไม่มีสัญญาณใหม่ | ตลาดปิด? เช็ค `scripts/diagnostics/check_setup.py` | รอตลาดเปิด (ดู market_hours.py) |
| MT5 ไม่ส่งออเดอร์ | บัญชี demo login? `--dry-run` ได้ไหม | ดู log executor + เช็ค MT5 terminal |
| เทลีแกรมไม่ส่ง | ดู `telegram_log` ตาราง | token/chat id ใน .env |

## Backup

- `backend/backup.py` รันอัตโนมัติใน run_live → **2 ชั้น** (แก้ปัญหา Telegram 413 ไฟล์ >50MB):
  - **ชั้น 1 core export** → ส่งเข้า Telegram ทุก `BACKUP_INTERVAL_HOURS` ชม. — DB สำเนาตัดตาราง
    ที่สร้างใหม่ได้ (`prices`/`ticks`/`setup_scores`) เหลือตารางแก่ครบ (สัญญาณ/journal/settings/macro/
    **tick_touch_log งานวิจัย V2**/registry) — ไฟล์เล็ก ส่งสำเร็จแน่นอน
  - **ชั้น 2 full zip** (DB+โมเดล+CSV) → เก็บ local หมุน `BACKUP_KEEP_LOCAL` ไฟล์ ที่ `data/backups/` (ไม่ส่ง Telegram)
- Restore core: หยุด supervisor → แทน `data/bot.db` ด้วย `core.db` ใน zip → เริ่มใหม่
  (ตาราง prices/ticks/setup_scores จะงอกใหม่เองจาก Deriv feed)
- Restore full zip: หยุด supervisor → แทน `data/bot.db` + models/ + data/ ตามโครงใน zip → เริ่มใหม่

## การดูแลขนาด DB (สำคัญกับ VPS ดิสก์ 23GB)

- **วัดก่อนเสมอ**: `python -m scripts.diagnostics.db_sizes` (read-only, มี `--db` สำหรับชี้ไฟล์อื่น)
  บน VPS: `docker exec -i xauusd-bot python -m scripts.diagnostics.db_sizes`
- **อัตโนมัติอยู่แล้ว** (ในวงจร backup): `PRAGMA wal_checkpoint(TRUNCATE)` ทุกรอบ — คืนพื้นที่ไฟล์ `-wal`
  + `VACUUM` สัปดาห์ละครั้ง (วันเสาร์ UTC; DB busy จะข้ามไปรอบถัดไปเอง)
- **นโยบาย prune (ตัดสินหลังวัดเท่านั้น)**:
  - `prices` (cap 50,000 แถว/symbol) และ `ticks` (cap 10,000) — มีกลไกตัดเองอยู่แล้ว (`backend/db/prices.py`) ไม่ต้องแตะ
  - `setup_scores` — score log ต่อ poll โตเร็วสุด; ตัดได้เป็นระยะ (`DELETE` เก่าเกิน 7-30 วัน + `VACUUM`)
    เมื่อไม่ได้ใช้วิเคราะห์ย้อนหลัง (เคยตัดบน VPS 2026-10-31: 498,970 → 41,436 แถว, DB 1.85GB → 223MB)
  - `tick_touch_log` — **ห้าม prune ระหว่าง V2 shadow วัดผล** (เป็นชุดข้อมูลตัดสินเกต);
    เมื่อ V2 ตัดสินแล้ว จึงพิจารณาเก็บเฉพาะ resolved ล่าสุด 6-12 เดือน
- ปัจจุบัน `bot.db` ไม่มี WAL/SHM ค้างและตารางทุกตัวมี cap/prune แล้ว — ถ้าไฟล์กลับมาโตผิดปกติ
  ให้เริ่มจาก `db_sizes` → ดูว่าตารางไหนวิ่งหนี cap ก่อนเสมอ

## Watchdog (แจ้งเตือนเมื่อระบบหยุดหายใจ — ไม่ใช่แจ้งเมื่อมีสัญญาณ)

- `backend/watchdog.py` รันเป็น thread ใน run_live เช็คทุก 5 นาที:
  ① `ml_latest` / `setup_scores` เหลือง (ไม่มีข้อมูลใหม่เกิน `WATCHDOG_STALE_MIN` นาที **ตอนตลาดเปิด**)
  ② supervisor ยอมแพ้ตาม process (restart เกิน MAX_RESTART ใน run_live)
  ③ backup core export ไม่ได้ส่งสำเร็จเกิน 1.5 × ช่วง backup
- ทุกกรณีแจ้ง Telegram จำกัด 1 ครั้ง/ชม./ประเด็น — ตลาดปิด (เสาร์-อาทิตย์/21:00-22:00 UTC) ไม่เตือนเรื่องเหลือง
- ปิดได้: `WATCHDOG_ENABLED=false` ใน .env
