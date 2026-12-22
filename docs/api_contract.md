# api_contract.md — สัญญา API ของ dashboard (backend/api.py ⇄ frontend ⇄ executor)

> กฎ: response ของ endpoint เดิม **ห้ามเปลี่ยน shape** — เพิ่ม field ได้ "ต่อท้าย" เท่านั้น
> Auth: ทุก endpoint ยกเว้นที่ระบุ — ใช้ HTTP Basic (API/curl) หรือ session cookie จาก `/login`
> ตัวเรียก: `frontend/src/shared/api/client.js` (จุดเดียว) · `executor/mt5_executor.py` (หากมี) · docker healthcheck
>
> **/docs + /openapi.json ปิดเป็นค่า default** (กันเปิดเผยโครงสร้าง API บน VPS) —
> เปิดเฉพาะ dev ด้วย `DOCS_ENABLED=1` · TS types ของ frontend gen จาก OpenAPI:
> `DOCS_ENABLED=1 python -c "import json;import backend.api as a;open('frontend/openapi.json','w',encoding='utf-8').write(json.dumps(a.app.openapi(),ensure_ascii=False))"`
> แล้ว `cd frontend && npm run gen:types` → `src/types/api.d.ts` (commit ไฟล์ types เท่านั้น — openapi.json เป็น intermediate)

## สาธารณะ (ไม่ต้อง auth)

| Method | Path | ข้อมูลเข้า | คืน | ใครใช้ |
|---|---|---|---|---|
| GET | `/api/health` | - | `{status, service}` | docker healthcheck / deploy script |
| GET | `/login` | - | HTML หน้า login | เบราว์เซอร์ |
| POST | `/login` | JSON `{username, password}` | 303 → `/` + cookie | ฟอร์ม login |
| POST | `/login` (ผิด) | - | 401 `{detail}` ข้อความกลาง | ฟอร์ม login |
| POST | `/login` (ผิดติดกันเกิน `LOGIN_MAX_ATTEMPTS` จาก IP เดียวกัน) | - | **429** `{detail}` + `Retry-After` (ล็อก `LOGIN_LOCKOUT_MINUTES` นาที) | กัน brute-force หน้า login (เพิ่ม 2026-12-15) |
| GET | `/logout` | - | 303 → `/login` | ปุ่ม "ออกจากระบบ" |

## ข้อมูลราคา/ตลาด

| Method | Path | ข้อมูลเข้า | คืน | ใครใช้ |
|---|---|---|---|---|
| GET | `/api/symbol` | - | สัญลักษณ์ที่ระบบใช้จริง (มี fallback ตลาดปิด) | refreshPrice, symbols |
| GET | `/api/symbols` | - | `[{symbol, label}]` รายการที่รองรับ | dropdown กราฟ |
| GET | `/api/candles` | `tf`(1m/5m/15m/30m/1h/4h), `count`(≤1000), `symbol` | `[{t,o,h,l,c,v}]` (cache 30 วิ + fallback resample จาก DB) | กราฟหลัก |
| GET | `/api/watchlist` | `symbols` (คั่น comma, ว่าง = 8 มาตรฐาน) | `[{symbol, price, chgPct}]` (cache 10 วิ + staleness guard) | Watchlist |
| GET | `/api/prices` | `limit`(≤5000), `symbol` | ราคา 1m ย้อนหลังจาก DB | (สำรอง) |

## สัญญาณ Rule-Based (🔵 System 1)

| Method | Path | ข้อมูลเข้า | คืน |
|---|---|---|---|
| GET | `/api/signals` | `limit`(≤1000), `symbol?` | รายการสัญญาณ (ล่าสุดก่อน) — schema ตาม `db.fetch_recent_setup_signals` |
| GET | `/api/signals/markers` | `symbol`, `limit`(≤200) | markers สำหรับกราฟ (entry/SL/TP/ผล) — กรองตาม `symbol` (SETUP ตามคอลัมน์ symbol · ML เฉพาะ `DERIV_SYMBOL`) + field ต่อท้าย: `symbol` (ทุก marker) และ `timeframe`/`score`/`total` (SETUP) |
| GET | `/api/ticktouch/stats` | - | สถิติ research แตะ EMA200 3 เคส + น้ำหนัก checklist |
| GET | `/api/stats` | `payout`(0.82) | winrate รวม + Wilson CI + margin |
| GET | `/api/stats/by_timeframe` | `payout` | `{M1: {...}, M5: {...}}` |
| GET | `/api/setup/latest` | `symbol` | คะแนน 11-Checklist ล่าสุดของสัญลักษณ์ |
| GET | `/api/setup/latest-all` | - | ล่าสุดทุกสัญลักษณ์ × M1/M5 |
| GET | `/api/setup/history` | `timeframe`(M1/M5), ... | ประวัติ checklist |

## สัญญาณ ML (🟢 System 2)

| Method | Path | ข้อมูลเข้า | คืน |
|---|---|---|---|
| GET | `/api/ml/signals` | `limit` | รายการสัญญาณ ML (schema ตาม `db.fetch_recent_ml_signals`) |
| GET | `/api/ml/stats` | `payout` | winrate + CI + margin |
| GET | `/api/ml/stats/by_timeframe` | `payout` | `{M1, M5}` |
| GET | `/api/ml/latest` | - | `{M1: {prob_up, prob_down, signal, confidence, ...}, M5: ...}` → gauge/topbar |

## Journal / P&L / CFD

| Method | Path | ข้อมูลเข้า | คืน |
|---|---|---|---|
| GET | `/api/journal` | `limit` | รายการเทรดทั้งหมด |
| GET | `/api/journal/stats` | `payout` | KPI + equity curve + daily breakdown |
| GET | `/api/journal/settings` | - | `{capital, stake, currency, ...}` |
| POST | `/api/journal/settings` | JSON `{capital, stake, currency, ...}` | บันทึกตั้งค่า (validate > 0) |
| GET | `/api/journal/report` | - | P&L เป็นเงินจริง แยก ALL/ML/SETUP รายวัน/สัปดาห์/เดือน/ปี |
| GET | `/api/journal/export` | `start?`, `end?` (YYYY-MM-DD) | ไฟล์ .xlsx |
| GET | `/api/models` | - | model registry (version โมเดลที่เคยเทรน) |
| GET | `/api/cfd/backtest` | `signal_type`(ALL/ML/SETUP), ... | ผลจำลอง CFD + เทียบ TP1/TP2 + trades |
| GET | `/api/cfd/paper` | - | สถิติ paper real-time + open/resolved trades |

## หน้าเว็บ

| Method | Path | คืน |
|---|---|---|
| GET | `/` | `frontend/dist/index.html` (auth) — fallback `_archive/index.legacy.html` ถ้ายังไม่ได้ build |
| GET | `/static/*` | ไฟล์ใน `frontend/` (vendor + dist/assets) |

## สิ่งที่ระบบ *ยังไม่มี* (ต้องขออนุญาตก่อนเพิ่ม)

- endpoint สั่งงานเทรด (kill switch, ปิดออเดอร์, แก้ SL/TP) — ปุ่มใน UI ต้องรอ backend ทำก่อน
- สถานะการส่ง Telegram ต่อสัญญาณ (มีตาราง `telegram_log` แต่ยังไม่มี endpoint สรุปให้ UI)


## EMA200 Lab ? Research Observer (Phase 2/3, ????????? ? ???????? endpoint ????)

| Method | Path | ?????????? | ??? |
|---|---|---|---|
| GET | `/api/ema200-lab/status` | `symbol`(default frxXAUUSD), `tf`(M5) | ??????????/??? EMA200, distance ATR, pending events/remaining bars |
| GET | `/api/ema200-lab/summary` | `tf`, `session`, `symbol`, `start`, `end`, `include_duplicates` | ??????? event_type?tf?session?period(all/train/test) + Wilson CI + baseline + little_data |
| GET | `/api/ema200-lab/profiles` | `tf`, `event_type`, `session`, `symbol`, `start`, `end`, `period`, `include_duplicates` | ??????? min/p10/p25/median/mean/p75/p90/pass_rate ??? success vs non_success + deltas |
| GET | `/api/ema200-lab/events` | `limit`(?200), `offset`, `tf`, `event_type`, `session`, `symbol`, `start`, `end`, `status`, `include_duplicates` | ????????????????????? + `profile_fit` (X/Y ???????????????????????????????????) |
| GET | `/api/ema200-lab/events/{event_id}` | - | event + features (indicators/11-checklist) + outcomes + profile_fit |
| GET | `/api/ema200-lab/export.csv` | filters ???????? events | ???? CSV (event fields + features + outcomes ??? horizon) |


## อัปเดต 2026-12-16 (Phase 5 — time horizons / option & forex)
| Method | Path | ข้อมูลเข้า | คืน (เพิ่มต่อท้าย) |
|---|---|---|---|
| GET | `/api/ema200-lab/horizons` | `tf?`, `event_type?`, `session?`, `symbol?`, `start?`, `end?`, `period=all`, `include_duplicates=false` | `rows` (tf×event_type×period×horizon: forex/option rate+CI+baseline+edge, MFE/MAE), `rescue` (primary แพ้→ถือสั้นกว่าชนะ), `horizons_by_tf`, `primary_horizon_by_tf` |
| GET | `/api/ema200-lab/summary` | เดิม | rows เพิ่ม `horizon_min, option_win_rate, option_n, option_baseline_rate, option_baseline_n, option_edge_vs_baseline`; top-level เพิ่ม `horizons_by_tf, primary_horizon_by_tf` (field เดิมครบ) |
| GET | `/api/ema200-lab/status` | เดิม | เพิ่ม `primary_horizon, primary_horizon_min` |
| GET | `/api/ema200-lab/export.csv` | เดิม | ต่อคอลัมน์ต่อ horizon `h{h}_horizon_min, h{h}_close_price, h{h}_direction_win` |
| GET | `/api/ticktouch/stats` | - | เพิ่ม `by_horizon`, `rescue`, `horizon_config`; `recent[]` เพิ่ม `tf, horizon_min` (field เดิมครบ) |


## อัปเดต 2026-12-17 (ML model persistence/v2)
| Method | Path | ข้อมูลเข้า | คืน (เพิ่มต่อท้าย) |
|---|---|---|---|
| GET | `/api/models` | - | registry rows เพิ่ม `is_active` (1 = production จริง), `model_hash` (sha256 ไฟล์), `artifact` (path persisted); field เดิมครบ |


## อัปเดต 2026-12-18 (PA zone / S-R zone log / markers fields)
| Method | Path | ข้อมูลเข้า | คืน (เพิ่มต่อท้าย) |
|---|---|---|---|
| GET | `/api/sr-zones` | `symbol?`, `timeframe?`, `limit`(≤500) | list S/R zones ที่ log จาก signal ที่ PA ผ่าน (`zone_low/high`, `pa_type`, `pa_bar_time`, `pa_zone_low/high`, `pa_bars_back`) |
| GET | `/api/signals/markers` | เดิม | SETUP markers เพิ่ม `pa_passed, pa_type, pa_bar, sr_zone_low, sr_zone_high, pa_zone_low, pa_zone_high, pa_bars_back, sr_zone_logged` (field เดิมครบ) |

## อัปเดต 2026-12-21 (PA A/B แยกประเภท · ประเภทละ 1 ตัว)
| Method | Path | ข้อมูลเข้า | คืน (เพิ่มต่อท้าย) |
|---|---|---|---|
| GET | `/api/sr-zones` | เดิม | แต่ละแถวเพิ่ม `pa_kind` (`A`/`B`), `pa_proof_bar_time`, `pa_proof_close`, `pa_proof_ref_open`, `pa_relation` (`first_touch`/`older_1..3`) — 1 signal อาจมี 2 แถว (A+B) |
| GET | `/api/signals/markers` | เดิม | เพิ่ม `entry_pattern` (ชื่อรูปแบบการเข้า เช่น `FAST_CALL_2A_OPEN_GT_2X_CLOSE`, `FAST_CALL_2B_LOWER_WICK_GT_BODY`, `BREAKOUT_TRUE_RETEST`, `BREAKOUT_FAKE_RECLAIM`, `WICK_BOUNCE`), `pa_items` (array ของ PA ที่ผ่าน แยก A/B แต่ละตัวมี `pa_kind`, `pa_type`, `pa_bar`, `pa_bars_back`, `pa_zone_low/high`, `sr_zone_low/high`, `pa_proof_bar`, `pa_proof_close`, `pa_proof_ref_open`, `pa_proof_pass`, `pa_relation`), `pa_kind`, `pa_has_a`, `pa_has_b` — field เดิมชี้ตัวแรกสุดเพื่อ backward compat |
| GET | `/api/signals` | เดิม | แต่ละแถวมีคอลัมน์ `entry_pattern` (สำหรับจัดกลุ่มวิเคราะห์น้ำหนักเช็คลิสต์แยกตามรูปแบบการเข้า; แถวเก่าอาจเป็นค่าว่าง แล้ว fallback derive จาก `conditions_log_json`) |
| log c6_pa | `conditions_log_json.c6_pa` | - | โครงใหม่มี `pass/has_a/has_b/pa_a/pa_b/note`; `pa_a` และ `pa_b` แยก object ชัดเจน (รองรับ flat เดิมในข้อมูลเก่า) |
