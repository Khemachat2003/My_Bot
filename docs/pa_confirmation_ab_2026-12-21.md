# PA Confirmation A/B (2026-12-21 ตามเจ้าของ)

> ใช้กับ `c6_pa` ใน `backend/setup_scorer.py` (`_check_pa_confirmation_history`)
> หลักการ: ต่อ 1 สัญญาณ หา PA ได้ **ประเภท A และ B แยกกัน** และ **ประเภทละ 1 ตัวเท่านั้น**
> — เจอตัวแรกที่เข้าเงื่อนไขแล้วหยุดทันที ไม่ค้นหาตัวถัดไป

## นิยามโซนราคาของแท่งสัญญาณ (`_sr_zone_for_bar`)
- **BUY (CALL)** = ช่วงไส้ล่าง:
  - แท่งเขียว (close > open): `low .. open`
  - แท่งแดง (close < open): `low .. close`
- **SELL (PUT)** = ช่วงไส้บน:
  - แท่งแดง: `open .. high`
  - แท่งเขียว: `close .. high`

"แท่งนั้นอยู่ในโซนเดียวกับแท่งสัญญาณ" = ช่วง `high–low` ของแท่งนั้นทับซ้อนกับโซนของแท่งสัญญาณ (ไม่ใช้ tolerance ATR)

## ลักษณะ PA (`_pa_wick_ok`)
- CALL/BUY: `ไส้ล่าง = min(open, close) - low > body`
- PUT/SELL: `ไส้บน = high - max(open, close) > body`
- `pa_type` ยังใช้ classifier เดิม (`Hammer`, `LowerWick_Rejection`, `Inverted_Hammer`, `UpperWick_Rejection`) เพื่อแสดงผล

## ประเภท A — Near PA
1. สแกนจากแท่งติดกับแท่งสัญญาณย้อนไปถึงแท่งที่ 15 ก่อนแท่งสัญญาณ (รวม 15 แท่ง)
2. เงื่อนไข: ช่วง `high–low` ของแท่งทับซ้อนโซนของแท่งสัญญาณ + เป็น PA ตาม `_pa_wick_ok`
3. **เจอตัวแรกที่สุด (ใกล้สุด) → เก็บเป็น `pa_a` แล้วหยุดทันที** (1 ตัว)
4. ไม่เจอใน 15 แท่ง → `pa_a.pass = false` (ไม่ต้องพิสูจน์ 30 นาที)

## ประเภท B — Historical PA
1. เริ่มย้อนที่ **แท่งที่ 16 ก่อนแท่งสัญญาณ** (ไกลกว่า 15 แท่ง) ย้อนไปเรื่อยๆ จนหมดข้อมูล (`lookback=None` = ไม่จำกัด)
2. หา **แท่งแรกที่ช่วง high–low ทับซ้อนโซนของแท่งสัญญาณ** (`pa_touch_bar`)
3. ตรวจเฉพาะแท่งนั้นก่อน ต้องเป็น PA (`_pa_wick_ok`) + ผ่านการพิสูจน์ 30 นาที
4. ถ้าไม่ผ่าน → ตรวจย้อนจากแท่งนั้นได้อีก **สูงสุด 3 แท่ง** และแท่งที่ตรวจต้องอยู่ในโซนด้วย
5. **เจอตัวแรกที่ผ่านครบ → เก็บเป็น `pa_b` แล้วหยุดทันที** (1 ตัว) — ระบุ `pa_relation` = `first_touch` หรือ `older_1..older_3`
6. ถ้าครบ 3 แท่งแล้วยังไม่พบ → `pa_b.pass = false` ห้ามค้นต่อ
7. ถ้าข้อมูลหมดก่อนเจอแท่งที่แตะโซน → note ระบุ "ข้อมูลหมด"

### การพิสูจน์ 30 นาที (6 แท่ง M5 หลังแท่ง PA)
- ใช้ราคาปิดของแท่งที่ `PA_index + 6` (แท่งสุดท้ายหลังนับ 6 แท่งถัดจากแท่ง PA)
- CALL: `close ต้อง > open ของแท่ง PA`
- PUT: `close ต้อง < open ของแท่ง PA`
- เก็บหลักฐานใน `pa_b`: `pa_proof_bar`, `pa_proof_close`, `pa_proof_ref_open`, `pa_proof_pass`, `pa_proof_rule`

## ผลลัพธ์ c6_pa
```json
{
  "pass": true,
  "has_a": true,
  "has_b": false,
  "sr_zone_low": 1.27861,
  "sr_zone_high": 1.27875,
  "pa_a": { "pass": true, "pa_kind": "A", "pa_type": "...", "pa_bar": "...", "pa_bars_back": 1, "...": "..." },
  "pa_b": { "pass": false, "pa_kind": "B", "attempts": [...], "note": "..." },
  "note": "PA A ... · PA B ..."
}
```
- `c6_pa.pass` = `has_a or has_b` (ใช้คิดคะแนน checklist ข้อ 6 ตามเดิม)
- ยังมี helper `pa_passed_items(c6)` คืนรายการ PA ที่ผ่าน (A/B แยกกัน)

## การบันทึกและแสดงผล
- `sr_zones`: 1 แถวต่อ PA ที่ผ่าน (ถ้ามีทั้ง A และ B = 2 แถวต่อ signal) เพิ่มคอลัมน์
  `pa_kind`, `pa_proof_bar_time`, `pa_proof_close`, `pa_proof_ref_open`, `pa_relation`
- `/api/signals/markers`: เพิ่ม `pa_items` (array แยก A/B) + `pa_kind`, `pa_has_a`, `pa_has_b`;
  field เดิม (`pa_passed/pa_type/pa_bar/...`) ยังอยู่ชี้ตัวแรกสุด
- กราฟ: marker สี่เหลี่ยมส้ม `PA A` / `PA B` แยกตำแหน่งตามแท่ง PA จริง
- `sr_zone_backfill`: คำนวณใหม่ด้วยกติกา A/B, ลบ `sr_zones` เดิมต่อ signal_id แล้ว insert ต่อ PA ที่ผ่าน; `pa_history_max_bars = 0` หมายถึงค้นจนหมดข้อมูล
- ข้อมูลเก่าที่เป็น flat c6_pa ยังแสดงผลผ่าน API/marker ได้ (fallback เป็น PA เดี่ยว)

## แนวโซน PA บนกราฟ (2026-12-21)
- ทุกแท่ง PA A/B สร้างโซนแนวนอน (2 เส้นขอบ + แถบสีจาง) เริ่มที่แท่ง PA **ไม่ตี้อนหลัง** และลากไปข้างหน้าจนถูก invalidate
- โซน = ไส้ปฏิเสธราคาของแท่ง PA: CALL `low..min(open,close)` (เขียว: `low..open`, แดง: `low..close`) · PUT `max(open,close)..high` (แดง: `open..high`, เขียว: `close..high`)
- สีโซน: CALL (buy) เขียวจาง `rgba(38,166,154,0.10)` · PUT (sell) แดงจาง `rgba(239,83,80,0.10)`
- Invalidation: นับแท่งที่ปิดนอกโซน (`close > high` หรือ `close < low`) สลับฝั่งกัน ≥3 ครั้งภายใน 30 นาที (1800 วินาที; ตัวอย่าง ขึ้น→ลง→ขึ้น) → หยุดเส้นที่แท่งที่ทำให้ครบเงื่อนไข (ไม่ลบส่วนที่ผ่านมา) และ **PA marker ยังคงแสดงอยู่**
- โค้ด: `frontend/src/features/chart/paZones.js` (`computePaZones`, `PaZonePrimitive`), unit test `frontend/tests/unit/pa-zones.test.js`
