"""Fails if practice/backend appointment fields are still interpolated raw into HTML."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
dev = (ROOT.parents[0] / "templates" / "dev.html").read_text(
    encoding="utf-8", errors="replace"
)

# Prefer the live script body (drop HTML comments carefully enough for asserts).
assert "chatbotEscapeHtml" in dev
assert "function escapeHtml(" in dev

fn_start = dev.find("function append_apcoming_appointments")
assert fn_start != -1, "missing append_apcoming_appointments"
fn_end = dev.find("function formatStartDate", fn_start)
fn = dev[fn_start:fn_end]

# Every practice/backend field interpolated into the appointment card must be escaped.
for field in (
    "fullname",
    "appointment.reasonName",
    "appointment.locationName",
    "appointment.resourceName",
    "appointment.appointmentStatus",
):
    # Raw ${appointment.reasonName} must not appear; escapeHtml(...) must.
    if field == "fullname":
        assert "escapeHtml(fullname)" in fn or "safeFullname" in fn, (
            "FAIL: fullname not escaped in upcoming appointments HTML"
        )
        assert "${fullname}" not in fn, "FAIL: raw ${fullname} still in HTML template"
    else:
        short = field.split(".")[-1]
        assert f"escapeHtml(appointment.{short})" in fn or f"escapeHtml({short})" in fn or (
            f"const {short} = escapeHtml" in fn.replace("  ", " ")
        ) or f"escapeHtml(appointment.{short})" in fn, (
            f"FAIL: {field} not escaped"
        )
        assert f"${{appointment.{short}}}" not in fn, (
            f"FAIL: raw ${{appointment.{short}}} still interpolated"
        )

# reasonName etc. assigned via escapeHtml before template use.
assert "escapeHtml(appointment.reasonName)" in fn
assert "escapeHtml(appointment.locationName)" in fn
assert "escapeHtml(appointment.resourceName)" in fn
assert "escapeHtml(appointment.appointmentStatus)" in fn

# User chat bubbles must escape message text.
user_fn = dev[dev.find("function append_user_message") : dev.find("function showHideBotTyping")]
assert "escapeHtml(message)" in user_fn, "FAIL: append_user_message does not escape"

# Welcome practice string must be escaped before append.
assert "escapeHtml(welcome_message.toString())" in dev or "esc(welcomeMessage)" in dev
assert re.search(
    r"escapeHtml\(\s*welcome_message\.toString\(\)\s*\)|esc\(welcomeMessage\)",
    dev,
)

# Appointment list cards must use textContent, not innerHTML for practice fields.
assert "reasonAndResource.textContent" in dev
assert not re.search(
    r"reasonAndResource\.innerHTML\s*=\s*`\$\{appointment\.reasonName\}",
    dev,
), "FAIL: appointment cards still use innerHTML with raw reasonName"

print("OK: dev.html escapes practice/backend strings before HTML insert")
