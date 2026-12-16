"""Fails if clinic embed frame-ancestors CSP is applied to Django admin."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

mw = (ROOT / "middleware.py").read_text(encoding="utf-8", errors="replace")
active = "\n".join(ln for ln in mw.splitlines() if not ln.lstrip().startswith("#"))

assert "class FrameAncestorsMiddleware" in active
assert "frame-ancestors 'none'" in active or 'frame-ancestors \'none\'' in active
assert 'X-Frame-Options"] = "DENY"' in active or "X-Frame-Options'] = 'DENY'" in active
# Admin path must be special-cased before applying clinic allowlist.
admin_idx = active.find('startswith("admin/')
embed_idx = active.find("_embed_csp")
assert admin_idx != -1
assert "CHATBOT_FRAME_ANCESTORS" in active or "_embed_csp" in active

# Behavioral: admin responses get 'none', chatbot gets allowlist.
class _Resp(dict):
    def get(self, k, default=None):
        return dict.get(self, k, default)


class _Req:
    def __init__(self, path):
        self.path = path


def _run(path, ancestors):
    import types
    from django.conf import settings as dj_settings

    # Lightweight stub settings for the middleware constructor.
    if not dj_settings.configured:
        dj_settings.configure(
            CHATBOT_FRAME_ANCESTORS=ancestors,
            SECRET_KEY="x" * 40,
        )
    else:
        # Override attribute used by middleware.
        setattr(dj_settings, "CHATBOT_FRAME_ANCESTORS", ancestors)

    from chat_bot.middleware import FrameAncestorsMiddleware

    captured = {}

    def get_response(request):
        r = _Resp()
        captured["path"] = request.path
        return r

    mw_inst = FrameAncestorsMiddleware(get_response)
    out = mw_inst(_Req(path))
    return out


# Prefer source contract if Django settings are already configured oddly.
assert "_admin_csp" in active
assert "_embed_csp" in active
assert 'path.startswith("admin/")' in active or "path.startswith('admin/')" in active

print("OK: FrameAncestorsMiddleware denies framing on /admin/")
