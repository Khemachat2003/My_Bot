"""tests/test_setup_feed_telegram_alert.py — regression บั๊ก Telegram ALERT เงียบ (v1.0.42)

ตั้งแต่ deploy v1.0.42 (23/12/2026) conditions_log มีค่า metadata string
(_touch_case/_entry_pattern) ปนกับ dict ของเช็คลิสต์ → ลูปสร้างข้อความ ALERT
เรียก v.get("pass") ตรง ๆ ชน AttributeError ทุกครั้งที่ยิงสัญญาณ
(42 ไม้บน VPS ไม่มี Telegram ALERT — วินิจฉัยใน WORKLOG 25/12/2026)
· deterministic ไม่ดึงเน็ต ไม่แตะ DB
"""

from backend.setup_feed import _summarize_conditions

# รูป conditions_log จริงหลัง v1.0.41/42: dict เช็คลิสต์ + metadata string ปนกัน
LOG = {
    "c1_fractal_sr": {"pass": True, "note": "zone 3685.7-3689.3"},
    "c2_bb_break": {"pass": False, "note": "ไม่เบรกแบนด์"},
    "_touch_case": "WICK_BOUNCE",  # ← string metadata (v1.0.42)
    "_entry_pattern": "WICK_BOUNCE",  # ← string metadata (v1.0.41/42)
    "_v2_gate": {"pass": False, "shadow": True, "note": "h1_trend=DOWN"},
}


def test_string_metadata_does_not_crash():
    """ก่อน fix: AttributeError: 'str' object has no attribute 'get' ทุกไม้"""
    checklist_txt, all_checks_txt = _summarize_conditions(LOG)
    assert isinstance(checklist_txt, str)
    assert isinstance(all_checks_txt, str)


def test_passed_names_from_dict_values_only():
    checklist_txt, _ = _summarize_conditions(LOG)
    # c1_fractal_sr → "1 fratal sr" (quirk เดิม: replace("c","") กิน c ใน "fractal")
    assert checklist_txt == "1 fratal sr"
    assert "WICK_BOUNCE" not in checklist_txt  # string metadata ต้องไม่รวม


def test_all_checks_skips_string_keeps_dicts():
    _, all_checks_txt = _summarize_conditions(LOG)
    lines = all_checks_txt.splitlines()
    assert len(lines) == 3  # c1, c2, _v2_gate — ข้าม string metadata 2 ตัว
    assert lines[0].startswith("✅") and "1 fratal sr" in lines[0]
    assert lines[1].startswith("❌") and "2 bb break" in lines[1]
    assert lines[2].startswith("❌") and "v2 gate" in lines[2]
    assert "WICK_BOUNCE" not in all_checks_txt


def test_empty_log_gives_none_and_empty():
    assert _summarize_conditions({}) == ("none", "")


def test_note_truncated_to_40_chars():
    log = {"c1_fractal_sr": {"pass": True, "note": "x" * 80}}
    _, all_checks_txt = _summarize_conditions(log)
    assert ("x" * 40) in all_checks_txt
    assert ("x" * 41) not in all_checks_txt
