"""Fails if chatbot LLM paths still log raw model inputs/outputs (PHI)."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]

llm = (ROOT / "Helper" / "llm_interface.py").read_text(encoding="utf-8", errors="replace")
# Active (non-comment) lines in get_response must not dump answer/response bodies.
fn_start = llm.find("def get_response(")
fn_end = llm.find("\n    def temp_get_response_for_now_for_evaas", fn_start)
chunk = llm[fn_start:fn_end]
active = "\n".join(
    line for line in chunk.splitlines() if not line.lstrip().startswith("#")
)
assert "OpenaAI Response:" not in active
assert "OpenAI response :::" not in active
assert "Messages to LLM interface here" not in active
assert "print(f\"AI response" not in llm.split("def temp_get_response_for_now_for_evaas")[1][
    :1200
].replace("# Do not print ai_responses", "")

views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
# chatbot_view must not error_log the full get_information payload.
cv = views[views.find("def chatbot_view") : views.find("def chatbot_view") + 12000]
assert 'get_information: {response}' not in cv
assert 'print(f"Response data :::: {response}")' not in cv
assert 'print("at 3266' not in cv

gi = views[views.find("def get_information") : views.find("def get_information") + 3500]
assert "LLM response in function call" not in gi

# Leftover PHI stdout dumps cited after the earlier scrubbing commits.
active_views = "\n".join(
    line for line in views.splitlines() if not line.lstrip().startswith("#")
)
for needle in (
    "chat history updated from here",
    "Response of Get appearance",
    "User info part here",
    "response at 2210",
    'print("message",message)',
    'print("message", message)',
    "print(chatbot_settings_obj)",
    'print("chatbot_view here',
    "System_prompt ::::::::::::::::::::",
    "Symptoms List is here",
    "EmergencyResponse Here :::",
    "Exception from chat history API call",
    "Accessing tokens here in chatbot_view",
    'print("feedback",feedback)',
    'print("feedback", feedback)',
    "print(\"response :::::::::::::::::: \"",
    "print(e)",
    "Error at 2093",
    "Error is here ::",
    "history api calling :error is these",
):
    assert needle not in active_views, f"FAIL: views.py still prints PHI via {needle!r}"

# process_intent / final token paths must not error_log as if failures.
assert "Accessing tokens here in chatbot_view" not in active_views
pi = views[views.find("def process_intent") : views.find("def process_intent") + 2500]
assert "print(f'Error in {intent_key}" not in pi
assert "error is these" not in pi

print("OK: LLM paths no longer log raw model I/O / UserInfo to error logs")

