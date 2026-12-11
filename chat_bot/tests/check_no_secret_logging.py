"""Fails if views.py still logs credentials, JWTs, or full chat context."""
from pathlib import Path
import re

src = (Path(__file__).resolve().parents[1] / "views.py").read_text(
    encoding="utf-8", errors="replace"
)
# Active (non-comment) lines only.
code = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))

patterns = [
    (r"JWT token string", "JWT print in get_visitor_id_from_request"),
    (r"Token fetched successfully:\s*\{token\}", "bearer print in get_practice_token"),
    (r"PRACTICES DICT", "credential cache dump"),
    (r"CRED:\s*\{cred\}", "raw credential dump"),
    (r"context in get info", "full chat context log"),
    (r"Got our history here", "full history print"),
    (r"chat_history_api\(\):\s*data sent is", "chat_history_api data/headers dump"),
    (r"print\(f?\"?token[=,\"]", "token stdout print"),
    (r"User Data:\s*\{user_data\}", "UserProfile PHI log"),
    (r"get_user_chat_history ----------------", "chat history PHI dump"),
    (r"get_patient_insurrance_details ----------------", "insurance PHI dump"),
    (r"Response data from get_appointments", "appointment PHI dump"),
]
fail = False
for pat, label in patterns:
    if re.search(pat, code):
        print(f"FAIL: {label}")
        fail = True
    else:
        print(f"OK: no {label}")

# Named finding targets must stay scrubbed.
for fn in ("get_welcomeform_token", "chat_history_api", "get_practice_token"):
    m = re.search(rf"def {fn}\(.*?\n(?=def |\Z)", code, re.S)
    body = m.group(0) if m else ""
    if not body:
        print(f"FAIL: missing {fn}")
        fail = True
        continue
    if re.search(r"practices_dictionary\}|\{dictv\}|\{headers\}|\{token\}|\{data\}", body):
        # Allow redis_get of the key name, but not f-string dumps of the values.
        if re.search(
            r"(api_logger|error_logger|print).{0,40}\{?(dictv|headers|token|data|practices_dictionary)\}?",
            body,
        ):
            print(f"FAIL: {fn} still dumps secrets/PHI")
            fail = True
            continue
    print(f"OK: {fn} scrubbed")

raise SystemExit(1 if fail else 0)
