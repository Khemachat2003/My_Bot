# code_map.md — อยากแก้อะไร → ไปที่ไฟล์ไหน (คน + AI agent ใช้เหมือนกัน)

> อ่าน AGENTS.md (root) ก่อน — ไฟล์นี้เป็นแผนที่จุดแก้ ไม่ต้องกวาดอ่านทั้งโปรเจกต์

## Frontend (`frontend/src/**` — แก้แล้วต้อง `npm run build` + commit `dist/`)

| อยากแก้ | ไปที่ไฟล์ | ข้อมูลจาก (API) |
|---|---|---|
| สี/ธีม/ฟอนต์ | `styles/tokens.css` + `styles/professional.css` | - |
| style guide ภายใน (design system) | `frontend/styleguide.html` → build เป็น `dist/styleguide.html` | - |
| ลำดับ CSS (cascade) | `styles/index.css` | - (ห้ามสลับลำดับเดิม) |
| เลย์เอาต์ responsive | `styles/responsive.css` | - |
| แถบบน (brand/symbol/status) | `features/status-bar/topbar.html` + `headerStatus.js` | `/api/ml/latest` |
| จุดสถานะ + popover แทน statusbar | `features/status-bar/statusPopover.js` | - |
| สลับแท็บ sidebar/bottom nav | `app/tabs.js` + `app/sidebar.html`, `app/bottomnav.html` | - |
| รอบ refresh ตามแท็บที่เปิด | `app/refreshLoop.js` | - |

| กราฟหลัก (สร้าง/pane) | `features/chart/lwChartInit.js` | - |
| วาดแท่งเทียน/indicator | `features/chart/drawLwChart.js` + `seriesTransforms.js` | `/api/candles` |
| legend เหนือกราฟ | `features/chart/chartLegend.js` | - |
| toolbar/เส้น S/R/เต็มจอ | `features/chart/chartControls.js` | - |
| ดึงแท่งเทียน + markers + chart state | `features/chart/refreshPrice.js`, `chartState.js` | `/api/candles`, `/api/signals/markers` |
| tooltip ตรึง + รายละเอียด marker | `features/chart/chartTooltip.js` | - |
| Price Hero เหนือกราฟ | `features/price-hero/priceHero.js` | ใช้ response เดิมจาก `refreshPrice.js` |
| Watchlist | `features/watchlist/watchlist.js`, `symbols.js` | `/api/watchlist`, `/api/symbols` |
| Probability panel (textual bar) | `features/gauges/gauges.js` | `/api/ml/latest` |
| สถิติหน้าภาพรวม | `features/overview/refreshOverview.js` | `/api/ml/stats`, `/api/stats`, `/api/journal/stats` |
| กราฟ equity ภาพรวม | `features/overview/drawEquity.js` + `shared/lib/equityData.js` | `/api/journal/stats`, `/api/cfd/paper` |
| แท็บ ML สัญญาณ | `features/ml-signals/refreshMlTab.js`, `feedRow.js` | `/api/ml/*` |
| แท็บ Rule-Based | `features/setup-signals/refreshSetupTab.js` | `/api/stats`, `/api/signals` |
| การ์ด 11-Checklist | `features/setup-signals/setupCards.js` | `/api/setup/latest-all` |
| research แตะ EMA200 | `features/setup-signals/tickTouchResearch.js` | `/api/ticktouch/stats` |
| EMA200 Lab (research observer UI) | `features/ema200-lab/{view.html,lab.css,render.js,refreshLab.js,index.js}` | `/api/ema200-lab/*` ? `docs/ema200_lab.md` |
| Journal P&L | `features/journal/*` | `/api/journal/*`, `/api/models` |
| CFD backtest/paper | `features/cfd/backtest.js`, `paperTrading.js` | `/api/cfd/*` |
| แจ้งเตือนสัญญาณใหม่ | `features/notifications/newSignalAlert.js` | `/api/signals?limit=5` |
| toast / accordion / state block | `shared/ui/toast.js`, `accordion.js`, `states.js` | - |
| countdown ปิดแท่ง | `shared/lib/candleCountdown.js` | - |
| เรียก API (ที่เดียวเท่านั้น) | `shared/api/client.js` | ทุก endpoint |
| format เวลา/เงิน/signal | `shared/lib/formatTime.js`, `formatSignal.js` | - |
| พับ/ขยาย section | `shared/ui/collapsibles.js` | - |

## Backend (`backend/**`)

| อยากแก้ | ไปที่ไฟล์ | เกี่ยวข้อง (เทสต์/ห้าม) |
|---|---|---|
| สูตร 11-Checklist / สัญญาณ | `setup_scorer.py`, `setup_feed.py` | **⛔ logic เทรด — ถามก่อน** · `tests/test_setup_scorer.py` · ข้อต่าง EMA200/Importance-1 ที่พบ: `docs/audit_rulebase_vs_owner_setup_2026-12-16.md` |
| การยิง/กรองสัญญาณ ML | `notifier.py`, `ml_forecaster/` | **⛔ logic เทรด — ถามก่อน** |
| endpoint `/api/*` | `api.py` (Phase B จะแยกเป็น routes) | `docs/api_contract.md` · ห้ามเปลี่ยน response เดิม |
| auth dashboard | `api.py` (require_auth/session) | **⛔ ห้ามแตะโดยไม่ถาม** · `tests/test_api_session.py` |
| ตาราง/SQL | `db.py` (ตารางกลาง), `setup_db.py` (Setup) | `tests/test_db_*.py` |
| EMA200 Lab research observer | `backend/ema200_lab/` (`detector.py`, `backfill.py`, `tracker.py`, `analytics.py`, `live.py`, `db.py`, `config.json`) | `docs/ema200_lab.md` ? `tests/test_ema200_lab*.py` (??????? logic ????) |

| กติกา BREAKOUT/PA (fast-call 2A/2B + watch 15 แท่ง + c6 PA ย้อนหลัง) | `backend/setup_scorer.py`, `backend/setup_feed.py`, `backend/breakout_watch.py`, `backend/db/schema.py` (`breakout_watches`) | `docs/breakout_rules_2026-12-18.md` · `tests/test_breakout_rules.py` · **logic เทรด — อนุมัติโดยเจ้าของ 2026-12-18** |
| Tick Touch Research (เวลาถือ M1=15m/M5=30m+rescue) | `backend/tick_touch_config.json`, `backend/tick_touch_config.py`, `backend/tick_touch_research.py`, `backend/db/tick_touch.py` | `docs/tick_touch_research.md` · `tests/test_time_horizons.py` · hook research-only ใน `setup_feed.py:_check_tick_touch/_resolve_pending_signals` || ราคา/Deriv WS | `data_feed/deriv_feed.py` | `tests/test_deriv_feed.py` |
| เวลาตลาด/fallback symbol | `market_hours.py` | `tests/test_market_hours.py` |
| Telegram | `telegram.py` | `tests/test_telegram.py` |
| อินดิเคเตอร์ (สูตรเทรด) | `indicators.py` | **⛔ logic เทรด — ถามก่อน** · `tests/test_indicators.py` |
| backup / macro | `backup.py`, `macro_feed.py` | - |
| ML model store / threshold / holdout-rollback | `backend/ml_forecaster/model_store.py`, `backend/ml_forecaster/auto_retrain.py`, `backend/notifier.py`, `backend/db/registry.py` | `docs/ml_model_persistence.md` · `tests/test_model_persistence.py` |

## อื่นๆ

| อยากแก้ | ไปที่ไฟล์ |
|---|---|
| ส่งออเดอร์ MT5 | `executor/mt5_executor.py` — **⛔ ถามก่อนทุกครั้ง** |
| deploy ขึ้น VPS | `.github/workflows/deploy.yml` + `docker-compose.yml` + `deploy/` |
| สั่งรันทุกระบบ | `run_live.py` |
| เอกสาร/แผน | `docs/` |
