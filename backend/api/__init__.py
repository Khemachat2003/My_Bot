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
app = FastAPI(title="XAUUSD Bot Dashboard", **_DOCS_KW)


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
# ไม่เฉลย user/pass เริ่มต้นบนหน้า login (กันคนแปลกหน้าลองรหัสผ่านจากที่เห็นบนหน้าเว็บ)
_HINT = (
    "<div class='hint'>"
    "<span class='hint-badge'>ENV CONFIG</span>"
    "<span>ชื่อผู้ใช้/รหัสผ่านตั้งได้ในไฟล์ <code>.env</code> → "
    "<code>DASHBOARD_USER</code> / <code>DASHBOARD_PASS</code></span>"
    "</div>"
)

LOGIN_HTML = f"""<!DOCTYPE html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>XAUUSD Bot — เข้าสู่ระบบ PRO TERMINAL</title>
<link rel="icon" href="data:,">
<link rel="stylesheet" href="/static/src/vendor/fonts/fonts.css">
<link rel="stylesheet" href="/static/vendor/tabler/tabler-icons.min.css">
<style>
  :root {{
    --bg: #0B0E14;
    --surface: #131722;
    --surface-alt: #1E222D;
    --surface-hover: #252A37;
    --border: #2A2E39;
    --border-subtle: #1E222D;
    --text: #D1D4DC;
    --text-bright: #F0F3FA;
    --muted: #8A8F9C;
    --dim: #5D6673;
    --bull: #16C784;
    --bull-dim: rgba(22, 199, 132, 0.12);
    --bear: #F0465C;
    --bear-dim: rgba(240, 70, 92, 0.12);
    --warn: #E8A33D;
    --warn-dim: rgba(232, 163, 61, 0.14);
    --accent: #4C8DFF;
    --accent-strong: #2962FF;
    --accent-dim: rgba(76, 141, 255, 0.14);
    --font-display: 'Archivo', -apple-system, BlinkMacSystemFont, sans-serif;
    --font-body: 'IBM Plex Sans Thai', 'IBM Plex Sans', -apple-system, BlinkMacSystemFont, sans-serif;
    --font-mono: 'IBM Plex Mono', 'SF Mono', Consolas, monospace;
  }}

  * {{ box-sizing: border-box; margin: 0; padding: 0; }}

  body {{
    font-family: var(--font-body);
    background-color: var(--bg);
    color: var(--text);
    min-height: 100vh;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 24px 16px;
    position: relative;
    overflow-x: hidden;
  }}

  /* พื้นหลังตารางกราฟเทรด + แสง Ambient โทนเทอร์มินัล */
  body::before {{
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
  }}

  /* เส้นกราฟจำลองจางๆ ด้านหลังให้สมกับเป็นเว็บมอนิเตอร์เทรด */
  .bg-chart {{
    position: fixed;
    inset: auto 0 0 0;
    height: 46vh;
    z-index: 0;
    pointer-events: none;
    opacity: 0.32;
  }}
  .bg-chart svg {{
    width: 100%;
    height: 100%;
    display: block;
  }}

  .login-shell {{
    position: relative;
    z-index: 1;
    width: 100%;
    max-width: 440px;
  }}

  /* แถบสถานะเทอร์มินัลด้านบนการ์ด */
  .terminal-bar {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 8px 14px;
    margin-bottom: 10px;
    background: rgba(19, 23, 34, 0.88);
    border: 1px solid var(--border);
    border-radius: 10px;
    backdrop-filter: blur(8px);
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--muted);
    box-shadow: 0 4px 16px rgba(0, 0, 0, 0.35);
  }}
  .t-status {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    color: var(--bull);
    font-weight: 600;
    letter-spacing: 0.04em;
  }}
  .live-dot {{
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--bull);
    box-shadow: 0 0 8px var(--bull);
    animation: pulseDot 2s ease-in-out infinite;
  }}
  @keyframes pulseDot {{
    0%, 100% {{ opacity: 1; transform: scale(1); }}
    50% {{ opacity: 0.35; transform: scale(0.92); }}
  }}
  .t-clock {{
    color: var(--text);
    font-variant-numeric: tabular-nums;
    background: var(--surface-alt);
    padding: 2px 8px;
    border-radius: 5px;
    border: 1px solid rgba(255, 255, 255, 0.05);
  }}

  /* การ์ดล็อกอินหลัก */
  .card {{
    background: linear-gradient(180deg, rgba(23, 28, 40, 0.96) 0%, rgba(19, 23, 34, 0.98) 100%);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 28px 30px 26px;
    box-shadow:
      0 20px 50px rgba(0, 0, 0, 0.65),
      inset 0 1px 0 rgba(255, 255, 255, 0.06);
    backdrop-filter: blur(12px);
    position: relative;
    overflow: hidden;
  }}
  /* เส้นคาดสีทอง+ฟ้าด้านบนการ์ด */
  .card::before {{
    content: '';
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    height: 3px;
    background: linear-gradient(90deg, var(--warn) 0%, var(--accent) 55%, var(--bull) 100%);
  }}

  /* ส่วนหัวแบรนด์ XAUUSD PRO TERMINAL */
  .brand-head {{
    display: flex;
    align-items: center;
    gap: 14px;
    margin-bottom: 16px;
  }}
  .au-badge {{
    width: 46px;
    height: 46px;
    border-radius: 12px;
    display: grid;
    place-items: center;
    position: relative;
    background: linear-gradient(135deg, rgba(232, 163, 61, 0.22), rgba(232, 163, 61, 0.06));
    border: 1px solid rgba(232, 163, 61, 0.45);
    color: var(--warn);
    font-family: var(--font-display);
    font-weight: 700;
    font-size: 18px;
    letter-spacing: 0.5px;
    box-shadow: 0 4px 14px rgba(232, 163, 61, 0.15);
    flex-shrink: 0;
  }}
  .au-badge small {{
    position: absolute;
    bottom: 3px;
    right: 5px;
    font-family: var(--font-mono);
    font-size: 8px;
    color: var(--text);
    opacity: 0.75;
  }}
  .brand-title {{
    min-width: 0;
  }}
  .brand-kicker {{
    font-family: var(--font-mono);
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.12em;
    color: var(--accent);
    text-transform: uppercase;
    margin-bottom: 3px;
  }}
  h1 {{
    font-family: var(--font-display);
    font-size: 20px;
    font-weight: 700;
    color: var(--text-bright);
    letter-spacing: 0.02em;
    margin: 0;
    line-height: 1.2;
  }}
  h1 span {{
    color: var(--warn);
  }}
  .sub {{
    color: var(--muted);
    font-size: 13px;
    margin: 4px 0 0;
    line-height: 1.45;
  }}

  /* แถบป้ายโมดูลมอนิเตอร์เทรด (2 เครื่องยนต์ + MT5) */
  .engine-strip {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 7px;
    margin: 16px 0 20px;
    padding: 9px;
    background: rgba(11, 14, 20, 0.65);
    border: 1px solid var(--border-subtle);
    border-radius: 10px;
  }}
  .eng-chip {{
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 6px 8px;
    background: var(--surface-alt);
    border-radius: 7px;
    border-left: 2px solid var(--accent);
  }}
  .eng-chip.rule {{ border-left-color: var(--bull); }}
  .eng-chip.exec {{ border-left-color: var(--warn); }}
  .eng-chip .e-tag {{
    font-family: var(--font-mono);
    font-size: 9px;
    font-weight: 600;
    color: var(--muted);
    letter-spacing: 0.05em;
  }}
  .eng-chip .e-val {{
    font-size: 11px;
    font-weight: 600;
    color: var(--text-bright);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}

  /* กล่องแจ้งเตือน Error */
  .err {{
    color: var(--bear);
    font-size: 12.5px;
    font-weight: 500;
    margin: 0 0 12px;
    min-height: 20px;
    display: flex;
    align-items: center;
    gap: 6px;
    line-height: 1.4;
  }}
  .err:not(:empty) {{
    padding: 9px 12px;
    border-radius: 8px;
    background: var(--bear-dim);
    border: 1px solid rgba(240, 70, 92, 0.35);
  }}
  .err:not(:empty)::before {{
    content: '▲';
    font-size: 10px;
    flex-shrink: 0;
  }}

  /* ฟอร์มล็อกอิน */
  .field {{
    margin-bottom: 15px;
  }}
  label {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 11.5px;
    font-weight: 600;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin: 0 0 6px;
  }}
  label .f-tag {{
    font-family: var(--font-mono);
    font-size: 10px;
    color: var(--dim);
    font-weight: 500;
  }}
  .input-wrap {{
    position: relative;
    display: flex;
    align-items: center;
  }}
  .input-wrap .i-icon {{
    position: absolute;
    left: 12px;
    color: var(--muted);
    font-size: 16px;
    pointer-events: none;
    transition: color 0.15s;
  }}
  input {{
    width: 100%;
    padding: 11px 38px 11px 38px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: #0D111A;
    color: var(--text-bright);
    font-family: var(--font-body);
    font-size: 14px;
    transition: border-color 0.15s, box-shadow 0.15s, background 0.15s;
  }}
  input::placeholder {{
    color: var(--dim);
    font-size: 13px;
  }}
  input:focus {{
    outline: none;
    border-color: var(--accent);
    background: #101521;
    box-shadow: 0 0 0 3px var(--accent-dim);
  }}
  .input-wrap:focus-within .i-icon {{
    color: var(--accent);
  }}

  /* ปุ่มสลับดูรหัสผ่าน */
  .pw-toggle {{
    position: absolute;
    right: 8px;
    width: 28px;
    height: 28px;
    margin: 0;
    padding: 0;
    border: none;
    border-radius: 6px;
    background: transparent;
    color: var(--muted);
    cursor: pointer;
    display: grid;
    place-items: center;
    font-size: 15px;
    transition: color 0.15s, background 0.15s;
  }}
  .pw-toggle:hover {{
    color: var(--text-bright);
    background: var(--surface-alt);
  }}

  /* ปุ่ม Submit หลัก */
  button[type="submit"] {{
    width: 100%;
    margin-top: 6px;
    padding: 12px 16px;
    border: 1px solid rgba(76, 141, 255, 0.4);
    border-radius: 9px;
    background: linear-gradient(135deg, var(--accent-strong) 0%, var(--accent) 100%);
    color: #fff;
    font-family: var(--font-body);
    font-size: 14.5px;
    font-weight: 600;
    letter-spacing: 0.02em;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    box-shadow: 0 6px 20px rgba(41, 98, 255, 0.35);
    transition: transform 0.12s, box-shadow 0.15s, filter 0.15s;
  }}
  button[type="submit"]:hover {{
    filter: brightness(1.08);
    box-shadow: 0 8px 24px rgba(76, 141, 255, 0.45);
  }}
  button[type="submit"]:active {{
    transform: translateY(1px);
  }}
  button[type="submit"]:disabled {{
    opacity: 0.65;
    cursor: wait;
  }}

  /* ส่วนท้ายการ์ด (.env hint + security note) */
  .hint {{
    display: flex;
    align-items: flex-start;
    gap: 9px;
    color: var(--muted);
    font-size: 11.5px;
    margin-top: 20px;
    padding-top: 15px;
    border-top: 1px solid var(--border-subtle);
    line-height: 1.55;
  }}
  .hint-badge {{
    font-family: var(--font-mono);
    font-size: 9.5px;
    font-weight: 600;
    color: var(--accent);
    background: var(--accent-dim);
    border: 1px solid rgba(76, 141, 255, 0.25);
    padding: 2px 6px;
    border-radius: 4px;
    white-space: nowrap;
    margin-top: 1px;
  }}
  code {{
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--text-bright);
    background: var(--surface-alt);
    border: 1px solid var(--border);
    padding: 1px 5px;
    border-radius: 4px;
  }}

  .sec-foot {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-top: 12px;
    padding: 0 6px;
    font-family: var(--font-mono);
    font-size: 10.5px;
    color: var(--dim);
  }}
  .sec-foot span {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }}

  @media (max-width: 480px) {{
    .card {{ padding: 22px 20px 20px; }}
    .engine-strip {{ grid-template-columns: 1fr; gap: 6px; }}
    .eng-chip {{ flex-direction: row; align-items: center; justify-content: space-between; }}
    h1 {{ font-size: 18px; }}
  }}
</style>
</head>
<body>
  <!-- เส้นกราฟจำลองพื้นหลังสไตล์ TradingView Terminal -->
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
    <!-- แถบสถานะเทอร์มินัลด้านบน -->
    <div class="terminal-bar">
      <span class="t-status"><span class="live-dot"></span>TERMINAL MONITOR READY</span>
      <span class="t-clock" id="utcClock">--:--:-- UTC</span>
    </div>

    <div class="card">
      <div class="brand-head">
        <div class="au-badge" aria-hidden="true">Au<small>79</small></div>
        <div class="brand-title">
          <div class="brand-kicker">XAUUSD PRO TERMINAL</div>
          <h1>XAUUSD <span>Bot</span> Dashboard</h1>
          <p class="sub">กรอกชื่อผู้ใช้และรหัสผ่านเพื่อเข้าสู่มอนิเตอร์เทรด</p>
        </div>
      </div>

      <!-- แถบแสดงโมดูลระบบ 2 เครื่องยนต์ -->
      <div class="engine-strip" aria-label="System Engines">
        <div class="eng-chip">
          <span class="e-tag">ML ENGINE</span>
          <span class="e-val">LightGBM M1/M5</span>
        </div>
        <div class="eng-chip rule">
          <span class="e-tag">RULE-BASED</span>
          <span class="e-val">11-Checklist</span>
        </div>
        <div class="eng-chip exec">
          <span class="e-tag">FEED &amp; EXEC</span>
          <span class="e-val">Deriv · MT5</span>
        </div>
      </div>

      <div class="err" id="err" role="alert"></div>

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
          <i class="ti ti-terminal-2" aria-hidden="true"></i>
          <span id="submitText">เข้าสู่ระบบมอนิเตอร์</span>
        </button>
      </form>

      {_HINT}
    </div>

    <div class="sec-foot">
      <span><i class="ti ti-shield-lock"></i> HMAC-SHA256 SESSION</span>
      <span>XAUUSD · GOLD SPOT MONITOR</span>
    </div>
  </div>

<script>
  // อัปเดตเวลา UTC สดบนหัวการ์ดมอนิเตอร์
  function updateUtcClock() {{
    const el = document.getElementById('utcClock');
    if (!el) return;
    const now = new Date();
    const hh = String(now.getUTCHours()).padStart(2, '0');
    const mm = String(now.getUTCMinutes()).padStart(2, '0');
    const ss = String(now.getUTCSeconds()).padStart(2, '0');
    el.textContent = hh + ':' + mm + ':' + ss + ' UTC';
  }}
  updateUtcClock();
  setInterval(updateUtcClock, 1000);

  // ปุ่มสลับแสดง/ซ่อนรหัสผ่าน
  document.getElementById('pwToggle').addEventListener('click', () => {{
    const pw = document.getElementById('passwordInput');
    const ic = document.getElementById('pwIcon');
    const isPw = pw.type === 'password';
    pw.type = isPw ? 'text' : 'password';
    ic.className = isPw ? 'ti ti-eye-off' : 'ti ti-eye';
  }});

  // ส่งฟอร์มเข้าสู่ระบบ (คง behavior เดิม 100%)
  document.getElementById('loginForm').addEventListener('submit', async (e) => {{
    e.preventDefault();
    const f = e.target;
    const btn = document.getElementById('submitBtn');
    const txt = document.getElementById('submitText');
    const err = document.getElementById('err');
    err.textContent = '';
    btn.disabled = true;
    txt.textContent = 'กำลังตรวจสอบสิทธิ์...';
    try {{
      const res = await fetch('/login', {{
        method: 'POST',
        headers: {{'Content-Type': 'application/json'}},
        body: JSON.stringify({{
          username: f.username.value,
          password: f.password.value
        }})
      }});
      if (res.redirected) {{
        location.href = res.url;
      }} else {{
        const data = await res.json().catch(() => ({{}}));
        err.textContent = data.detail || 'ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง';
        btn.disabled = false;
        txt.textContent = 'เข้าสู่ระบบมอนิเตอร์';
      }}
    }} catch (ex) {{
      err.textContent = 'ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ได้ กรุณาลองใหม่อีกครั้ง';
      btn.disabled = false;
      txt.textContent = 'เข้าสู่ระบบมอนิเตอร์';
    }}
  }});
</script>
</body>
</html>
"""


@app.get("/login", response_class=HTMLResponse)
def login_page():
    if not DASHBOARD_USER or not DASHBOARD_PASS:
        return RedirectResponse("/", status_code=303)
    return LOGIN_HTML


@app.post("/login")
def login(body: LoginBody, request: Request):
    if not DASHBOARD_USER or not DASHBOARD_PASS:
        return RedirectResponse("/", status_code=303)
    ok_user = secrets.compare_digest(body.username, DASHBOARD_USER)
    ok_pass = secrets.compare_digest(body.password, DASHBOARD_PASS)
    if not (ok_user and ok_pass):
        raise HTTPException(status_code=401, detail="ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")
    # กัน brute-force จากอินเทอร์เน็ต: ถ้ายังใช้ user/pass เริ่มต้น → อนุญาตเฉพาะ localhost
    if _default_creds_used() and not _is_localhost(request):
        print(
            f"[Security] ❌ ปฏิเสธ login ด้วยรหัสผ่านเริ่มต้นจาก IP ภายนอก "
            f"({request.client.host if request.client else '?'}) — ตั้ง DASHBOARD_USER/DASHBOARD_PASS ใน .env ก่อน"
        )
        raise HTTPException(
            status_code=403,
            detail="รหัสผ่านเริ่มต้นใช้ได้เฉพาะ localhost — ตั้ง DASHBOARD_USER/DASHBOARD_PASS ใน .env ก่อน",
        )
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
