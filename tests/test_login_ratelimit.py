"""Rate limit หน้า login (ผู้ใช้อนุมัติ 2026-12-15) — lockout ชั่วคราวฝั่ง server

เทสต์เฉพาะ POST /login (ไม่แตะ basic-auth ของ /api/*):
- ผิดติดกันครบ LOGIN_MAX_ATTEMPTS ครั้งจาก IP เดียวกัน → 429 + Retry-After
  (แม้จะใส่รหัสถูกต้องในช่วงถูกล็อกก็ถูกปฏิเสธ — กัน brute-force ต่อเนื่อง)
- ล็อกอินสำเร็จ → ล้างตัวนับของ IP นั้น
- lock หมดอายุ (ย้อนเวลาด้วย monkeypatch _login_now) → นับชุดใหม่ได้
- ข้อความตอนผิดเป็นข้อความกลาง (ไม่บอกว่าผิดช่องไหน)
- หน้า /login ไม่เปิดเผยรายละเอียดภายในระบบ (.env / ชื่อตัวแปร / อัลกอริทึม)
"""

from __future__ import annotations

import pytest

import backend.api as api


@pytest.fixture(autouse=True)
def _fresh_rate_limit():
    """ทุกเคสเริ่ม/จบด้วยตาราง rate-limit สะอาด (กันปนระหว่างเคส)"""
    api._reset_login_rate_limit()
    yield
    api._reset_login_rate_limit()


def _wrong(client) -> int:
    r = client.post("/login", json={"username": "user", "password": "nope"})
    return r.status_code


def test_wrong_login_message_is_generic(auth_client):
    """ผิด → 401 ข้อความกลาง ไม่บอกว่าผิดช่องไหน"""
    r = auth_client.post("/login", json={"username": "user", "password": "nope"})
    assert r.status_code == 401
    assert r.json()["detail"] == "ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง"


def test_lockout_after_max_attempts(auth_client):
    """ผิดครบเกณฑ์ (default 5) → คำขอถัดไป 429 + Retry-After"""
    limit = api._LOGIN_MAX_ATTEMPTS
    for _ in range(limit):
        assert _wrong(auth_client) == 401
    r = auth_client.post("/login", json={"username": "user", "password": "nope"})
    assert r.status_code == 429
    assert "Retry-After" in r.headers
    assert "มากเกินไป" in r.json()["detail"]


def test_locked_out_rejects_even_correct_creds(auth_client):
    """ช่วงถูกล็อก → ใส่ถูกก็ปฏิเสธ (กัน brute-force ต่อเนื่อง)"""
    for _ in range(api._LOGIN_MAX_ATTEMPTS):
        assert _wrong(auth_client) == 401
    r = auth_client.post(
        "/login", json={"username": "user", "password": "pass"}, follow_redirects=False
    )
    assert r.status_code == 429


def test_success_clears_fail_counter(auth_client):
    """ผิด 4 ครั้ง → ถูก 1 ครั้ง (reset) → ผิดอีก 4 ครั้งติดกันยังไม่โดนล็อก"""
    for _ in range(4):
        assert _wrong(auth_client) == 401
    ok = auth_client.post(
        "/login", json={"username": "user", "password": "pass"}, follow_redirects=False
    )
    assert ok.status_code == 303
    for _ in range(4):
        assert _wrong(auth_client) == 401
    # ครั้งที่ 5 (หลัง reset) ยังเป็น 401 ปกติ — ไม่ใช่ 429
    assert _wrong(auth_client) == 401


def test_lockout_expires_then_recounts(auth_client, monkeypatch):
    """lock หมดอายุ → ปลดล็อกและเริ่มนับชุดใหม่"""
    for _ in range(api._LOGIN_MAX_ATTEMPTS):
        assert _wrong(auth_client) == 401
    assert _wrong(auth_client) == 429
    base = api._login_now()
    # ย้อนเวลาไปข้างหน้าพ้นระยะ lock
    monkeypatch.setattr(api, "_login_now", lambda: base + api._LOGIN_LOCKOUT_MIN * 60 + 1)
    assert _wrong(auth_client) == 401  # ปลดล็อกแล้ว — นับชุดใหม่


def test_login_page_hides_internal_details(auth_client):
    """หน้า /login (ก่อนล็อกอิน) ห้ามเปิดเผย .env / ชื่อตัวแปร / อัลกอริทึม"""
    r = auth_client.get("/login")
    assert r.status_code == 200
    assert "FX Gold Bot" in r.text  # ยืนยันยังเป็นหน้า login ของระบบเดิม
    for secret_leak in (".env", "DASHBOARD_USER", "DASHBOARD_PASS", "HMAC"):
        assert secret_leak not in r.text, f"รั่วรายละเอียดภายใน: {secret_leak}"
    assert "SECURE SESSION" in r.text
