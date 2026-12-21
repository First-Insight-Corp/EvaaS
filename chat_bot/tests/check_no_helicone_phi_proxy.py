"""Fails if EVAA chat LLM clients still route PHI through Helicone's logging/cache proxy."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
llm = (ROOT / "Helper" / "llm_interface.py").read_text(encoding="utf-8", errors="replace")

# Only enforce on live (non-comment) lines.
active = "\n".join(
    line for line in llm.splitlines() if not line.lstrip().startswith("#")
)

assert "oai.helicone.ai" not in active, (
    "FAIL: LLM client still uses Helicone proxy base_url (PHI would be logged/cached)"
)
assert "hconeai.com" not in active, (
    "FAIL: LLM client still uses legacy Helicone host"
)
for needle in (
    "Helicone-Auth",
    "Helicone-Cache-Enabled",
    "Helicone-OpenAI-Api-Base",
    "Helicone-Property-",
    "Helicone-Session-",
    "Helicone-User-Id",
    "Helicone-Prompt-Id",
    "Helicone-Request-Id",
):
    assert needle not in active, f"FAIL: live Helicone header still present: {needle}"

# OpenAI / Azure clients must talk to the providers directly.
init = active[active.find("self.openaiclient = OpenAI") : active.find("self.azureclient = AzureOpenAI") + 450]
assert "self.openaiclient = OpenAI(" in init
assert "base_url=" not in init.split("self.azureclient")[0], (
    "FAIL: OpenAI client must not set a Helicone (or other) base_url for PHI chats"
)
assert "azure_endpoint=" in init or "azure_endpoint =" in init, (
    "FAIL: AzureOpenAI must use azure_endpoint directly, not Helicone base_url"
)
assert "oai.helicone.ai" not in init

# Cache-Control max-age used with Helicone's 30-day cache must not remain on live calls.
assert "max-age = 2592000" not in active and "max-age=2592000" not in active, (
    "FAIL: 30-day Helicone cache directive still set on LLM calls"
)

print("OK: chat LLM clients no longer route PHI through Helicone")
