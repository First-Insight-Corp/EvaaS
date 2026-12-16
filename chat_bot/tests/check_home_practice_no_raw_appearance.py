"""Fails if home_practice leaks raw CB_GetApperance into the public page."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
# Active (non-comment) home_practice only.
m = re.search(r"^def home_practice\(.*?\n(?=^def |\Z)", views, re.M | re.S)
assert m, "missing home_practice"
body = "\n".join(
    line for line in m.group(0).splitlines() if not line.lstrip().startswith("#")
)

# Must not put the raw appearance dict in the template context (quoted key).
assert not re.search(
    r"""['"]chatbot_settings_obj['"]\s*:""",
    body,
), "FAIL: home_practice still passes chatbot_settings_obj to the template"
# Server-side extraction of theme fields is fine; secrets must not be rendered.
assert "systemPrompt" in body  # read from API into locals only
# Ensure render kwargs do not include systemPrompt / supportedFeatures wholesale.
render_m = re.search(r"return render\(request,\s*f?\"\{file_name\}\",\s*\{(.*?)\}\)", body, re.S)
assert render_m, "FAIL: could not find home_practice render() call"
render_ctx = render_m.group(1)
for needle in ("systemPrompt", "supportedFeatures", "chatbot_settings_obj", "system_prompt"):
    assert needle not in render_ctx, f"FAIL: render context still includes {needle}"
# Still extracts public theme fields individually.
assert "welcome_message" in body
assert "isInsuranceReqforApptBooking" in body

templates_root = ROOT.parent / "templates"
for name in ("dev.html", "dev_7_oct.html"):
    path = templates_root / name
    if not path.exists():
        continue
    html = path.read_text(encoding="utf-8", errors="replace")
    assert "chatbot_settings_obj" not in html, (
        f"FAIL: {name} still embeds chatbot_settings_obj in page source"
    )
    assert "systemPrompt" not in html, f"FAIL: {name} mentions systemPrompt"

print("OK: home_practice does not expose raw CB_GetApperance in page source")
