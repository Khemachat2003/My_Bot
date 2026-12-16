# AGENTS.md — คู่มือนำทางสำหรับ AI agent (และมนุษย์)

## โปรเจกต์คืออะไร

- ระบบเทรดทอง XAUUSD: สัญญาณ 2 เครื่องยนต์ — Rule-Based 11-Checklist (`setup_feed`/`setup_scorer`)
  + ML LightGBM (`ml_forecaster`/`notifier`) → ส่ง Telegram, แสดงบน Dashboard, ส่งออเดอร์ MT5
- รันทุกระบบด้วย supervisor เดียว: `python run_live.py` (auto-restart) · Dashboard: `http://localhost:8000`
- Login dashboard / keys ทั้งหมดอยู่ใน `.env` (เริ่มจาก `.env.example`) — ห้าม hard-code ทุกชนิด

## โครงสร้างโฟลเดอร์

| โฟลเดอร์ | ทำอะไร | คู่มือย่อย |
|---|---|---|
| `backend/` | เครื่องยนต์สัญญาณ + API (FastAPI) + SQLite | `backend/AGENTS.md` |
| `frontend/` | Dashboard SPA (Vite → build เป็น `dist/`) | `frontend/AGENTS.md` |
| `executor/` | MT5 order executor (Windows, รันแยกเครื่อง) | `executor/AGENTS.md` |
| `scripts/` | วินิจฉัย / เครื่องมือข้อมูล / backtest legacy | `scripts/AGENTS.md` |
| `tests/` | pytest (characterization + หน้าเว็บ build) | - |
| `docs/` | เอกสารระบบ + แผน + code_map/api_contract | - |
| `deploy/`, `docker-compose.yml`, `.github/workflows/` | ของ VPS (deploy อัตโนมัติเมื่อ push main) | - |
| `_archive/` | ไฟล์เก่า/ตาย ยังไม่ลบ (รวม index.legacy.html) | - |

## คำสั่งสำคัญ

```bash
./venv/Scripts/python.exe -m pytest -q      # เทสต์ทั้งหมด (180 ต้องผ่าน — มี pre-commit hook บังคับอยู่แล้ว)
./venv/Scripts/python.exe -m ruff check backend   # lint python
python run_live.py                          # รันระบบจริง (api + setup_feed + notifier + ...)
# frontend (ต้อง npm install ครั้งแรก):
cd frontend && npm run check                # lint + typecheck + unit test + build
cd frontend && npm run dev                  # dev server (API จาก uvicorn :8000 ที่ต้องรันคู่)
cd frontend && npm run build                # build → dist/ (แล้ว commit dist — ดูกฎด้านล่าง)
cd frontend && npm run test:visual          # ภาพ + network ต้องตรง baseline
git tag v1.0.x && git push origin v1.0.x    # DEPLOY ขึ้น VPS — ห้ามทำโดยไม่ได้รับสั่ง (กฎข้อ 2)
```

## กฎเหล็ก (ห้ามละเมิด)

1. **ห้ามแตะ `executor/`** และ logic การเทรด/คำนวณ/ส่งสัญญาณ — `setup_scorer.py`, `setup_feed.py`,
   `notifier.py`, `indicators.py` ถ้าต้องแตะ หยุดแล้วถามผู้ใช้ก่อนเสมอ
2. **ห้าม deploy โดยไม่ได้รับสั่ง** — ตอนนี้ deploy ขึ้น VPS ด้วยการ push **tag `v*`** เท่านั้น (push main ไม่ deploy แล้ว) ทำงานบน branch เท่านั้น
3. **ห้ามใส่ความลับในโค้ด** — token/รหัสผ่าน/IP อยู่ที่ `.env` เท่านั้น (รวมถึงไฟล์ test/fixture)
4. **ห้ามอ่านไฟล์ใหญ่ทั้งไฟล์** (`db.py`, `api.py`, `index.html` เก่า) — ใช้ grep/outline
   แล้วอ่านเฉพาะช่วงที่ต้องการ ดูจุดแก้ที่ต้องการจาก `docs/code_map.md` ก่อน
5. **ห้ามเปลี่ยน shape/response ของ `/api/*` เดิม** — ต้องเพิ่มได้ต่อท้ายเท่านั้น (ดู `docs/api_contract.md`)
6. **`frontend/dist/` ต้อง commit** เพราะ VPS ไม่มี Node — แก้ `src/**` แล้วต้อง `npm run build` ใหม่ทุกครั้ง
7. Commit เล็ก ข้อความชัด รัน pytest ผ่านก่อน commit (pre-commit hook จะบล็อกให้เอง)
8. **บันทึกงานทุกครั้งใน `WORKLOG.md`** — agent ทุกตัวเริ่มงานต้องอ่าน `WORKLOG.md` ก่อน (ประวัติแก้ไข +
   สถานะ VPS + playbook ดิสก์เต็ม) และ**จบงานต้อง append log ใหม่ที่ท้ายไฟล์** ตาม template ในนั้น
   — ไฟล์นี้อยู่ LOCAL เท่านั้น (ถูก .gitignore ไว้ ห้าม commit/push/deploy ขึ้น VPS)
9. **Actions แดง ≠ deploy พัง** — หลัง push tag อย่าเชื่อสถานะ run อย่างเดียว: healthcheck เดิมรอแค่ 8 วิ เคย
   false-negative หลายรอบ (v1.0.2/12/13/14 deploy จริงสำเร็จแต่รายงาน fail — แก้เป็น retry 90 วิแล้วตั้งแต่ v1.0.15)
   ต้องพิสูจน์จากของจริง: ดู log run (token อยู่ใน git credential — ใช้แบบไม่พิมพ์ค่า) หรือ curl `/api/health`
   + ไฟล์ asset ใหม่ `/static/dist/assets/index-*` บน VPS (IP + playbook เช็คอยู่ใน WORKLOG) ก่อนสรุปว่าพัง

## ⚠️ ข้อต่างที่รู้อยู่ (ต้องรอเจ้าของอนุมัติก่อนแก้ logic เทรด)

- **Rule-Based Importance-1 (EMA200 touch) vs Setup เจ้าของ** — ตรวจ 2026-12-16 พบว่า
  engine คิด EMA200 จาก buffer สั้น (1000 M1 → ~200 M5 แท่ง) ทำให้ค่า EMA200 เบ้
  → 61/131 ไม้ recent เป็น false touch; Importance-1 ยัง auto-FIRE โดยไม่ดูคะแนน/V2
  (shadow) และทิศทางไม่ตรงฝั่งที่ปิดของแท่ง rejection · รายละเอียด+ตัวอย่าง+ข้อเสนอแก้:
  `docs/audit_rulebase_vs_owner_setup_2026-12-16.md` — **ห้ามแก้ `setup_scorer.py`/
  `setup_feed.py` เองก่อนได้รับอนุมัติ**

## อยากแก้อะไร → ไปที่ไหน

ดูตารางเต็มใน `docs/code_map.md` — ตัวอย่าง:

| อยากแก้ | ไปที่ไฟล์ | เกี่ยวข้อง |
|---|---|---|
| สี/ธีมหน้าเว็บ | `frontend/src/styles/tokens.css` | build ใหม่ + commit dist |
| การ์ดสัญญาณ / ตาราง | `frontend/src/features/*/` | `GET /api/*` (code_map) |
| endpoint ใหม่ | `backend/api.py` (→ Phase B แยกเป็น routes) | เทสต์ + api_contract |
| สูตรเทรด/R:R | `executor/…`, `backend/setup_scorer.py` | **ห้ามแตะโดยไม่ถาม** |

## เมื่อไรต้องถามผู้ใช้ก่อน

- แตะ logic การเทรด/การคำนวณ/การส่งสัญญาณ (ข้อ 1)
- เพิ่ม library/dependency ใหม่ทั้ง Python และ npm
- เปลี่ยน deploy pipeline / docker-compose / auth ของ dashboard
- ลบไฟล์ใน `_archive/`
