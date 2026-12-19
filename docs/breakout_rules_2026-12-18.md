# กติกา BREAKOUT EMA200 + PA (2026-12-18 ตามเจ้าของ)

> แก้ `backend/setup_scorer.py` + `backend/setup_feed.py` + `backend/breakout_watch.py`
> เป้าหมาย: ลดสัญญาณสำคัญผิดจังหวะ (เช่น CALL 09:30 18/12 ที่ปิดใต้ EMA200 ไกลแล้วยัง auto-FIRE)

## 1) นิยามแท่ง BREAKOUT
แท่งปิดที่ **เปิดฝั่งหนึ่งของ EMA200 แล้วปิดอีกฝั่ง** (cross EMA200) = `BREAKOUT`
- ใช้ EMA200 ของ TF ที่ประเมิน (M5 เป็นหลัก); ถ้าเปิด/ปิดคนละฝั่งถือเป็น BREAKOUT เสมอ (ไม่ปล่อยให้ติด WICK_BOUNCE)
- แท่ง BREAKOUT **ไม่ FIRE ทันที** ยกเว้น fast-call 2A/2B ด้านล่าง

## 2) fast-call 2A / 2B (แท่งเปิดเหนือ EMA200 → ปิดต่ำกว่า EMA200 → ส่ง CALL ทันที)
ให้ `open_dist = open − EMA200`, `close_dist = EMA200 − close`, `body = open − close`, `lower_wick = close − low`
- **2A `CALL_OPEN_GT_2X_CLOSE`**: `open_dist > 2 × close_dist` → CALL ทันทีที่แท่งปิด
- **2B `CALL_LOWER_WICK_GT_BODY`**: `open_dist <= close_dist` และ `lower_wick > body` → CALL ทันทีที่แท่งปิด (ไม่รอ 15 แท่ง) — PA ปฏิเสธราคาจริง
- ถ้าไม่เข้า 2A/2B → เข้าโหมด watch

## 3) Breakout Watch — เฝ้า 15 แท่งของ TF นั้น (M5 = 75 นาที ไม่ใช่นาที)
- สร้าง state ในตาราง `breakout_watches` (persisted บน `/app/data` → รอด deploy/restart)
- นับเฉพาะ **แท่งปิด** หลังจากแท่งเบรก (`bars_seen` 1..15)
- side = DOWN (ปิดใต้ EMA200):
  - **TRUE_BREAK** (`TRUE_BREAKOUT_RETEST`) → **PUT**: `high >= EMA200` และ `close < EMA200` (ราคากลับไป reject ที่เส้น) → ยิงทันทีที่แท่งนั้นปิด
  - **FAKE_BREAK** (`FAKE_BREAKOUT_RECLAIM`) → **CALL**: `close > EMA200` (ปิดกลับเหนือ) → ยิงทันทีที่แท่งนั้นปิด
  - ครบ 15 แท่งไม่เกิด → `EXPIRED` ไม่ยิง
- side = UP (ปิดเหนือ EMA200) กระจก:
  - TRUE_BREAK → **CALL**: `low <= EMA200` และ `close > EMA200`
  - FAKE → **PUT**: `close < EMA200`
- ใช้ EMA200 ล่าสุดของแท่งที่ตรวจ; cooldown/Night/gate เดิมยังทำงานตอนยิง (watch ถูก mark resolved)
- 1 active watch ต่อ symbol+TF; แท่งเดิมซ้ำไม่สร้าง watch ซ้ำ (`UNIQUE(symbol, timeframe, breakout_bar_close_utc)`)

## 4) c6_pa (แก้ตามเจ้าของ)
- ตรวจ PA **ย้อนหลัง** `rejection_lookback` (default 10 แท่ง จาก `setup_config.json`) นับรวมแท่งล่าสุด
- ผ่านเมื่อพบ PA ที่มีไส้ปฏิเสธราคา **ไส้ > body** ตรงทิศ:
  - CALL: `Hammer`, `LowerWick_Rejection`
  - PUT: `Inverted_Hammer`, `UpperWick_Rejection`
- ไม่บังคับ zone (c1) / RSI divergence (c4) แล้ว (ตามคำสั่ง)
- `c6_pa` ที่ผ่านต้องระบุ `pa_type`, `pa_bar`, `body`, `wick` ใน note เพื่อตรวจสอบย้อนหลัง
- ฟังก์ชัน legacy เก็บไว้ `_cond6_pa_confirmation_legacy`

## 5) Metadata ใน conditions_log (คีย์ `_` ไม่เพิ่ม score)
- `_breakout_status`: `WAIT_WATCH` / `FAST_CALL` / `TRUE_BREAKOUT_RETEST` / `FAKE_BREAKOUT_RECLAIM`
- `_breakout_fast_call_rule`: `CALL_OPEN_GT_2X_CLOSE` / `CALL_LOWER_WICK_GT_BODY`
- `_breakout_side`: `DOWN` / `UP`
- `_breakout_confirmation`: rule ตอน watch ยืนยัน

## 6) VPS / ข้อควรระวัง
- Watch ต่อ symbol เก็บแค่ 1 แถวเล็ก ๆ; 8 symbols × 15 bars = เบามาก (<1MB, loop 8 แถว/แท่ง)
- state อยู่ SQLite volume `/app/data/bot.db` table `breakout_watches` → deploy/restart ไม่หาย
- ระหว่าง watch ยังมีกลไกเดิม: ถ้าแท่งยืนยันตรงกับ Night session / cooldown 45m / gate ระบบจะยังไม่ยิง (watch นั้น resolve แล้ว)
- ต้อง deploy code + `init_db` สร้างตารางอัตโนมัติ; ยังไม่ต้อง backfill watch เก่า
- tests: `tests/test_breakout_rules.py` (9 tests) + full pytest


## 7) PA v3 (ย้อนหลังตามโซนราคา) + S/R Zone Log + กราฟ (อัปเดต 2026-12-18 รอบ 2)
- `c6_pa` ไม่จำกัด 10/15 แท่งแล้ว: สแกนย้อนหลังได้ถึง `pa_history_max_bars` (default **1000 แท่ง M5** = สูงสุดเท่าที่ buffer มี / ตั้งใน `setup_config.json`)
- เงื่อนไขผ่าน: พบแท่ง PA ตรงทิศ (CALL: Hammer/LowerWick_Rejection; PUT: Inverted_Hammer/UpperWick_Rejection)
  ที่ **โซนราคา** ของแท่งนั้น (CALL: low..open / PUT: open..high) ทับหรือใกล้โซนของแท่งสัญญาณ
  (CALL: low..open / PUT: open..high) ภายใน `pa_zone_tol_atr × ATR` (default 0.5)
- ผลลัพธ์ c6_pa ระบุ `pa_type`, `pa_bar`, `pa_bars_back`, `pa_lookback_scanned`,
  `pa_zone_low/high`, `sr_zone_low/high`, note (ตรวจสอบย้อนหลังได้)
- **S/R Zone Log**: ตาราง `sr_zones` (signal_id, symbol, timeframe, direction, signal_time,
  zone_low/high, pa_type, pa_bar_time, pa_zone_low/high, pa_bars_back, created_at)
  - บันทึกทุกครั้งที่ยิง signal และ c6_pa ผ่าน
  - API ใหม่ `GET /api/sr-zones?symbol=&timeframe=&limit=` (auth)
- **c12_sr_zone** (research checklist ข้อ 12 — ยังไม่ถ่วงคะแนน): ผ่านเมื่อโซนสัญญาณทับโซน S/R
  ที่เคย log ไว้ (`sr_zone_history`) ภายใน tol เดียวกัน; log อยู่ใน `conditions_log["c12_sr_zone"]`
  + แสดงในหน้า Setup checklist (แถว 12) — วัดผลก่อนค่อยพิจารณาถ่วงคะแนน
- **กราฟ**:
  - markers `/api/signals/markers` เพิ่ม field ต่อท้าย: `pa_passed, pa_type, pa_bar, sr_zone_low/high, pa_zone_low/high, pa_bars_back, sr_zone_logged`
  - แท่ง PA ที่พบ: แสดง marker สี่เหลี่ยมสีส้ม + ข้อความ `PA` (ตำแหน่งตรงข้ามลูกศร signal) + tooltip บอกชนิด PA/โซน
  - เลือก signal ในรายการ → ลากเส้นแนวนอนโซน S/R 2 เส้น (CALL: LOW/OPEN; PUT: OPEN/HIGH) + pill
  - tooltip signal แสดง `PA <type>`
- **Backfill ตัวอย่างย้อนหลัง** (สำหรับ deploy ครั้งแรกที่ยังไม่มี signal ใหม่):
  `python -m backend.sr_zone_backfill --symbols frxXAUUSD --limit 30`
  → เพิ่ม `conditions_log_json["_pa_zone"]` (ไม่แก้ c6 เดิม/คะแนน) + insert `sr_zones` ถ้า pass
  markers endpoint จะ fallback ใช้ `_pa_zone` แสดงตัวอย่างบนกราฟได้


## 8) รอบ 2 (แก้ zone สีเขียว/แดง + ราคาปิดต้องอยู่ในโซน PA) — 2026-12-18
- `_sr_zone_for_bar`:
  - CALL: แท่งเขียว `[low, open]` · แท่งแดง `[low, close]` (= ไส้ล่าง/body bottom)
  - PUT : แท่งเขียว `[close, high]` · แท่งแดง `[open, high]` (= ไส้บน/body top)
- `c6_pa` v4: **ราคาปิดของแท่งสัญญาณต้องอยู่ในโซนไส้ของ PA เก่า ±tol (pa_zone_tol_atr×ATR)**
  - เดิมใช้ overlap โซนแท่งสัญญาณขนาดใหญ่ ทำให้ #3391 (09:30) ผ่าน PA 07:45 ทั้งที่ close 3681.74 อยู่นอกโซน 3686.97–3689.69 → แก้เป็น fail แล้ว
  - #3390 (07:25–07:30 CALL): PA = LowerWick_Rejection แท่งเดียวกัน, close 3687.34 อยู่ในโซน `[3685.43, 3687.34]` → pass
- `sr_zone_backfill`: ลบ `sr_zones` เดิมของ `signal_id` ก่อนคำนวณใหม่ทุกครั้ง → เคลียร์ผลเก่าที่ผิด; ต้องรัน `--limit 200` หลัง deploy รอบนี้
- tests: เพิ่ม `test_pa_zone_green_red_actual_cases_change02`


## 9) PA v5 — ค้นหา "แท่งราคาเก่า" ก่อน แล้วตรวจ PA แค่ 5 แท่งย้อนจากแท่งนั้น (2026-12-19)
กติกาใหม่ c6_pa (`_check_pa_confirmation_history`):
1. ช่วงราคาค้นหา: CALL = `close..low` · PUT = `close..high` ของแท่งสัญญาณ (±tol = `pa_zone_tol_atr×ATR`)
2. ย้อนจากแท่งก่อนหน้า (ไม่รวมแท่งสัญญาณ) หา **แท่งล่าสุดที่ High/Low แตะ/อยู่ในช่วงราคานี้** (ไม่จำกัด 15 แท่ง; สูงสุด `pa_history_max_bars`=1000)
3. ที่แท่งราคาเก่า (visit) นั้น + **ย้อนได้อีกไม่เกิน 5 แท่ง (6 แท่ง = 30 นาที M5)**:
   - CALL: Hammer / LowerWick_Rejection · PUT: Inverted_Hammer / UpperWick_Rejection
   - เจอ → pass; ระบุ `pa_type`, `pa_bar`, `pa_visit_bar`, `pa_bars_before_visit` (0..5), `pa_bars_back`, `pa_visit_bars_back`, `search_zone_low/high`
   - ไม่เจอ → **fail ทันที** ไม่ไปหาจุดเก่ากว่านั้น ("นอกกรณีนี้ไม่ถือเป็น PA")
4. `sr_zone_backfill` ลบ sr_zones เดิมต่อ signal_id แล้วคำนวณใหม่ทุกครั้ง
