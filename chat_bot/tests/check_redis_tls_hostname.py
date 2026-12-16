"""Fails if Redis TLS omits hostname verification (MITM with any public cert)."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

rc = (ROOT / "redis_client.py").read_text(encoding="utf-8", errors="replace")
# Strip comments so a commented-out fix does not count.
active_rc = "\n".join(
    ln for ln in rc.splitlines() if not ln.lstrip().startswith("#")
)
assert "ssl_check_hostname=True" in active_rc or "ssl_check_hostname = True" in active_rc
assert "ssl_cert_reqs" in active_rc
assert "CERT_REQUIRED" in active_rc or '"required"' in active_rc or "'required'" in active_rc
assert "ssl=True" in active_rc.replace(" ", "")

settings = (
    ROOT.parents[0] / "healthcare_chatbot" / "settings.py"
).read_text(encoding="utf-8", errors="replace")

# Active CACHES block (first assignment), not the commented duplicate later.
caches_start = settings.find("CACHES = {")
assert caches_start != -1
# Prefer the live assignment that is not inside a comment run.
live = None
for marker in ("CACHES = {",):
    idx = 0
    while True:
        idx = settings.find(marker, idx)
        if idx == -1:
            break
        line_start = settings.rfind("\n", 0, idx) + 1
        if not settings[line_start:idx].lstrip().startswith("#"):
            live = idx
            break
        idx += len(marker)
assert live is not None
block = settings[live : live + 900]
assert "CONNECTION_POOL_KWARGS" in block
assert "ssl_check_hostname" in block
assert "True" in block[block.find("ssl_check_hostname") : block.find("ssl_check_hostname") + 40]
assert "ssl_cert_reqs" in block
assert "required" in block
# Bare OPTIONS SSL flag is ignored by django-redis — must not be the only TLS knob.
active_block = "\n".join(
    ln for ln in block.splitlines() if not ln.lstrip().startswith("#")
)
assert '"SSL": True' not in active_block and "'SSL': True" not in active_block

print("OK: Redis clients require TLS hostname verification")
