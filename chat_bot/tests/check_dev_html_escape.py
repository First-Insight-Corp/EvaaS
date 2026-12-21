"""Fails if practice/backend appointment fields are still interpolated raw into HTML."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT.parents[0] / "templates"


def _assert_theme_escapes(dev: str, label: str) -> None:
    # Prefer the live script body (drop HTML comments carefully enough for asserts).
    assert "chatbotEscapeHtml" in dev or "function escapeHtml(" in dev, (
        f"FAIL: {label} missing escapeHtml"
    )
    assert "function escapeHtml(" in dev

    fn_start = dev.find("function append_apcoming_appointments")
    assert fn_start != -1, f"FAIL: {label} missing append_apcoming_appointments"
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
                f"FAIL: {label} fullname not escaped in upcoming appointments HTML"
            )
            assert "${fullname}" not in fn, (
                f"FAIL: {label} raw ${{fullname}} still in HTML template"
            )
        else:
            short = field.split(".")[-1]
            assert f"escapeHtml(appointment.{short})" in fn or f"escapeHtml({short})" in fn or (
                f"const {short} = escapeHtml" in fn.replace("  ", " ")
            ) or f"escapeHtml(appointment.{short})" in fn, (
                f"FAIL: {label} {field} not escaped"
            )
            assert f"${{appointment.{short}}}" not in fn, (
                f"FAIL: {label} raw ${{appointment.{short}}} still interpolated"
            )

    # reasonName etc. assigned via escapeHtml before template use.
    assert "escapeHtml(appointment.reasonName)" in fn
    assert "escapeHtml(appointment.locationName)" in fn
    assert "escapeHtml(appointment.resourceName)" in fn
    assert "escapeHtml(appointment.appointmentStatus)" in fn

    # User chat bubbles must escape message text.
    user_fn = dev[dev.find("function append_user_message") : dev.find("function showHideBotTyping")]
    assert "escapeHtml(message)" in user_fn, (
        f"FAIL: {label} append_user_message does not escape"
    )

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
    ), f"FAIL: {label} appointment cards still use innerHTML with raw reasonName"

    # send_message must not interpolate raw patient/suggestion text into HTML.
    send_fn = dev[dev.find("function send_message") : dev.find("function send_message") + 12000]
    assert "append_user_message(message)" in send_fn, (
        f"FAIL: {label} send_message must use append_user_message (escaped)"
    )
    # Live user-bubble template must not still use raw ${message}.
    send_live = "\n".join(
        ln for ln in send_fn.splitlines() if not ln.lstrip().startswith("//")
    )
    assert re.search(r"\$\{message\}", send_live) is None, (
        f"FAIL: {label} send_message still interpolates raw ${{message}}"
    )
    assert "safeHttpUrl" in dev and "safeCssColor" in dev
    assert "function formatBotAnswerHtml" in dev
    # Admin avatar must not be interpolated raw in the send_message loader.
    assert "${chatBotAvatarPath}" not in send_live.split("success:")[0], (
        f"FAIL: {label} send_message loader still uses raw chatBotAvatarPath"
    )

    # Confirm / cancel / book cards must escape PM name/location/provider/reason.
    for needle, field_label in (
        ("${this.firstName}", "confirm/cancel/book firstName"),
        ("${this.lastName}", "confirm/cancel/book lastName"),
        ("${this.selectedAppointmentLocationCnl}", "confirm/cancel location"),
        ("${this.selectedAppointmentProviderCnl}", "confirm/cancel provider"),
        ("${this.selectedAppointmentReasonCnl}", "confirm/cancel reason"),
        ("${this.selectedLocationName}", "book location"),
        ("${this.selectedProviderName}", "book provider"),
        ("${this.selectedReasonName}", "book reason"),
    ):
        # Only fail on live (non-comment) interpolations.
        live_hits = [
            ln
            for ln in dev.splitlines()
            if needle in ln and not ln.lstrip().startswith("//")
        ]
        assert not live_hits, (
            f"FAIL: {label} raw {field_label} still in HTML: {live_hits[0].strip()}"
        )

    assert "escapeHtml(this.firstName)" in dev
    assert "escapeHtml(this.selectedAppointmentLocationCnl)" in dev
    assert "escapeHtml(this.selectedLocationName)" in dev
    assert "escapeHtml(allSlots[0]?.slotDuration" in dev or "escapeHtml(allSlots[0]?.slotDuration || 'N/A')" in dev
    assert "first_name = escapeHtml(first_name)" in dev
    assert "orderNumber = escapeHtml(orderNumber)" in dev
    assert "escapeHtml(name)" in dev[dev.find("locationDropdown") : dev.find("locationDropdown") + 2500] or (
        "const safeName = escapeHtml(name)" in dev
    )

    # Appearance colours must be validated before style / HTML attribute use.
    assert "safeCssColor(chatbotHeaderColour.value" in dev or "safeCssColor(headerColor" in dev, (
        f"FAIL: {label} does not validate header appearance colour"
    )
    assert "safeCssColor(userMessageBackColor.value" in dev, (
        f"FAIL: {label} handleFeedback / appearance must validate user message colour"
    )
    # Backend / LLM handoff and emergency text must be escaped before append.
    assert "escapeHtml(handoffmsg.message" in dev, (
        f"FAIL: {label} handoff message still appended raw"
    )
    assert re.search(
        r"append_bot_message\(\s*escapeHtml\(\s*msg\.message",
        dev,
    ) or "escapeHtml(msg.message" in dev, (
        f"FAIL: {label} emergency message still appended raw"
    )
    # Must not leave a live raw handoff append.
    live = "\n".join(
        ln for ln in dev.splitlines() if not ln.lstrip().startswith("//")
    )
    assert "append_bot_message(handoffmsg.message)" not in live, (
        f"FAIL: {label} still appends raw handoffmsg.message"
    )


for theme_name in ("dev.html", "dev_7_oct.html"):
    path = TEMPLATES / theme_name
    assert path.is_file(), f"FAIL: missing theme template {path}"
    theme = path.read_text(encoding="utf-8", errors="replace")
    _assert_theme_escapes(theme, theme_name)
    print(f"OK: {theme_name} escapes practice/backend strings before HTML insert")

# home_practice must allowlist theme templates — never render arbitrary defaultTheme.
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
assert "ALLOWED_CHATBOT_THEMES" in views, "FAIL: missing theme allow-list"
assert "resolve_chatbot_theme" in views, "FAIL: missing resolve_chatbot_theme"
hp = re.search(r"^def home_practice\(.*?\n(?=^def |\Z)", views, re.M | re.S)
assert hp, "FAIL: missing home_practice"
hp_body = "\n".join(
    ln for ln in hp.group(0).splitlines() if not ln.lstrip().startswith("#")
)
assert "resolve_chatbot_theme(file_name)" in hp_body, (
    "FAIL: home_practice still renders backend defaultTheme without allow-list"
)
print("OK: home_practice allow-lists chatbot theme templates")
