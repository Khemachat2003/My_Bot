# Audit: Rule-Based signals vs owner's EMA200 rejection setup (2026-12-16)

> **สถานะ:** พบข้อต่างจริง — **ยังไม่แก้ logic การเทรด** (กฎ AGENTS ข้อ 1 ต้องรอเจ้าของอนุมัติ)
> **ขอบเขต:** `backend/setup_scorer.py`, `backend/setup_feed.py`, `backend/api/routes/signals_setup.py`,
> `frontend/src/features/chart/*`
> **ตรวจจาก:** VPS `data/bot.db` (read-only) + `prices` M1 ย้อนหลัง ~50k แถว/คู่ (2026-10-19 → 2026-12-16)
> นำมา resample M5 แล้วคำนวณ EMA200 (`ewm(span=200, adjust=False)`) เทียบกับค่าที่ engine บันทึกจริง

## 1. Setup ของเจ้าของ (นิยามอ้างอิง)

- แท่ง M5 ต้อง **แตะเส้น EMA200** ด้วยไส้ (wick) — `low ≤ EMA200 ≤ high`
- แล้ว **ปิดกลับฝั่งเดิม**:
  - ปิดเหนือ EMA200 → สัญญาณ **CALL** (rejection ขึ้น)
  - ปิดใต้ EMA200 → สัญญาณ **PUT** (rejection ลง)
- ต้องเป็นจังหวะ **rejection/ทิ้งไส้** ไม่ใช่ทะลุ (`BREAKOUT`) หรือแค่แตะแล้วส่งทันที (`TICK_TOUCH`)
- องค์ประกอบเช็กลิสต์อื่น (RSI/BB/ADX/EMA50-100-200/Fractal S-R/Grip/MTF/EMA slope)
  ใช้ยืนยันความสมบูรณ์ของ setup — สัญญาณควรแจ้งเมื่อ setup ครบ ไม่ใช่ยิงทันทีโดยไม่สนคะแนน

## 2. สรุปผลตรวจ (2026-12-10 → 2026-12-16)

- `setup_signals` ทั้งหมด **133 ไม้**; เป็น `importance = 1` (EMA200 touch auto-FIRE) **131 ไม้**
- เทียบค่า EMA200 ที่ engine ใช้ กับ EMA200 ที่คำนวณจากประวัติราคาเต็ม (stable):
  - **61 / 131 ไม้ (46.6%)** — แท่งที่ engine ประเมิน **ไม่ได้แตะ EMA200 จริง** (false touch)
  - **52 / 131 ไม้ (39.7%)** — ทิศทางสัญญาณ **สวนกับฝั่งที่แท่งปิดเทียบ EMA200** (เช่น ปิดเหนือเส้นแต่ส่ง PUT)
- V2 gates (`h1_trend`, `adx≥20`, `touch_case=WICK_BOUNCE`, `c3`) ยังเป็น **shadow=true**
  → แค่บันทึก FAIL ไม่บล็อกสัญญาณ (และ `live_symbols` มีแค่ `frxXAUUSD`)

## 3. ตัวอย่างที่ตรวจละเอียด (เวลาที่แสดง = ICT = UTC+7)

> `signal_time` คือเวลาที่ poll หลังแท่งปิด ไม่ใช่เวลาเปิดแท่งที่ประเมิน
> แท่งที่ engine ประเมินจริง = `floor_5m(signal_time) - 5m`

### 3.1 NZDUSD 2026-12-16 07:05:08 ICT — `setup_signals #3347` CALL (ถูกต้องตาม setup)

- แท่งที่ประเมิน: `2026-12-16 00:00–00:04 UTC` (07:00–07:04 ICT)
- OHLC จาก `prices`: O 0.53600 · H 0.53607 · L 0.53584 · C 0.53605
- EMA200 จากประวัติเต็ม: **0.5359164** → อยู่ในช่วง low–high จริง (แตะด้วยไส้)
- ปิด 0.53605 > EMA200 → **CALL WICK_BOUNCE** ถูกต้อง
- engine บันทึก EMA200 = 0.5358466 (??? ต่ำกว่าค่าจริงเล็กน้อย แต่ผล touch/direction ตรงกัน)
- score 2/11 · importance 1 · tier FIRE · V2 shadow FAIL (`h1_trend=DOWN`, `adx=15.6<20`) · ผล LOSE

### 3.2 NZDUSD 2026-12-16 09:00:13 ICT — `setup_signals #3354` PUT (ถูกต้องตาม setup)

- แท่งที่ประเมิน: `2026-12-16 01:55–01:59 UTC` (08:55–08:59 ICT)
- OHLC: O 0.53594 · H 0.53594 · L 0.53564 · C 0.53581
- EMA200 จากประวัติเต็ม: **0.5358956** → high 0.53594 แตะเส้นแล้วปิด 0.53581 ใต้เส้น → **PUT WICK_BOUNCE** ถูกต้อง
- engine บันทึก EMA200 = 0.5358407 (??? ต่ำกว่าค่าจริง ~0.55 pip แต่ผล touch/direction ตรงกัน)
- score 0/11 · importance 1 · V2 shadow FAIL (`adx=19.1<20`) · ผล WIN

### 3.3 NZDUSD 2026-12-16 08:10:10 ICT — `setup_signals #3352` CALL (**ผิด/ไม่ได้แตะ EMA200 จริง**)

- แท่งที่ประเมิน: `2026-12-16 01:05–01:09 UTC` (08:05–08:09 ICT)
- OHLC: O 0.53584 · H 0.53588 · L 0.53566 · C 0.53584
- EMA200 จากประวัติเต็ม: **0.5359029** → สูงกว่า high ของแท่ง (0.53588) → **ไม่ได้แตะ**
- engine ใช้ EMA200 = **0.5358422** (??? ต่ำกว่าค่าจริง ~0.61 pip) → คิดว่าแตะทั้งที่ไม่ได้แตะ
- ซ้ำร้าย: `_touch_case = TICK_TOUCH` (ไม่ใช่วิธีทิ้งไส้) และ signal เป็น CALL
  ขณะที่แท่งปิด 0.53584 ต่ำกว่า EMA200 จริง (ฝั่ง PUT)
- score 2/11 · V2 shadow FAIL (`h1_trend=DOWN`, `touch_case=TICK_TOUCH`) · ผล LOSE

### 3.4 EURUSD 2026-12-11 14:15:00 ICT — `setup_signals #3273` PUT (**ผิด/ไม่ได้แตะ EMA200 จริง**)

- แท่งที่ประเมิน: `2026-12-11 07:10–07:14 UTC` (14:10–14:14 ICT)
- OHLC: O 1.07850 · H 1.07898 · L 1.07847 · C 1.07887
- EMA200 จากประวัติเต็ม: **1.0790843** → สูงกว่า high (1.07898) ~1.04 pip → **ไม่ได้แตะ**
- engine ใช้ EMA200 = **1.0787981** (??? ต่ำกว่าค่าจริง ~2.86 pip) → false touch
- และแท่งปิด 1.07887 **เหนือ** engine EMA200 1.078798 (should be CALL/bullish rejection)
  แต่ signal ออกเป็น **PUT** (ทิศมาจาก EMA alignment ไม่ได้มาจากแท่ง rejection)
- score 6/11 · V2 shadow FAIL (`c3_rsi_ob_os pass` — เกตกัน RSI overbought) · ผล LOSE

## 4. รากของปัญหา (logic ที่ผิด)

### 4.1 EMA200 ของ engine ไม่นิ่ง/ไม่ตรงจริง — `backend/setup_feed.py`
- `_seed_buffer()` ดึง M1 แค่ `FETCH_HISTORY_COUNT=1000` แท่ง (~16.7 ชม.)
  → resample M5 ได้เพียง ~200 แท่ง ซึ่งน้อยมากสำหรับ EMA200 (ต้องมี warm-up หลายเท่า
  ของ period; ควร ≥ 1,000 แท่ง M5 ≈ 5,000 แท่ง M1 ขึ้นไป)
- `SETUP_MIN_BARS=215` ยอมให้เริ่มคิดคะแนน/ยิงสัญญาณตั้งแต่ EMA200 ยังไม่ converge
- EMA200 (`ewm(span=200, adjust=False)`) เริ่มต้นจาก close แรกของ window
  → ค่าที่ได้เบ้ตามจุดเริ่ม buffer (พบเบ้ 0.5–3 pips ขึ้นกับคู่/ช่วงเวลา)
  ทำให้ `low ≤ EMA200 ≤ high` กลาดเคลื่อนเป็น false touch / missed touch
- buffer หลัง restart เริ่ม 1,000 แท่งแล้วโตช้า (~1 แท่ง/นาที) → หลัง deploy/restart ทุกครั้ง
  EMA200 จะเพี้ยนช่วงยาว ( problème เดียวกับ `SETUP_MIN_BARS` warm-up)

### 4.2 Importance-1 auto-FIRE ไม่ดูเช็กลิสต์/V2 — `backend/setup_scorer.py`
- `score_setup()` ตั้ง `importance1 = touched` แล้ว `tier = "FIRE"`, `entry_trigger = True`
  ทันที (ไม่ตรวจ `passed_count` / `score` เลย) → ไม้ 0/11, 2/11 ยังถูกส่ง
- V2 gates (`_eval_v2_gates`) ทำงานแบบ `shadow=true` → แค่เขียน `_v2_gate` FAIL
  ไม่เปลี่ยน `tier`/`entry_trigger`; `live_symbols` ยังมีแค่ `frxXAUUSD`
- `classify_ema200_touch()` นับ `BREAKOUT` และ `TICK_TOUCH` เป็น touched/FIRE ด้วย
  ไม่ใช่เฉพาะ `WICK_BOUNCE` (ทิ้งไส้แล้วปิดกลับฝั่งเดิม)
- `_ema200_touch检测()` **ทิ้งค่า direction ที่ classify คืนมา** (`_dir`) แล้วใช้ทิศจาก
  EMA alignment → เกิด signal สวนกับแท่ง rejection (เช่น #3273 PUT ทั้งที่ปิดเหนือ EMA200)
- `WICK_BOUNCE` ตรวจ `wick_to_close` ตามฝั่งของ close แต่ไม่ได้บังคับว่าทิศสัญญาณ
  ต้องตรงกับฝั่งที่ปิด (CALL ต้อง close ≥ EMA200 / PUT ต้อง close ≤ EMA200)

### 4.3 กราฟ/ลูกศรทำให้สับสน — `frontend/src/features/chart/*`, `/api/signals/markers`
- marker SETUP ถูกวางที่ `floor(signal_time)` = แท่ง **ถัดไป** หลังแท่งที่ประเมิน
  (เช่น #3354 signal_time 02:00:13 → ลูกศรอยู่แท่ง 09:00 แต่แท่งที่แตะจริงคือ 08:55)
  → ผู้ใช้ตรวจ "แท่งก่อนหน้า" แล้วเห็นตรงกันในบางไม้ แต่สับสนในไม้ที่EMA200ไม่ตรง
- ค่า EMA200 บนกราฟคำนวณจาก `/api/candles` count=300 แท่งที่โหลด (frontend `_emaArr`)
  คนละ window/วิธีกับ engine และไม่ใช่ EMA200 เต็มประวัติ → เส้นกราฟกับค่าที่ engine ใช้ไม่ตรงกัน
- แก้รอบล่าสุด (2026-12-16): marker SETUP ย้อนไปแท่งที่ประเมินจริงตาม `timeframe`
  ของสัญญาณ + tooltip แสดง `TF` / `touch_case` / `score` / ` símbol` (ดู `markerBarShiftSec`)

## 5. แนวทางแก้ที่เสนอ (ต้องได้รับอนุมัติก่อนแตะ logic เทรด)

1. **EMA200 ให้ตรงและนิ่ง**
   - seed M5 history ≥ 1,000–1,500 แท่ง (หรือ M1 ≥ 5,000–7,500 แท่ง) และ
     บังคับ warm-up ก่อนเริ่มยิง (เช่น ต้องมี M5 ≥ 1,000 แท่ง / `SETUP_MIN_BARS` สูงขึ้น)
   - ใช้ EMA200 ชุดเดียวกับกราฟ หรือให้กราฟดึง warm-up ยาวพอ (เช่น 1,000 แท่ง)
   - พิจารณา tolerance ขั้นต่ำ (pip/ATR) สำหรับ "แตะ" เพื่อกัน Borderline noise
2. **Importance-1 ต้องตรง Setup เจ้าของ**
   - FIRE เฉพาะ `WICK_BOUNCE` ที่ **close อยู่ฝั่งเดียวกับทิศทาง** (CALL close ≥ EMA200,
     PUT close ≤ EMA200) และมี wick จริงตามนิยาม (ไม่นับ BREAKOUT/TICK_TOUCH)
   - ใช้ `direction` จากแท่ง rejection (หรือ fail ถ้าขัดกับ EMA alignment)
   - พิจารณาเปิด enforce V2 gate (`shadow=false` / เพิ่ม `live_symbols`) และ/หรือ
     กำหนดคะแนนเช็กลิสต์ขั้นต่ำก่อน FIRE (เช่น ≥5/11 ตามที่เจ้าของระบุ 5/7, 8/9)
3. **กราฟ/สื่อสาร**
   - ลูกศรอยู่แท่งที่ประเมินจริง (แก้แล้วในรอบนี้) + แสดง `touch_case`,`score`,`EMA200 ที่ใช้`
   - แสดง EMA200 จากแหล่งเดียวกับ engine/ค่าที่นิ่งแล้ว

## 6. หลักฐาน/วิธีตรวจซ้ำ (read-only)

```python
# บน VPS: docker exec -i xauusd-bot python -
# 1) อ่าน setup_signals (id, signal_time, symbol, direction, score, ema200_price, conditions_log_json)
# 2) โหลด prices M1 ของ symbol → resample M5 (closed=left,label=left,origin=epoch)
# 3) EMA200 = close.ewm(span=200, adjust=False).mean() จากประวัติเต็ม (~9,900 แท่ง M5)
# 4) แท่งที่ประเมิน = floor_5m(signal_time) - 5m; เช็ค low <= EMA200 <= high และ close ฝั่งไหน
```

- `prices` บน VPS: ~49,980 แท่ง M1/คู่ ตั้งแต่ 2026-10-19 15:15 UTC → 2026-12-16
- ตัวอย่าง query ที่ใช้ตรวจ:#3347, #3352, #3354 (NZDUSD) และ #3273 (EURUSD)
