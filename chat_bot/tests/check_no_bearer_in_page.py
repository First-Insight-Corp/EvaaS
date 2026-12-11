"""Fails if MaximEyes bearer is still exposed in chatbot page templates."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FAIL = False

for rel in ("templates/dev.html", "templates/dev_7_oct.html"):
    text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
    if 'id="token" value="{{token}}"' in text or "value=\"{{token}}\"" in text:
        print(f"FAIL: {rel} still embeds {{{{token}}}}")
        FAIL = True
    else:
        print(f"OK: {rel} does not embed {{{{token}}}}")

views = (ROOT / "chat_bot/views.py").read_text(encoding="utf-8", errors="replace")
# Active home_practice render must not pass token into the template context.
needle = 'return render(request, f"{file_name}", {'
idx = views.find(needle)
assert idx != -1, "home_practice render not found"
chunk = views[idx : idx + 800]
if '"token": token' in chunk or "'token': token" in chunk:
    print("FAIL: home_practice still passes token into template context")
    FAIL = True
else:
    print("OK: home_practice does not pass token into template context")

if "\"token\":token}" in views.replace(" ", "") and "Failed to get practice token" in views:
    # error JSON must not include the bearer
    if '"token":token}, status=500' in views.replace(" ", "") or '"token": token}, status=500' in views:
        print("FAIL: get_user_chat_history error response still leaks token")
        FAIL = True

raise SystemExit(1 if FAIL else 0)
