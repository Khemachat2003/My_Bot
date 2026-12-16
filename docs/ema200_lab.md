# EMA200 Lab — Research Observer (Phase 1)

> **อ่านอย่างเดียวต่อระบบเทรด** — ไม่แก้ logic Rule-Based/ML, ไม่ส่งสัญญาณ/ออเดอร์
> โมดูล: `backend/ema200_lab/` · config เดียวมีเวอร์ชัน: `backend/ema200_lab/config.json`

## ภาพรวม
เก็บเหตุการณ์ EMA200 ของทุก symbol (8 คู่) ทั้ง M1 และ M5:
- `retest_hold_long` (state UP, แตะ EMA200 แล้วปิดเหนือเส้น → CALL)
- `retest_hold_short` (state DOWN, แตะแล้วปิดใต้เส้น → PUT)
- `break_down` (state UP → แท่งแรกปิดใต้ EMA200 → PUT)
- `break_up` (state DOWN → แท่งแรกปิดเหนือ EMA200 → CALL)

## Config (`params_version` = `ema200_lab_v1`)
| ค่า | ค่าเริ่มต้น | ความหมาย |
|---|---|---|
| `timeframes` | M1, M5 | TF ที่เก็บ |
| `ema_period` / `ema_fast_periods` | 200 / 50,100 | EMA บนราคาปิด |
| `atr_period` | 14 | ATR หน่วยความกว้าง |
| `trend_min_bars` | 20 | ต้องปิดฝั่งเดียวกันติดกัน ≥20 แท่งก่อนเข้า state |
| `touch_tol_atr` | 0.10 | low ≤ EMA200 + 0.10×ATR (long) / high ≥ EMA200 − 0.10×ATR (short) |
| `confirm_max_bars` | 3 | กรอบยืนยัน C (T..T+3; C=T ได้) |
| `horizons` / `r_atr` / `fake_window_bars` / `cont_atr` | 5,10,20,40 / 1.0 / 10 / 1.0 | เก็บไว้ให้ tracker Phase 2 ใช้นิยามผลลัพธ์ (ยังไม่คำนวณใน Phase 1) |
| `cooldown_bars` | 10 | ชนิด+ทิศเดียวกันภายใน 10 แท่ง → บันทึกพร้อม `duplicate_flag=1` |
| `decisive_atr` | 0.25 | break นับ decisive ถ้าเลยเส้น ≥0.25×ATR |
| `warmup_bars` | 600 | ต้องมีแท่งก่อนหน้าอย่างน้อย 600 แท่งก่อนบันทึก event |
| `feature_window_bars` | 1200 | หน้าต่างย้อนหลังที่ส่งเข้า `score_setup()` เพื่อ snapshot checklist (causal) |
| `live_history_bars` | 5000 | จำนวนแท่ง M1 ล่าสุดที่ live observer โหลดจาก `prices` |

## ตารางใน `data/bot.db` (สร้างด้วย `init_ema200_lab_db()`)
- `ema200_events`: `id, symbol, tf, event_type, direction, bar_time_utc, bar_open_utc, state_before, bars_in_state_before, reference_price, ema50, ema100, ema200, atr, touch_bar_open_utc, touch_depth_atr, decisive, duplicate_flag, status, params_version, created_at`
  - `bar_time_utc` = เวลาปิดแท่งเหตุการณ์ (UTC), `bar_open_utc` = เวลาเปิดแท่ง
  - `UNIQUE(symbol, tf, event_type, bar_time_utc)` → backfill/live ซ้ำไม่เกิดแถวซ้ำ
  - index: `idx_ema200_events_lookup`, `idx_ema200_events_status`
- `ema200_event_features`: `event_id, key, value, threshold, passed, kind, note`
  - `kind='indicator'`: open/high/low/close, atr, range_atr, body_ratio, upper/lower_wick_ratio, volume/volume_ratio_20, touch_depth_atr, ema50/100/200, dist_close_ema200_atr, ema200_slope_20_atr, adx, pdi, mdi, rsi, bb_mid/bb_up/bb_lo/bb_width, mtf_h1_trend, ml_prob_* (ถ้ามี)
  - `kind='checklist'`: `c1_fractal_sr` … `c11_ema_slope` (passed 0/1 + note จาก `setup_scorer.score_setup`)
- `ema200_event_outcomes`: `event_id, horizon, mfe_atr, mae_atr, close_ret_atr, reclaimed, bars_to_reclaim, first_touch` (Phase 2 จะเติม)

## วิธีรัน
```bash
# live hook เปิด/ปิดด้วย config live_enabled หรือ env EMA200_LAB_ENABLED=0/1
# backfill (idempotent) — ใช้ฟังก์ชัน detector ชุดเดียวกับ live
./venv/Scripts/python.exe -m backend.ema200_lab.backfill
./venv/Scripts/python.exe -m backend.ema200_lab.backfill --symbols frxXAUUSD --timeframes M5
```

## ข้อจำกัดที่รู้ (Phase 1)
- Deriv feed ตั้ง `volume=0.0` → `volume_ratio_20` เป็น NULL/note ไม่มีข้อมูล volume จริง
- `ml_latest` มีเฉพาะค่าล่าสุด → backfill ย้อนหลังไม่ได้แนบ `ml_prob_*`; live แนบ snapshot ปัจจุบัน
- ยังไม่คำนวณผลลัพธ์/ป้ายกำกับ (`ema200_event_outcomes` ว่าง) และยังไม่มี endpoint/UI — Phase 2/3
- `duplicate_flag=1` = เหตุการณ์ซ้ำชนิด+ทิศเดิมภายใน `cooldown_bars` (ยังบันทึกไว้เพื่อวิเคราะห์ แต่ควรกรองออกตอนสรุป)
- เทสต์: `tests/test_ema200_lab.py` (4 event types, warmup, no-lookahead, cooldown, idempotent, live)


## Phase 2 ? Tracker ??????? + Analytics + API
- ??? `python -m backend.ema200_lab.tracker` ????? resolve pending ??????? (idempotent, restart ???):
  ???? `ema200_event_outcomes` ??? event ? horizon (`mfe_atr, mae_atr, close_ret_atr, reclaimed, bars_to_reclaim, first_touch`) ????????? `ema200_events.status='resolved', label, label_params_version, resolved_at`
- ????? label (`label_horizon_bars=20`):
  - `retest_hold_long/short`: `success` = ??? +1R ???? -1R ????? 20 ????, `fail` = -1R ????, ????? `timeout` (?????????????? = -1R ???? ??? conservative)
  - `break_down/up`: `false_break` = ???????????????????? `fake_window_bars` (10), `true_break` = ?????????? + MFE ?????? ? `cont_atr` (1.0 ATR) ????? 20 ????, ????? `inconclusive`
- Live observer ????? tracker ????????? (`update_pending_live`) ???????????????
- Analytics: ??? success vs non-success ????, ??????? `little_data` ????? n < 30, ???????? Train 70% / Test 30% ???????, ?? baseline (random/general-bar entry +1R ???? -1R ??????????/???????????), Wilson CI ??? `backend.db.stats.wilson_ci`
- API ???? (auth ?????? endpoint ????): `/api/ema200-lab/status`, `/summary`, `/profiles`, `/events`, `/events/{id}`, `/export.csv` (???????????? `docs/api_contract.md`)

## Phase 3 ? UI "EMA200 Lab" (??????????????)
- ????: `frontend/src/features/ema200-lab/{view.html,lab.css,render.js,refreshLab.js,index.js}`
- ????: A) ?????????????/??? EMA200 + distance ATR + pending ??????????????? ? B) ????????????????????????? (n, rate, Wilson CI, train/test, baseline/?, ??????????????) ? C) ???????????????? p10?p90 success vs non-success + ? ? D) ????????????????????? 6 ??????? + ??????????????? outcomes/?????????/????????? + ??? `X/Y ???????????????????????????????????` ? E) ??????? TF/????/session/???????/??????????/period + ?????????? CSV
- ????????? Rule-Based 11-Checklist: ?????? `#labSetupGauge` ?????????????????? XAUUSD M5 ????????? resolved (???????????????????? setup)
- Refresh: `refreshEma200Lab` ?????? `SUBTAB_GROUPS.signals.lab` (???????????????????? ? ???????? network baseline)
- Mobile: ?????/???responsive ????? horizontal scroll; ?????????????????? 2 ??????


## Phase 4 ? ??? retest_hold ????????????????? (feature flag default OFF)
- ????: `backend/ema200_lab/signal_bridge.py` ? flag: `EMA200_LAB_SIGNAL_ENABLED=1` (env) ???? `retest_signal_enabled: true` ?? `config.json` ? **??????????????**
- ?????????? live observer ??????????? event ???? `retest_hold_long` / `retest_hold_short` (?????? `break_*`, ?????? `duplicate_flag=1`)
- ???????????????????????:
  - `setup_signals` 1 ??? (tier=`FIRE`, importance=1, `_source='ema200_lab'`, `_ema200_lab_event_id`, `_touch_case='RETEST_HOLD'`; ???????????? event_id)
  - `cfd_paper_trades` (signal_type=`SETUP`) ???????????? CFD ????
  - Telegram ????????? `?? [EMA200 LAB RETEST]` (??????? `backend.telegram.send_telegram`)
  - `setup_feed._resolve_pending_signals` ?? resolve ?? WIN/LOSE/DRAW ??? mirror ?? `trade_journal` ??????; executor (`/api/signals`) ????????????????? SETUP ????
- ???????: ???? `EMA200_LAB_SIGNAL_ENABLED=1` ?? `.env` (VPS) ???? restart container/supervisor ? ??????????? `0` ????????????
- ?????? flag: ???????????????????/Telegram/MT5 ??????? (test ??????)


## Phase 5 (2026-12-16) — config v2: horizons ราย TF + โหมด Option & Forex + rescue

config `backend/ema200_lab/config.json` version `ema200_lab_v2`:
- `horizons_by_tf`: M1 `[1,2,3,5,10,15,20,30,40]` แท่ง (=นาที) · M5 `[1,2,3,5,6,10,20,40]` แท่ง (=5,10,15,25,30,50,100,200 นาที)
- `primary_horizon_by_tf`: **M1=15 แท่ง (15 นาที)** · **M5=6 แท่ง (30 นาที)** — ใช้เป็น label success/fail/timeout และ true/false break
- legacy override: ถ้า config มี `horizons` + `label_horizon_bars` โดยตรง จะใช้ค่านั้น (เทสต์ Phase 2 เดิมยังผ่าน)
- break fake window ถูกจำกัดไม่ให้เกิน primary horizon ของ TF (`min(fake_window_bars, label_h)`)

`ema200_event_outcomes` เพิ่มคอลัมน์:
- `horizon_min` = horizon (แท่ง) × ความยาว TF (นาที)
- `close_price` = ราคาปิด ณ แท่ง horizon นั้น
- `direction_win` = 1/0/None: ราคาปิด h ถูกทิศ (CALL > entry, PUT < entry) = ผลโหมด **Option (fixed expiry)**
- `first_touch` (+1R_first/-1R_first/timeout) + MFE/MAE/close_ret_atr = ผลโหมด **Forex (TP/SL 1R)**

Tracker (`tracker.py`):
- `python -m backend.ema200_lab.tracker --all` → resolve/recompute ทุก event (ไม่เฉพาะ pending) เติมคอลัมน์ใหม่
- live observer เรียก `update_pending_live` ตามเดิม

Analytics/API:
- `get_summary` ใช้ primary horizon ต่อ TF + เพิ่มฟิลด์ต่อท้าย: `horizon_min, option_win_rate, option_n, option_baseline_rate, option_baseline_n, option_edge_vs_baseline` (baseline คำนวณทั้งโหมด forex/option ที่ horizon เดียวกัน)
- **ใหม่** `GET /api/ema200-lab/horizons` (`tf, event_type, session, symbol, start, end, period, include_duplicates`):
  - `rows`: ต่อ `tf × event_type × period × horizon` → `horizon_min, is_primary, n, forex_wins/rate/ci/baseline/edge, option_wins/losses/ties/rate/ci/baseline/edge, mean/median MFE/MAE/close_ret, little_data`
  - `rescue`: ต่อ `tf × event_type × period` → `primary_horizon(_min), primary_forex_wins/fail/timeout, primary_option_wins/losses, shorter:[{horizon, horizon_min, forex_rescued/forex_rescue_pct, option_rescued/option_rescue_pct}]`
    — ตอบคำถาม "ถ้าถือ 15/30 นาทีแล้วแพ้ แต่ถือ 1/2/3/5/10 นาทีแล้วชนะไหม"
  - baseline ใช้แท่งสุ่ม stride 30 คำนวณ causal, cache OHLC/ATR ต่อ (DB,TF) + cache ต่อ (horizon, session, period, mode) 300 วิ
- `get_status`: `needed_bars` ใช้ max horizon ของ TF นั้น + เพิ่ม `primary_horizon, primary_horizon_min`
- `get_event_detail`: outcomes มี `horizon_min, close_price, direction_win` + event มี `primary_horizon(_min)`
- CSV: ต่อคอลัมน์ต่อ horizon: `h{h}_horizon_min, h{h}_close_price, h{h}_direction_win` (คอลัมน์เดิมคงอยู่)
- Frontend: section "เวลาถือ — Option & Forex" (ตาราง horizon + rescue), event detail แสดงนาที/Option/Close, summary note ระบุ primary horizon ต่อ TF

การรันบน VPS หลัง deploy:
```bash
docker exec xauusd-bot python -m backend.ema200_lab.tracker --all
```
