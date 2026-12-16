# Tick Touch Research — multi-horizon (เวลาถือ) v2

> **อ่านอย่างเดียวต่อระบบเทรด** — `_check_tick_touch` ใน `setup_feed.py` เป็น RESEARCH MODE
> (ไม่ส่งสัญญาณ/ไม่ลง `setup_signals`/ไม่ส่ง Telegram/ไม่เข้า MT5) · config เวอร์ชันเดียว:
> `backend/tick_touch_config.json` (`version = tick_touch_research_v2`)

## แนวคิด (ตามที่เจ้าของกำหนด)
- **M1 (1 TF)**: จบหลักที่ **15 นาที** (`primary_horizon_by_tf.M1 = 15` แท่ง)
- **M5 (5 TF)**: จบหลักที่ **30 นาที** (`primary_horizon_by_tf.M5 = 6` แท่ง × 5 นาที)
- เก็บผลย่อยทุก horizon เพื่อดูว่า **ถ้าถือครบ primary แล้วแพ้ แต่ถือสั้นกว่า (1/2/3/5/10 นาที ฯลฯ) กลับชนะ** หรือไม่

| TF | horizons (แท่ง) | horizons (นาทีจริง) | primary |
|---|---|---|---|
| M1 | 1,2,3,5,10,15,20,30,40 | 1,2,3,5,10,15,20,30,40 | 15 นาที |
| M5 | 1,2,3,5,6,10,20,40 | 5,10,15,25,30,50,100,200 | 30 นาที |

> ปัจจุบัน live trigger ของ Tick Touch อ่านจาก buffer M1 (forming bar) → บันทึก `tf='M1'`
> จึงใช้ primary 15 นาที; column `tf` และ config M5 พร้อมรองรับเหตุการณ์ M5 ในอนาคต

## ตารางใน `data/bot.db`
- `tick_touch_log` (เดิม) + คอลัมน์ใหม่ `tf TEXT DEFAULT 'M1'`, `params_version TEXT`
  - `horizon_min`, `result`, `exit_price`, `exit_time` = **ผลที่ primary horizon** (mirror ให้ API/UI เดิมใช้ต่อ)
- `tick_touch_outcomes` (ใหม่): `log_id, horizon_min, exit_price, result (WIN/LOSE/DRAW), exit_time, src (live/backfill)`
  - PRIMARY KEY `(log_id, horizon_min)` — upsert idempotent
- migration สร้าง/เพิ่มคอลัมน์ใน `backend/db/schema.py::init_db()` (รันตอน API start / `db.init_db()`)

## การประเมินผล
- **Live** (`setup_feed._resolve_pending_signals` → `backend.tick_touch_research.resolve_live`):
  ทุกแท่ง M1 ใหม่ ดูแถวล่าสุด/ยัง PENDING ในช่วง max horizon + 5 นาที แล้วบันทึกเฉพาะ horizon ที่ครบกำหนด
  ด้วย `last_price` จริง · พอถึง primary จะอัปเดต `tick_touch_log` (WIN/LOSE/DRAW)
- **Backfill/Recompute** (idempotent, causal — ใช้ close ของแท่ง M1 ที่ปิดแล้ว ณ/ก่อน target time):
  ```bash
  ./venv/Scripts/python.exe -m backend.tick_touch_research            # local
  docker exec xauusd-bot python -m backend.tick_touch_research       # VPS (หลัง deploy)
  ```

## API `/api/ticktouch/stats` (fields เดิมครบ + ต่อท้าย)
- เดิม: `total, pending, resolved, wins, wr, by_case, by_condition, recent`
- ต่อท้าย:
  - `by_horizon`: `[{tf, horizon_min, is_primary, n, wins, losses, draws, resolved, wr}]`
  - `rescue`: `[{tf, primary_horizon_min, n, wins, losses, draws, shorter:[{horizon_min, n, rescue_wins, rescue_pct}]}]`
    — `shorter` นับเฉพาะไม้ที่ **primary เป็น LOSE** แล้วที่ horizon สั้นกว่านั้นผลเป็น WIN
  - `horizon_config`: `{version, primary_horizon_min_by_tf, horizons_min_by_tf}`
  - `recent[]` เพิ่ม `tf`, `horizon_min` (field เดิมยังอยู่)
- UI: `frontend/src/features/setup-signals/tick-touch.html` + `tickTouchResearch.js`
  (ตาราง "ผลตามเวลาถือ" + กล่อง rescue "ถ้าหลักแพ้ → ถือสั้นกว่าชนะกี่ไม้")

## เทสต์
- `tests/test_time_horizons.py`: config TF, recompute จาก prices, by_horizon/rescue, live resolver, API
