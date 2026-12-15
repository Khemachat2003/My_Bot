"""
api package — dashboard FastAPI (เดิม backend/api.py ~926 บรรทัด)

Phase B (move-only): แยกเป็น package แต่ **ห้ามเปลี่ยนพฤติกรรม** — paths/
responses/auth เหมือนเดิมทั้งหมด ยังรันด้วยคำสั่งเดิม `uvicorn backend.api:app`

โครงของ package:
- ไฟล์นี้ (module `backend.api`) เก็บ: app + ระบบ auth ทั้งหมด (require_auth /
  session token / DASHBOARD_USER/PASS) + /login /logout /api/health
  เหตุผลที่ auth ต้องอยู่ที่นี่เท่านั้น: tests patch `api.DASHBOARD_USER`
  แล้ว require_auth อ่าน global ของ module นี้ตอน call-time
  (ดู tests/test_frontend_dist.py, tests/test_api_endpoints.py)
- backend/api/schemas.py   ← pydantic Body models (schema กลาง)
- backend/api/routes/      ← APIRouter ตามกลุ่ม endpoint
    market.py         /api/symbol /api/symbols /api/candles /api/watchlist /api/prices
    signals_setup.py  /api/signals* /api/ticktouch/stats /api/stats* /api/setup/*
    ml.py             /api/ml/*
    journal.py        /api/journal/* /api/models
    cfd.py            /api/cfd/*
    web.py            GET / (เสิร์ฟหน้า dist)

ตั้ง basic auth (แนะนำก่อน deploy ขึ้น server จริงที่เข้าได้จากมือถือ/อินเทอร์เน็ต):
    ใส่ใน .env → DASHBOARD_USER=xxx และ DASHBOARD_PASS=xxx
    ถ้าไม่ตั้ง จะไม่มี auth (สะดวกตอน dev บน localhost)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles

from backend import db, setup_db
from backend.api.schemas import LoginBody

ROOT_DIR = Path(__file__).resolve().parent.parent.parent  # backend/api/__init__.py → root
FRONTEND_DIR = ROOT_DIR / "frontend"

# ── .env + credentials (auth ทั้งหมดอยู่ใน module `backend.api` เท่านั้น) ─────
load_dotenv(ROOT_DIR / ".env")
DASHBOARD_USER = os.getenv("DASHBOARD_USER")
DASHBOARD_PASS = os.getenv("DASHBOARD_PASS")

security = HTTPBasic(auto_error=False)

# ── กันรหัสผ่านเริ่มต้นจาก .env.example (คนแปลกหน้า brute-force
# admin/change-me-please บน VPS ที่เปิด port สาธารณะ)
_DEFAULT_USER = "admin"
_DEFAULT_PASS = "change-me-please"


def _default_creds_used() -> bool:
    """True ถ้ายังใช้ user/pass ค่าเริ่มต้นของ .env.example"""
    return DASHBOARD_USER == _DEFAULT_USER and DASHBOARD_PASS == _DEFAULT_PASS


def _is_localhost(request: Request) -> bool:
    try:
        host = request.client.host if request.client else ""
    except Exception:
        host = ""
    return host in ("127.0.0.1", "::1", "localhost", "testclient")


_SESSION_COOKIE = "xauusd_session"
_SESSION_DAYS = 7


# ── Session cookie (HMAC-signed, ไม่มี dependency เพิ่ม) ─────────────────────
def _cookie_secret() -> str:
    """ใช้ DASHBOARD_PASS เป็น seed — เปลี่ยนรหัสผ่าน = เซสชันเก่าใช้ไม่ได้"""
    return (DASHBOARD_PASS or "xauusd-bot-dev") + "::xauusd::bot"


def _sign(raw: str) -> str:
    return hmac.new(
        _cookie_secret().encode("utf-8"), raw.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def create_session_token(username: str) -> str:
    payload = json.dumps({"u": username, "exp": int(time.time()) + _SESSION_DAYS * 86400})
    b64 = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    return f"{b64}.{_sign(b64)}"


def verify_session_token(token: str) -> bool:
    try:
        b64, sig = token.split(".", 1)
        if not hmac.compare_digest(_sign(b64), sig):
            return False
        payload = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8"))
        if payload.get("u") != DASHBOARD_USER:
            return False
        return int(payload.get("exp", 0)) > time.time()
    except Exception:
        return False


def require_auth(request: Request, credentials: HTTPBasicCredentials = Depends(security)):
    """ถ้าไม่ได้ตั้ง DASHBOARD_USER/PASS ใน .env จะปล่อยผ่านหมด (สำหรับ localhost dev).

    รองรับ 2 แบบ: HTTP Basic (API/curl เดิม) หรือ session cookie จากหน้า /login
    — หน้าเว็บ / หรือ /static ไม่มีสิทธิ์ → เปลี่ยนไปหน้า login (ทำงานในทุกเบราว์เซอร์
    รวมถึง VS Code ที่ basic-auth dialog ไม่โชว์), API → 401 JSON ตามปกติ
    """
    if not DASHBOARD_USER or not DASHBOARD_PASS:
        return True
    if credentials is not None:
        ok_user = secrets.compare_digest(credentials.username, DASHBOARD_USER)
        ok_pass = secrets.compare_digest(credentials.password, DASHBOARD_PASS)
        if ok_user and ok_pass:
            if _default_creds_used() and not _is_localhost(request):
                print(
                    "[Security] ❌ ปฏิเสธ login ด้วยรหัสผ่านเริ่มต้นจาก IP ภายนอก — "
                    "ตั้ง DASHBOARD_USER/DASHBOARD_PASS ใน .env ก่อน (ดู .env.example)"
                )
                raise HTTPException(
                    status_code=403,
                    detail="รหัสผ่านเริ่มต้นใช้ได้เฉพาะ localhost — ตั้ง DASHBOARD_USER/DASHBOARD_PASS ใน .env ก่อน",
                )
            return True
    token = request.cookies.get(_SESSION_COOKIE)
    if token and verify_session_token(token):
        return True
    if request.url.path.startswith("/api/"):
        raise HTTPException(
            status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Basic"}
        )
    raise HTTPException(status_code=307, headers={"Location": "/login"})


# ── /docs + /openapi.json ปิดเป็นค่า default (กันเปิดเผยโครงสร้าง API ทั้งหมด
#    บน VPS ที่เข้าถึงได้จากอินเทอร์เน็ต) — เปิดเฉพาะตอน dev: DOCS_ENABLED=1 ──
_DOCS_KW = (
    {}
    if os.getenv("DOCS_ENABLED") == "1"
    else {
        "docs_url": None,
        "redoc_url": None,
        "openapi_url": None,
    }
)
app = FastAPI(title="FX Gold Bot Dashboard", **_DOCS_KW)


@app.on_event("startup")
def _startup():
    db.init_db()
    setup_db.init_setup_db()


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "xauusd-bot"}


# ── หน้า login (session cookie — ใช้ได้กับทุกเบราว์เซอร์ รวมถึง VS Code) ────
# เก็บไว้ในไฟล์นี้พร้อมระบบ auth เพราะ login_page/login อ่าน DASHBOARD_USER/PASS
# ณ runtime (ต้องตอบสนองต่อการ patch ค่าใน tests — ห้าม bind เป็นค่าตายตอน import)
_LOGIN_MSG = ""

LOGIN_HTML = """<!DOCTYPE html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FX Gold Bot — เข้าสู่ระบบ PRO TERMINAL</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 56 56'%3E%3Crect x='.5' y='.5' width='55' height='55' rx='16' fill='%230F1522' stroke='%232A3347'/%3E%3Cpath d='M17.6 23.2v15.2' stroke='%233B82F6' stroke-width='1.2' stroke-linecap='round'/%3E%3Crect x='14.4' y='27.2' width='6.4' height='8' rx='1.2' fill='%233B82F6'/%3E%3Cpath d='M28 16.8v16.8' stroke='%2310B981' stroke-width='1.2' stroke-linecap='round'/%3E%3Crect x='24.8' y='20' width='6.4' height='10.4' rx='1.2' fill='%2310B981'/%3E%3Cpath d='M38.4 9.6v16' stroke='%23F5B83D' stroke-width='1.2' stroke-linecap='round'/%3E%3Crect x='35.2' y='12.8' width='6.4' height='8.8' rx='1.2' fill='%23F5B83D'/%3E%3Cpath d='M10.4 44h35.2' stroke='%232A3347' stroke-width='1' stroke-linecap='round'/%3E%3C/svg%3E">
<link rel="stylesheet" href="/static/src/vendor/fonts/fonts.css">
<link rel="stylesheet" href="/static/vendor/tabler/tabler-icons.min.css">
<style>
  /* ดีไซน์โทนเทอร์มินัลเทรด — 2 ตระกูลฟอนต์: IBM Plex Sans Thai (ข้อความ/ไทย)
     + IBM Plex Mono (label/ตัวเลข) · สีอ่านได้ครบ contrast ≥ 4.5:1 (WCAG AA) */
  :root {
    --bg: #0B0E14;
    --surface: #131722;
    --surface-alt: #1E222D;
    --border: #2A2E39;
    --border-subtle: #1E222D;
    --text: #D1D4DC;
    --text-bright: #F0F3FA;
    --muted: #8A8F9C;   /* label/รอง — contrast ~5.2:1 บน --surface */
    --bull: #16C784;
    --bull-dim: rgba(22, 199, 132, 0.12);
    --bear: #F0465C;
    --bear-dim: rgba(240, 70, 92, 0.12);
    --warn: #E8A33D;
    --warn-dim: rgba(232, 163, 61, 0.14);
    --accent: #4C8DFF;
    --accent-strong: #2962FF;
    --accent-dim: rgba(76, 141, 255, 0.14);
    --font-body: 'IBM Plex Sans Thai','IBM Plex Sans',-apple-system,BlinkMacSystemFont,sans-serif;
    --font-mono: 'IBM Plex Mono','SF Mono',Consolas,monospace;
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }

  body {
    font-family: var(--font-body);
    background-color: var(--bg);
    color: var(--text);
    min-height: 100vh;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 20px 14px;
    position: relative;
    overflow-x: hidden;
  }

  /* พื้นหลังตารางกราฟเทรด + แสง Ambient โทนเทอร์มินัล */
  body::before {
    content: '';
    position: fixed;
    inset: 0;
    z-index: 0;
    pointer-events: none;
    background-image:
      radial-gradient(680px 380px at 85% 8%, rgba(76, 141, 255, 0.11), transparent 65%),
      radial-gradient(560px 340px at 12% 88%, rgba(22, 199, 132, 0.07), transparent 62%),
      radial-gradient(480px 260px at 50% 45%, rgba(232, 163, 61, 0.05), transparent 70%),
      linear-gradient(to right, rgba(42, 46, 57, 0.22) 1px, transparent 1px),
      linear-gradient(to bottom, rgba(42, 46, 57, 0.22) 1px, transparent 1px);
    background-size: auto, auto, auto, 36px 36px, 36px 36px;
  }

  /* เส้นกราฟจำลองจางๆ ด้านหลังให้บรรยากาศหน้าจอมอนิเตอร์เทรด */
  .bg-chart {
    position: fixed;
    inset: auto 0 0 0;
    height: 46vh;
    z-index: 0;
    pointer-events: none;
    opacity: 0.32;
  }
  .bg-chart svg { width: 100%; height: 100%; display: block; }

  .login-shell { position: relative; z-index: 1; width: 100%; max-width: 420px; }

  /* แถบสถานะเทอร์มินัลด้านบนการ์ด — จุดไฟ + นาฬิกา UTC·ICT */
  .terminal-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 7px 12px;
    margin-bottom: 10px;
    background: rgba(19, 23, 34, 0.88);
    border: 1px solid var(--border);
    border-radius: 10px;
    backdrop-filter: blur(8px);
    font-family: var(--font-mono);
    font-size: 10.5px;
    color: var(--muted);
    box-shadow: 0 4px 16px rgba(0, 0, 0, 0.35);
  }
  .t-status {
    display: inline-flex; align-items: center; gap: 7px;
    color: var(--bull); font-weight: 600; letter-spacing: 0.04em;
    white-space: nowrap;
  }
  .live-dot {
    width: 7px; height: 7px; border-radius: 50%;
    background: var(--bull); box-shadow: 0 0 8px var(--bull);
    animation: pulseDot 2s ease-in-out infinite;
  }
  @keyframes pulseDot { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.35; transform: scale(0.92); } }
  .t-clock {
    color: var(--text); font-variant-numeric: tabular-nums;
    background: var(--surface-alt); padding: 2px 8px;
    border-radius: 5px; border: 1px solid rgba(255, 255, 255, 0.05);
    white-space: nowrap;
  }

  /* การ์ดล็อกอินหลัก */
  .card {
    background: linear-gradient(180deg, rgba(23, 28, 40, 0.96) 0%, rgba(19, 23, 34, 0.98) 100%);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 22px 24px 20px;
    box-shadow: 0 20px 50px rgba(0, 0, 0, 0.65), inset 0 1px 0 rgba(255, 255, 255, 0.06);
    backdrop-filter: blur(12px);
    position: relative;
    overflow: hidden;
  }
  .card::before {
    content: '';
    position: absolute; top: 0; left: 0; right: 0; height: 3px;
    background: linear-gradient(90deg, var(--warn) 0%, var(--accent) 55%, var(--bull) 100%);
  }

  /* ส่วนหัวแบรนด์ */
  .brand-head { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }

  /* โลโก้ candlesticks — inline SVG 56x56 (multi-pair: ทอง/น้ำเงิน/เขียว) ไม่มีฟอนต์ในโลโก้ */
  .au-logo {
    width: 56px; height: 56px; flex-shrink: 0;
    filter: drop-shadow(0 4px 14px rgba(59, 130, 246, 0.22));
  }
  .au-logo svg { display: block; width: 100%; height: 100%; }
  .brand-title { min-width: 0; }
  .brand-kicker {
    font-family: var(--font-mono); font-size: 10px; font-weight: 600;
    letter-spacing: 0.14em; color: var(--accent);
    text-transform: uppercase; margin-bottom: 3px; white-space: nowrap;
  }
  h1 {
    font-family: var(--font-body); font-size: 18px; font-weight: 600;
    color: var(--text-bright); letter-spacing: 0.02em;
    margin: 0; line-height: 1.2;
  }
  h1 span { color: var(--warn); }

  /* แถบสรุประบบ — บรรทัดเดียว กระชับ */
  .eng-line {
    display: flex; flex-wrap: wrap; align-items: center;
    column-gap: 12px; row-gap: 4px;
    margin: 0 0 14px; padding: 7px 10px;
    background: rgba(11, 14, 20, 0.6);
    border: 1px solid var(--border-subtle); border-radius: 8px;
    font-family: var(--font-mono); font-size: 10px; color: var(--muted);
    letter-spacing: 0.03em;
  }
  .eng-line span { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }
  .edot { width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0; }
  .edot.ml { background: var(--accent); box-shadow: 0 0 6px rgba(76, 141, 255, 0.6); }
  .edot.rb { background: var(--bull); box-shadow: 0 0 6px rgba(22, 199, 132, 0.6); }
  .edot.fx { background: var(--warn); box-shadow: 0 0 6px rgba(232, 163, 61, 0.6); }

  /* ฟอร์ม */
  .field { margin-bottom: 13px; }
  label {
    display: flex; align-items: center; justify-content: space-between;
    font-size: 11px; font-weight: 600; color: var(--muted);
    text-transform: uppercase; letter-spacing: 0.06em;
    margin: 0 0 6px;
  }
  label .f-tag {
    font-family: var(--font-mono); font-size: 9.5px;
    color: var(--muted); font-weight: 500;
  }
  .input-wrap { position: relative; display: flex; align-items: center; }
  .input-wrap .i-icon {
    position: absolute; left: 12px; color: var(--muted);
    font-size: 15px; pointer-events: none; transition: color 0.15s;
  }
  input {
    width: 100%; min-height: 44px; padding: 12px 38px;
    border-radius: 8px; border: 1px solid var(--border);
    background: #0D111A; color: var(--text-bright);
    font-family: var(--font-body); font-size: 14px;
    transition: border-color 0.15s, box-shadow 0.15s, background 0.15s;
  }
  input::placeholder { color: var(--muted); font-size: 13px; }
  input:focus {
    outline: none; border-color: var(--accent);
    background: #101521; box-shadow: 0 0 0 3px var(--accent-dim);
  }
  .input-wrap:focus-within .i-icon { color: var(--accent); }

  .pw-toggle {
    position: absolute; right: 6px; width: 36px; height: 36px;
    margin: 0; padding: 0; border: none; border-radius: 7px;
    background: transparent; color: var(--muted); cursor: pointer;
    display: grid; place-items: center; font-size: 15px;
    transition: color 0.15s, background 0.15s;
  }
  .pw-toggle:hover { color: var(--text-bright); background: var(--surface-alt); }
  .pw-toggle:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }

  /* ปุ่มหลัก — เด่นที่สุดในหน้า */
  button[type="submit"] {
    width: 100%; min-height: 46px; margin-top: 6px;
    padding: 12px 16px;
    border: 1px solid rgba(76, 141, 255, 0.4); border-radius: 9px;
    background: linear-gradient(135deg, var(--accent-strong) 0%, var(--accent) 100%);
    color: #fff; font-family: var(--font-body);
    font-size: 14.5px; font-weight: 600; letter-spacing: 0.02em;
    cursor: pointer;
    display: inline-flex; align-items: center; justify-content: center; gap: 9px;
    box-shadow: 0 6px 20px rgba(41, 98, 255, 0.35);
    transition: transform 0.12s, box-shadow 0.15s, filter 0.15s;
  }
  button[type="submit"]:hover { filter: brightness(1.08); box-shadow: 0 8px 24px rgba(76, 141, 255, 0.45); }
  button[type="submit"]:active { transform: translateY(1px); }
  button[type="submit"]:disabled { opacity: 0.7; cursor: wait; }
  button[type="submit"]:focus-visible { outline: 2px solid var(--text-bright); outline-offset: 2px; }
  .btn-spinner {
    display: none; width: 14px; height: 14px; flex-shrink: 0;
    border: 2px solid rgba(255, 255, 255, 0.35); border-top-color: #fff;
    border-radius: 50%; animation: spin 0.7s linear infinite;
  }
  button.loading .btn-spinner { display: inline-block; }
  button.loading .b-icon { display: none; }
  @keyframes spin { to { transform: rotate(360deg); } }

  /* กล่องแจ้งเตือนผิดพลาด — ใต้ฟอร์ม + shake เบาๆ */
  .err {
    min-height: 22px; margin: 10px 2px 0;
    color: var(--bear); font-size: 12.5px; font-weight: 600;
    display: flex; align-items: center; gap: 6px; line-height: 1.4;
  }
  .err:not(:empty) {
    padding: 9px 12px; border-radius: 8px;
    background: var(--bear-dim); border: 1px solid rgba(240, 70, 92, 0.35);
  }
  .err:not(:empty)::before { content: '▲'; font-size: 10px; flex-shrink: 0; }
  .err.shake { animation: shakeX 0.32s ease; }
  @keyframes shakeX {
    0%, 100% { transform: translateX(0); }
    20% { transform: translateX(-5px); }
    40% { transform: translateX(4px); }
    60% { transform: translateX(-3px); }
    80% { transform: translateX(2px); }
  }

  /* footer ข้อความทั่วไป — ไม่เปิดเผยรายละเอียดภายในระบบ */
  .sec-foot {
    display: flex; align-items: center; justify-content: space-between;
    margin-top: 10px; padding: 0 6px;
    font-family: var(--font-mono); font-size: 10.5px; color: var(--muted);
  }
  .sec-foot span { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }

  /* มือถือ 360-430px — ชิดบน + บีบช่องว่างให้ฟอร์มอยู่ครึ่งบนจอ ไม่ต้องเลื่อน */
  @media (max-width: 480px) {
    body { padding: 14px 12px; justify-content: flex-start; }
    .card { padding: 16px 16px 14px; }
    h1 { font-size: 16px; }
    .brand-head { margin-bottom: 10px; }
    .eng-line { font-size: 9px; padding: 6px 8px; column-gap: 10px; margin-bottom: 12px; }
    .field { margin-bottom: 10px; }
    label { margin: 0 0 5px; }
    button[type="submit"] { margin-top: 4px; }
    .err { margin: 8px 2px 0; min-height: 20px; }
    .terminal-bar { font-size: 10px; padding: 6px 10px; }
  }
  @media (max-width: 400px) {
    .st-label { display: none; }
    .t-clock { padding: 2px 6px; }
  }
</style>
</head>
<body>
  <div class="bg-chart" aria-hidden="true">
    <svg viewBox="0 0 1440 320" preserveAspectRatio="none">
      <defs>
        <linearGradient id="chartGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#4C8DFF" stop-opacity="0.28"/>
          <stop offset="100%" stop-color="#4C8DFF" stop-opacity="0.0"/>
        </linearGradient>
      </defs>
      <path d="M0,240 L120,225 L240,235 L360,190 L480,205 L600,155 L720,170 L840,120 L960,138 L1080,85 L1200,105 L1320,58 L1440,72 L1440,320 L0,320 Z" fill="url(#chartGrad)"/>
      <path d="M0,240 L120,225 L240,235 L360,190 L480,205 L600,155 L720,170 L840,120 L960,138 L1080,85 L1200,105 L1320,58 L1440,72" fill="none" stroke="#4C8DFF" stroke-width="2" stroke-opacity="0.55"/>
      <path d="M0,265 L180,250 L360,220 L540,210 L720,185 L900,160 L1080,130 L1260,105 L1440,95" fill="none" stroke="#E8A33D" stroke-width="1.5" stroke-dasharray="6 6" stroke-opacity="0.4"/>
    </svg>
  </div>

  <div class="login-shell">
    <div class="terminal-bar">
      <span class="t-status"><span class="live-dot"></span><span class="st-label">SYSTEM READY</span></span>
      <span class="t-clock" id="utcClock">--:--:-- UTC · --:-- ICT</span>
    </div>

    <div class="card">
      <div class="brand-head">
        <div class="au-logo" aria-hidden="true">
          <svg viewBox="0 0 56 56" xmlns="http://www.w3.org/2000/svg">
            <rect x="0.5" y="0.5" width="55" height="55" rx="16" fill="#0F1522" stroke="#2A3347"/>
            <path d="M17.6 23.2v15.2" stroke="#3B82F6" stroke-width="1.2" stroke-linecap="round"/>
            <rect x="14.4" y="27.2" width="6.4" height="8" rx="1.2" fill="#3B82F6"/>
            <path d="M28 16.8v16.8" stroke="#10B981" stroke-width="1.2" stroke-linecap="round"/>
            <rect x="24.8" y="20" width="6.4" height="10.4" rx="1.2" fill="#10B981"/>
            <path d="M38.4 9.6v16" stroke="#F5B83D" stroke-width="1.2" stroke-linecap="round"/>
            <rect x="35.2" y="12.8" width="6.4" height="8.8" rx="1.2" fill="#F5B83D"/>
            <path d="M10.4 44h35.2" stroke="#2A3347" stroke-width="1" stroke-linecap="round"/>
          </svg>
        </div>
        <div class="brand-title">
          <div class="brand-kicker">FX · GOLD PRO TERMINAL</div>
          <h1>FX Gold <span>Bot</span> Dashboard</h1>
        </div>
      </div>

      <div class="eng-line" aria-label="System Engines">
        <span><i class="edot ml"></i>ML ENGINE</span>
        <span><i class="edot rb"></i>RULE-BASED 11</span>
        <span><i class="edot fx"></i>DERIV · MT5</span>
      </div>

      <form id="loginForm">
        <div class="field">
          <label for="usernameInput">
            <span>Username</span>
            <span class="f-tag">OPERATOR ID</span>
          </label>
          <div class="input-wrap">
            <i class="ti ti-user i-icon" aria-hidden="true"></i>
            <input id="usernameInput" name="username" placeholder="ระบุชื่อผู้ใช้" autocomplete="username" required autofocus>
          </div>
        </div>

        <div class="field">
          <label for="passwordInput">
            <span>Password</span>
            <span class="f-tag">ACCESS KEY</span>
          </label>
          <div class="input-wrap">
            <i class="ti ti-lock i-icon" aria-hidden="true"></i>
            <input id="passwordInput" type="password" name="password" placeholder="ระบุรหัสผ่าน" autocomplete="current-password" required>
            <button type="button" class="pw-toggle" id="pwToggle" aria-label="แสดงหรือซ่อนรหัสผ่าน" title="แสดง/ซ่อนรหัสผ่าน">
              <i class="ti ti-eye" id="pwIcon" aria-hidden="true"></i>
            </button>
          </div>
        </div>

        <button type="submit" id="submitBtn">
          <i class="ti ti-terminal-2 b-icon" aria-hidden="true"></i>
          <span class="btn-spinner" id="btnSpinner" aria-hidden="true"></span>
          <span id="submitText">เข้าสู่ระบบมอนิเตอร์</span>
        </button>

        <div class="err" id="err" role="alert" aria-live="polite"></div>
      </form>
    </div>

    <div class="sec-foot">
      <span><i class="ti ti-shield-lock" aria-hidden="true"></i> SECURE SESSION</span>
      <span>FX · GOLD · MULTI-PAIR MONITOR</span>
    </div>
  </div>

<script>
  // นาฬิกา — UTC (วินาที) + เวลาไทย ICT = UTC+7 (ไม่มี daylight saving)
  function pad2(n) { return String(n).padStart(2, '0'); }
  function updateClock() {
    var el = document.getElementById('utcClock');
    if (!el) return;
    var now = new Date();
    var uH = now.getUTCHours(), uM = now.getUTCMinutes(), uS = now.getUTCSeconds();
    var iH = (uH + 7) % 24, iM = uM;
    el.textContent = pad2(uH) + ':' + pad2(uM) + ':' + pad2(uS) + ' UTC · ' + pad2(iH) + ':' + pad2(iM) + ' ICT';
  }
  updateClock();
  setInterval(updateClock, 1000);

  // ปุ่มสลับแสดง/ซ่อนรหัสผ่าน
  document.getElementById('pwToggle').addEventListener('click', function () {
    var pw = document.getElementById('passwordInput');
    var ic = document.getElementById('pwIcon');
    var isPw = pw.type === 'password';
    pw.type = isPw ? 'text' : 'password';
    ic.className = isPw ? 'ti ti-eye-off' : 'ti ti-eye';
  });

  // ส่งฟอร์ม — กด Enter ในช่องใดก็ submit ได้ (form submit default)
  document.getElementById('loginForm').addEventListener('submit', async function (e) {
    e.preventDefault();
    var f = e.target;
    var btn = document.getElementById('submitBtn');
    var txt = document.getElementById('submitText');
    var err = document.getElementById('err');
    err.textContent = '';
    err.classList.remove('shake');
    btn.disabled = true;
    btn.classList.add('loading');
    txt.textContent = 'กำลังตรวจสอบ...';
    function fail(msg) {
      err.textContent = msg;
      err.classList.remove('shake');
      void err.offsetWidth; /* รีสตาร์ท animation */
      err.classList.add('shake');
      btn.disabled = false;
      btn.classList.remove('loading');
      txt.textContent = 'เข้าสู่ระบบมอนิเตอร์';
    }
    try {
      var res = await fetch('/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: f.username.value, password: f.password.value })
      });
      if (res.redirected) {
        location.href = res.url; /* กำลังเข้าสู่ระบบ — คงสถานะ loading ไว้ */
        return;
      }
      var data = await res.json().catch(function () { return {}; });
      fail(data.detail || 'ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง');
    } catch (ex) {
      fail('ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ได้ กรุณาลองใหม่อีกครั้ง');
    }
  });
</script>
</body>
</html>
"""


# ── Rate limit หน้า login (ผู้ใช้อนุมัติ 2026-12-15) ──────────────────────────
# นับเฉพาะความพยายามที่ "ผิด" จาก POST /login ราย IP — ผิดติดกันครบ
# LOGIN_MAX_ATTEMPTS ครั้ง → ปฏิเสธทุกคำขอจาก IP นั้น LOGIN_LOCKOUT_MINUTES นาที
# (ไม่แตะ basic-auth ของ /api/* — ทำเฉพาะหน้า login ตามข้อกำหนดงาน)
# in-memory: รีสตาร์ต process = ล้างตาราง (single-process uvicorn ตามระบบนี้)
_LOGIN_MAX_ATTEMPTS = max(1, int(os.getenv("LOGIN_MAX_ATTEMPTS", "5") or "5"))
_LOGIN_LOCKOUT_MIN = max(0.25, float(os.getenv("LOGIN_LOCKOUT_MINUTES", "15") or "15"))
_login_fail_lock = threading.Lock()
_login_fails: dict[str, list] = {}  # ip → [จำนวนครั้งที่ผิดสะสม, lock_until]


def _login_now() -> float:
    """เวลาปัจจุบัน (แยกเป็นฟังก์ชันเพื่อให้ tests ย้อนเวลาได้)"""
    return time.time()


def _reset_login_rate_limit() -> None:
    """ล้างตาราง rate-limit — tests ใช้ตั้งต้นสะอาดทุกเคส"""
    with _login_fail_lock:
        _login_fails.clear()


def _login_lock_remaining(ip: str) -> float:
    """วินาทีที่เหลือของการล็อก (0 = ไม่ได้ล็อก) — ล็อกหมดอายุแล้วล้างให้เริ่มนับใหม่"""
    with _login_fail_lock:
        state = _login_fails.get(ip)
        if not state:
            return 0.0
        _count, until = state
        if until and until > _login_now():
            return until - _login_now()
        if until:
            _login_fails.pop(ip, None)
        return 0.0


def _record_login_fail(ip: str) -> None:
    """นับความพยายามที่ผิด 1 ครั้ง — ครบเกณฑ์ตั้ง lock แล้วรีเซ็ตตัวนับ"""
    with _login_fail_lock:
        count, _until = _login_fails.get(ip, [0, 0.0])
        count += 1
        until = 0.0
        if count >= _LOGIN_MAX_ATTEMPTS:
            until = _login_now() + _LOGIN_LOCKOUT_MIN * 60
            count = 0
        _login_fails[ip] = [count, until]


def _clear_login_fails(ip: str) -> None:
    """ล็อกอินสำเร็จ → ล้างประวัติความผิดของ IP นั้น"""
    with _login_fail_lock:
        _login_fails.pop(ip, None)


@app.get("/login", response_class=HTMLResponse)
def login_page():
    if not DASHBOARD_USER or not DASHBOARD_PASS:
        return RedirectResponse("/", status_code=303)
    return LOGIN_HTML


@app.post("/login")
def login(body: LoginBody, request: Request):
    if not DASHBOARD_USER or not DASHBOARD_PASS:
        return RedirectResponse("/", status_code=303)
    # ล็อกชั่วคราวถ้า IP นี้ผิดติดกันเกินเกณฑ์ (ปฏิเสธก่อนตรวจสิทธิ์ กัน brute-force)
    ip = request.client.host if request.client else "?"
    remaining = _login_lock_remaining(ip)
    if remaining > 0:
        raise HTTPException(
            status_code=429,
            detail=f"พยายามเข้าสู่ระบบมากเกินไป โปรดลองใหม่ในอีก {int(remaining // 60) + 1} นาที",
            headers={"Retry-After": str(int(remaining) + 1)},
        )
    ok_user = secrets.compare_digest(body.username, DASHBOARD_USER)
    ok_pass = secrets.compare_digest(body.password, DASHBOARD_PASS)
    if not (ok_user and ok_pass):
        _record_login_fail(ip)
        # ข้อความกลาง — ไม่บอกว่าผิดช่องไหน (กัน user enumeration)
        raise HTTPException(status_code=401, detail="ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")
    # กัน brute-force จากอินเทอร์เน็ต: ถ้ายังใช้ user/pass เริ่มต้น → อนุญาตเฉพาะ localhost
    if _default_creds_used() and not _is_localhost(request):
        _record_login_fail(ip)
        print(
            f"[Security] ❌ ปฏิเสธ login ด้วยรหัสผ่านเริ่มต้นจาก IP ภายนอก "
            f"({ip}) — ตั้ง DASHBOARD_USER/DASHBOARD_PASS ใน .env ก่อน"
        )
        # detail กลาง — ไม่เปิดเผยรายละเอียดภายใน (ชื่อตัวแปร/ไฟล์) บนหน้าที่ยังไม่ล็อกอิน
        # (เหตุผลละเอียดอยู่ใน log ฝั่ง server ซึ่งเจ้าของระบบอ่านได้ตามปกติ)
        raise HTTPException(status_code=403, detail="การเข้าสู่ระบบถูกปฏิเสธ")
    _clear_login_fails(ip)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(
        _SESSION_COOKIE,
        create_session_token(body.username),
        max_age=_SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
    )
    return resp


@app.get("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(_SESSION_COOKIE)
    return resp


# ── routers ตามกลุ่ม endpoint (import "หลัง" require_auth — routes modules
#    อ้าง require_auth ผ่าน `from backend.api import require_auth` ตอน import
#    ซึ่งเกิดระหว่าง initialization ของ package นี้ จึงต้องอยู่ท้ายไฟล์)
from backend.api.routes import cfd, journal, market, ml, signals_setup, web  # noqa: E402

app.include_router(market.router)
app.include_router(signals_setup.router)
app.include_router(ml.router)
app.include_router(journal.router)
app.include_router(cfd.router)
app.include_router(web.router)

# ── serve ไฟล์ static ของ frontend (vendor + dist/assets) เหมือนเดิม ─────────
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
