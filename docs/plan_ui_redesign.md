# แผนรีดีไซน์ UI/UX — XAUUSD Pro Trading Terminal (Phase 1: Login & Phase 2: Dashboard)

> เอกสารแผนงานสำหรับยกระดับภาพลักษณ์ของระบบให้สมกับเป็น **Institutional Trading & Signal Monitoring Terminal**  
> ยึดหลัก **"Information First, Precision & Meaningful Color"** สอดคล้องกับ `docs/design_system.md` และกฎเหล็กใน `AGENTS.md`

---

## 1. ทิศทางการออกแบบใหม่ (Design Philosophy: "Pro Trading Monitor")

### ปัญหาของหน้า Login และบางส่วนของเว็บเดิม
1. **หน้า Login เดิมดูเป็นฟอร์มทั่วไป:** การ์ดสีเทาเรียบๆ (`#1a2233`) บนพื้นหลังทึบ ใช้ฟอนต์ `Segoe UI` และไอคอน Emoji `🔐` ไม่สื่อถึงความเป็นระบบเทรดทองคำ XAUUSD หรือระบบวิเคราะห์ 2 เครื่องยนต์ (Rule-Based + ML LightGBM)
2. **ขาดบริบทของเทอร์มินัล (Terminal Context):** เมื่อเปิดหน้าแรกก่อนล็อกอิน ผู้ใช้ไม่เห็นเอกลักษณ์ของแบรนด์ (`XAUUSD PRO TERMINAL`), สถานะเครื่องยนต์, เวลาตลาด UTC หรือบรรยากาศของห้องค้า/หน้าจอมอนิเตอร์เทรด
3. **ความต่อเนื่องของ Design Tokens:** หน้า Login แยกสไตล์ออกจากตัว Dashboard หลัก (ไม่ได้ใช้ฟอนต์ `Archivo` / `IBM Plex Sans Thai` / `IBM Plex Mono` และชุดสี `#131722` / `#1E222D` / `#2A2E39` เดียวกับหน้าหลัก)

### เอกลักษณ์ใหม่ (Visual Signature)
- **Palette & Surface (TradingView / Bloomberg Dark Slate):**
  - พื้นหลังหลัก (`--bg`): `#0B0E14` ถึง `#131722` พร้อมโครงตารางกราฟจางๆ (Terminal Grid Backdrop) และ Ambient Radial Glow (สีทอง `#E8A33D` จางๆ ผสมสีน้ำเงิน `--accent` `#4C8DFF` และเขียว `--bull` `#16C784`)
  - พื้นผิวการ์ด (`--surface` / `--surface-alt`): `#151924` / `#1E222D` ขอบคมชัด `1px solid #2A2E39` พร้อมเส้นแสงด้านบน (`inset 0 1px 0 rgba(255,255,255,0.06)`)
- **Semantic Color Accents:**
  - **Gold / Commodity (`#E8A33D` / `#F5B041`)**: ใช้กับตราสัญลักษณ์ `Au` (XAUUSD Gold Spot)
  - **Bull (`#16C784`)**: สถานะออนไลน์ (`LIVE`), ทิศทางขึ้น, สัญญาณพร้อมทำงาน
  - **Bear (`#F0465C`)**: แจ้งเตือนข้อผิดพลาด (Login Error), ความเสี่ยง
  - **Accent (`#4C8DFF`)**: ปุ่มหลัก (CTA), Focus ring, Active state
- **Typography (Self-hosted 100% จาก `/static/src/vendor/fonts/`):**
  - **Brand / Header**: `'Archivo'` — คมชัด มั่นคงแบบสถาบันการเงิน
  - **UI & ภาษาไทย**: `'IBM Plex Sans Thai'` — อ่านง่าย คมชัดทุกขนาด
  - **ตัวเลข / พารามิเตอร์ / นาฬิกา UTC**: `'IBM Plex Mono'` (`tabular-nums`) — ตัวเลขเรียงตรงหลักระดับเทอร์มินัล

---

## 2. Phase 1: รีดีไซน์หน้า Login (`GET /login`) — *ดำเนินการในรอบนี้*

### โครงสร้างและองค์ประกอบหน้า Login ใหม่
1. **Terminal Backdrop (พื้นหลังมอนิเตอร์เทรด):**
   - ตารางกราฟความละเอียดสูงแบบจาง (Subtle Trading Grid) + เส้นกราฟจำลอง (SVG Candlestick / Area Curve motif) ด้านหลังเพื่อสร้างบรรยากาศหน้าจอมอนิเตอร์เทรด
2. **Top / Header Bar ของการ์ด (Terminal Identity):**
   - โลโก้ `Au` สีทอง + ป้ายชื่อ **`XAUUSD PRO TERMINAL`** และซับไตเติล `DUAL-ENGINE SIGNAL & EXECUTION MONITOR`
   - ป้ายสถานะสดมุมขวาบน: จุดไฟกระพริบสีเขียว `● SYSTEM READY` คู่กับเวลา `UTC` แบบเรียลไทม์ (คำนวณฝั่ง client)
3. **Engine Telemetry Strip (แถบแสดงสถาปัตยกรรมระบบ):**
   - แสดงป้ายกำกับ 3 โมดูลหลักของระบบให้สมกับเป็นเว็บมอนิเตอร์เทรด:
     - `11-CHECKLIST` (Rule-Based Scorer)
     - `LIGHTGBM M1/M5` (ML Forecaster)
     - `MT5 & TELEGRAM` (Feed & Bridge)
4. **ชุดฟอร์มเข้าสู่ระบบระดับมืออาชีพ (Operator Authentication Form):**
   - ช่องกรอก `Username` และ `Password` พร้อมไอคอนประกอบ, ขอบ Focus ring สี `--accent`, ฟอนต์คมชัดระดับเทอร์มินัล
   - ปุ่มสลับดูรหัสผ่าน (Show/Hide Password toggle) เพื่อความสะดวกในการใช้งานจริงบนมือถือและเดสก์ท็อป
   - กล่องแสดงข้อผิดพลาด (`#err`) ดีไซน์แบบ Semantic Alert (ขอบและพื้นหลังสี `--bear-dim` แสดงเมื่อล็อกอินไม่ผ่าน)
   - ปุ่มกดเข้าสู่ระบบ (**"เข้าสู่ระบบมอนิเตอร์"**) พร้อมสถานะ Loading ขณะส่งข้อมูล
5. **Security & Environment Footer:**
   - แสดงคำแนะนำการตั้งค่า `.env` (`DASHBOARD_USER` / `DASHBOARD_PASS`) และการป้องกัน Session (`HMAC-SHA256 Cookie`) ในรูปแบบกล่องข้อมูลเทคนิคที่เรียบร้อย

### ข้อกำหนดทางเทคนิค (ไม่กระทบระบบเดิม 100%)
- **ไม่แตะ Logic Auth:** คงฟังก์ชัน `login_page()`, `login()`, `logout()`, `require_auth()` และโครงสร้าง `POST /login` (`{username, password}` JSON + Redirect 303) ไว้เหมือนเดิมทุกประการ
- **ไม่บังคับ Auth บนไฟล์ฟอนต์:** เนื่องจาก `/static` ไม่ได้ครอบด้วย `require_auth` หน้า `/login` จึงโหลดฟอนต์จาก `/static/src/vendor/fonts/fonts.css` ได้โดยตรง ไม่พึ่งพา Google Fonts CDN
- **ผ่าน Characterization Tests เดิมทั้งหมด:** คงข้อความสำคัญ เช่น `"XAUUSD Bot"` ใน HTML เพื่อให้ `tests/test_api_endpoints.py::test_login_page_returns_html` ผ่าน 100%

### Phase 1.1 — Security Hardening (ตามรายการผู้ใช้ 15 ธ.ค. 2026)
- **ไม่เปิดเผยรายละเอียดภายในบนหน้าก่อนล็อกอิน:** ลบ hint `.env → DASHBOARD_USER/DASHBOARD_PASS` ออกจากหน้าเว็บสิ้นเชิง · footer "HMAC-SHA256 SESSION" → "SECURE SESSION" · ข้อความ 403 (เคสรหัสเริ่มต้นจาก IP ภายนอก) เปลี่ยนเป็นข้อความกลาง "การเข้าสู่ระบบถูกปฏิเสธ" (เหตุผลละเอียดยังอยู่ใน log ฝั่ง server)
- **Rate limit / lockout ฝั่ง server (POST /login):** ผิดติดกันเกิน `LOGIN_MAX_ATTEMPTS` (default 5) จาก IP เดียวกัน → 429 + `Retry-After` นาน `LOGIN_LOCKOUT_MINUTES` (default 15) นาที — ล็อกอินถูก → ล้างตัวนับ · ใช้ in-memory per-IP (single-process uvicorn) · ทำเฉพาะหน้า login ไม่แตะ basic-auth ของ `/api/*` · เทสต์ใหม่ `tests/test_login_ratelimit.py` 6 เคส
- **ฟอนต์ลดเหลือ 2 ตระกูลบนหน้า login:** IBM Plex Sans Thai (ข้อความ) + IBM Plex Mono (label/ตัวเลข) — ถอด Archivo ออกจากหน้า login · contrast ข้อความรองปรับเป็น `--muted` #8A8F9C (≥4.5:1 WCAG AA)
- **มือถือ:** แถบ engine 3 กล่อง → บรรทัดเดียว · ฟอร์มชิดบนจบในครึ่งบนจอ (วัดจริง 360-430px: formBottom ~52% ของ 780px, ไม่มี horizontal scroll) · input 49px / ปุ่ม 50px (≥44px)
- **2FA (TOTP): เลื่อนออกไป** — เงื่อนไขผู้ใช้ "ถ้าระบบเชื่อมกับบัญชีเทรดจริง" ยังไม่เป็นจริง (dashboard = monitor อ่านอย่างเดียว ไม่ได้สั่งเทรดผ่านหน้าเว็บ — executor MT5 รันแยก) · หากต้องการภายหลังต้องอนุมัติแตะ flow auth แยก

---

## 3. Phase 2: แผนรีดีไซน์ตัวเว็บ Dashboard หลัก (ดำเนินการเมื่อผู้ใช้ OK กับดีไซน์หน้า Login)

หากผู้ใช้ตรวจสอบหน้า Login ใหม่แล้วพอใจ จะขยายดีไซน์ภาษานี้ (Design Language) ไปยังหน้า Dashboard หลัก (`frontend/src/**`) ตามลำดับเฟสย่อยดังนี้:

### Phase 2.1 — Global Shell, Topbar & Navigation Polish
- **ทำความสะอาด `frontend/index.html`:** ลบ `<title>` ซ้ำ และถอดลิงก์ Google Fonts CDN ที่ค้างอยู่ออกให้ใช้ self-hosted fonts 100%
- **ยกระดับ Topbar & Sidebar:**
  - ปรับ Topbar ให้มีเส้นคั่นกลุ่มข้อมูลแบบ Terminal Deck (Brand + Symbol Chip Au + Live Ticker + Telemetry M1/M5/Session/UTC + ปุ่ม Logout สไตล์เดียวกับหน้า Login)
  - เพิ่มตัวบ่งชี้ความสดของข้อมูล (Data Age / Polling Heartbeat indicator) บน Statusbar

### Phase 2.2 — Overview Command Center (หน้าภาพรวม)
- **Unified Terminal Grid:** จัดระเบียบช่องว่าง (gap), ขอบการ์ด (`1px solid #2A2E39`), และหัวข้อ Panel (`.accent-bar` + ลบความเหลื่อมของฟอนต์) ให้คมกริบเหมือนหน้า Login
- **Watchlist & Mini Setup Cards:** ปรับตารางคู่เงินและแถบคะแนน 11-Checklist ให้เป็น Compact Terminal Readout อ่านค่าได้ในเสี้ยววินาที
- **Skeleton Shimmer:** เปลี่ยนสถานะรอโหลดจากขีด `–` นิ่งๆ เป็น Skeleton Shimmer เบาๆ

### Phase 2.3 — Signal Center (ML Signals & Rule-Based 11-Checklist)
- **Confluence & Gate Readout:** ยกระดับการ์ด 11-Checklist และแถบสถิติให้แยกสถานะ `PASS` / `FAIL` / `SHADOW V2` ด้วยป้ายสี Semantic คมชัด
- **Signal Feed Table & Mobile Cards:** ปรับปรุงตารางสัญญาณให้จัดคอลัมน์ตัวเลขตรงหลัก (`tabular-nums`) และแยกสี Entry / SL / TP1 / TP2 อย่างเป็นระบบ

### Phase 2.4 — Performance, Journal & CFD Paper Trade
- **Institutional Report Layout:** ปรับหน้าสถิติ P&L, Equity Curve Header และ Model Registry ให้มีสไตล์เดียวกับ Terminal Telemetry Strip
- **Visual Regression & Build:** รัน `npm run check`, `npm run build` (พร้อม commit `frontend/dist/`) และอัปเดต visual snapshots ทุกขั้นตอน

---

### Phase 2.5 — โหมดสว่าง (Light Mode) — *เสนอไว้ ยังไม่ทำ (ผู้ใช้ถามเรื่องธีม 15 ธ.ค. 2026)*

**คำแนะนำที่ตอบผู้ใช้ไปแล้ว:** ธีมเข้มเป็น default ที่ถูกต้องตามมาตรฐานอุตสาหกรรมเทรด (TradingView/Bloomberg/Binance) — การมอนิเตอร์เกิดช่วงกลางคืนตามเวลาไทย + ประหยัดแบต OLED + สีเทียน contrast สูง · โหมดสว่างมีคุณค่าเฉพาะ **อ่านกลางแจ้ง/แสงจ้า**

ขอบเขตงานเมื่อถึงเวลาทำ (ทำหลัง 2.2–2.4 เสร็จ เพื่อ refactor ครั้งเดียวจบ):
1. **Token refactor:** ย้ายสี hard-code ที่เหลือ (rgba/hex ใน CSS ของแต่ละ feature + สีกราฟใน JS: grid/axis/crosshair/watermark ของ LWC) เข้า `tokens.css` ชุด `[data-theme='light']`
2. **Toggle UI:** ปุ่มบน topbar — มืด/สว่าง/**ตามระบบ** (`prefers-color-scheme`) จำใน localStorage
3. **Visual test:** baseline 2 ชุด (dark/light) — spec เพิ่ม describe ต่อธีม
4. **หน้า login:** ปรับตามธีมที่เลือกด้วย (ผ่าน cookie/localStorage ก่อนล็อกอิน)

---

## 4. เกณฑ์ตรวจสอบความปลอดภัย (Safety Checklist ตาม AGENTS.md)

- [x] **กฎเหล็กข้อ 1:** ไม่แตะ `executor/`, `setup_scorer.py`, `setup_feed.py`, `notifier.py`, `indicators.py`
- [x] **กฎเหล็กข้อ 2:** ไม่สร้าง tag หรือ deploy ขึ้น VPS จนกว่าผู้ใช้จะสั่ง
- [x] **กฎเหล็กข้อ 3:** ไม่ hard-code ความลับ รหัสผ่าน หรือ IP ลงในโค้ด
- [x] **กฎเหล็กข้อ 5:** ไม่เปลี่ยน shape/response ของ `/api/*` เดิม
- [x] **กฎเหล็กข้อ 8:** บันทึกการทำงานใน `WORKLOG.md` ทุกครั้ง
