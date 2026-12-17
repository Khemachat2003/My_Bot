# ML Model Persistence + Threshold Policy A + Validation/Rollback (2026-12-17)

> แก้ปัญหา accepted model หายตอน deploy + threshold live ไม่ตรงกับตอน retrain + accept จากหลักฐานเปราะ

## 1) Model Store (`backend/ml_forecaster/model_store.py`)
- **persisted volume**: `data/models/` (VPS = `/app/data/models/` อยู่ใน volume `/app/data`) — รอดจาก deploy/restart
- **legacy fallback**: `backend/ml_forecaster/model_m1.joblib`, `model_m5.joblib` (ใน image)
- ลำดับอ่าน: persisted → legacy
- `migrate_all()`: copy legacy → persisted ครั้งแรก (atomic; รันตอน auto_retrain `main()`)
- เขียน (`save_model_bundle`): atomic tmp+rename + backup ตัวเดิมเป็น `<file>.prev`
- `restore_prev_model()`: rollback จาก `.prev` แล้วลบ `.prev` (กันวนซ้ำ)
- env override path (ใช้กับ tests): `ML_MODEL_DIR`

## 2) Threshold Policy A (`ML_CONF_THRESHOLD`)
- ถ้า `ML_CONF_THRESHOLD` ตั้งไว้ (VPS = `0.55`):
  - `notifier._conf_threshold()` ใช้ค่านี้ตอนยิงจริง (เหมือนเดิม)
  - `auto_retrain._fixed_threshold()` ใช้ค่านี้เป็น grid เดียวตอน walk-forward/accept → **retrain/live ตรงกัน**
- ถ้าไม่ตั้ง env: auto_retrain เลือก `CONF_GRID` ตาม net units และบันทึก `chosen_conf` ใน bundle; notifier ใช้ `chosen_conf` ของโมเดล (fallback 0.55)

## 3) Validation Gate (`auto_retrain.py`)
- Walk-forward 6 folds (เดิม) + **holdout ท่อนท้าย** `ML_HOLDOUT_FRAC=0.2` ที่ไม่ถูกใช้เลือก threshold
- เกณฑ์ ACCEPTED (ค่า default ปรับ env ได้):
  - holdout `n >= ML_HOLDOUT_MIN_N (100)`
  - holdout winrate `>= ML_HOLDOUT_MIN_WINRATE (57.0%)`
  - holdout net units `> 0` (payout 0.82)
  - holdout `auc_test >= ML_HOLDOUT_MIN_AUC (0.55)`
- ไม่ผ่าน → `REJECTED` + ไม่แตะ production; บันทึก `last_id`/`last_run` ใน state กัน retrain storm ทุก 6 ชม.
- bundle ใหม่เก็บ `auc_test`, `holdout_n`, `holdout_winrate_pct`, `holdout_net_units`, `version = auto_<timestamp>`, `threshold_policy`

## 4) Active Registry
- `model_registry` เพิ่มคอลัมน์ต่อท้าย: `is_active`, `model_hash`, `artifact` (schema migration)
- `db.mark_model_active()` ตั้ง active ต่อ `model_key` (มี active ได้ตัวเดียว), `_sync_active_registry()` รันตอน auto_retrain start + หลัง rollback
- `/api/models` คืน field เดิม + `is_active/model_hash/artifact`; UI Models ใช้ `is_active` แสดง **ACTIVE**

## 5) Auto-Rollback
- เงื่อนไข (env ปรับได้): `ML_ROLLBACK_MIN_TRADES=100` · `ML_ROLLBACK_WINRATE_PCT=50`
- ถ้ามี `.prev` และผล M5 ล่าสุด 100 ไม้ (resolved) **WR < 50% หรือ net ติดลบ** → restore `.prev`, แจ้ง Telegram, sync active registry

## 6) Deploy checklist
1. ก่อน deploy: backup `data/models` (ถ้ามี) + `data/bot.db` registry
2. หลัง deploy/restart:
   - `docker exec xauusd-bot ls -lh /app/data/models` → ต้องมี `model_m1.joblib`, `model_m5.joblib` (+ `.prev` เมื่อมีการ accept ใหม่)
   - เปิด `/api/models` → ต้องเห็น `is_active=1` และ `model_hash` ของ M1/M5 ตรงกับไฟล์
   - **ห้าม deploy ทับโดยไม่เช็ค**: ไฟล์ใน `data/models` ต้องไม่ถูก reset กลับเป็น legacy ใน image

## 7) Tests
- `tests/test_model_persistence.py`: migration/persisted precedence, save+prev+rollback, registry active, notifier โหลด persisted, fixed threshold A, holdout reject + grid [0.55], auto-rollback
