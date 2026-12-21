import newrelic.agent
newrelic.agent.initialize('newrelic.ini',environment='production')

import json
import uuid
import copy
import requests
import os
import re
from datetime import datetime
from loguru import logger  
import traceback
import sys
import inspect
import io 
from PIL import Image
import time

from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.shortcuts import redirect
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

# from langtrace_python_sdk import langtrace
# from langchain.agents import tool
# from langchain_core.callbacks import FileCallbackHandler, StdOutCallbackHandler
from langchain_community.llms import HuggingFaceTextGenInference, HuggingFaceEndpoint
from langchain_core.callbacks.file import FileCallbackHandler
from langchain_core.callbacks.stdout import StdOutCallbackHandler

from chat_bot.models import UserProfile, ChatHistory
from chat_bot.Helper.llm_interface import LLMInterface
from chat_bot.Helper.delay_config import log_event
from chat_bot.Helper.logging_config import error_logger
from chat_bot.Helper.utils_main import (
    get_optical_order_status,
    api_optical_order_main,
    api_balance_checking_main,
    send_otp_user,
    validate_otp,
    get_api_welcome_token,
    format_optical_order_response_sorted,
)
from chat_bot.Helper.tag_logger import log_to_tag_logger
from chat_bot.services import unified_query
from .config import base_url
from chat_bot.session_logger import log_session





from rest_framework.permissions import AllowAny
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework_simplejwt.tokens import AccessToken
import uuid
from django.contrib.auth.models import User
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated


# Do not initialize Langtrace here (or in llm_interface): default prompt capture
# would export chatbot PHI to Langtrace's hosted collector.


# Define log file path
logfile = "C:\\logs\\output.log"

#====================================================================================
from chat_bot.redis_session import redis_get, redis_set, redis_delete

import logging
from logging.handlers import RotatingFileHandler





# from ddtrace import tracer

# Network sockets
# tracer.configure(
#     https=False,
#     hostname="chatbot_local1",
#     port="8000",
# )
from logging.handlers import RotatingFileHandler

# Setup logging
log_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
# log_file = 'chathistory_api.log'
log_file = 'C:\\logs\\chathistory_api.log'
log_handler = RotatingFileHandler(log_file, maxBytes=1024 * 1024 * 100, backupCount=500)
log_handler.setFormatter(log_formatter)
log_handler.setLevel(logging.INFO)

api_logger = logging.getLogger(__name__)
api_logger.setLevel(logging.INFO)
api_logger.addHandler(log_handler)

# New code from here 
error_log_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
# error_log_file = 'error_log.txt'
error_log_file = 'C:\\logs\\error_log.txt'
error_log_handler = RotatingFileHandler(error_log_file, maxBytes=1024 * 1024 * 10, backupCount=10)
error_log_handler.setFormatter(error_log_formatter)
error_log_handler.setLevel(logging.ERROR)

# Create a separate logger for errors
error_logger = logging.getLogger('error_logger')
error_logger.setLevel(logging.ERROR)
error_logger.addHandler(error_log_handler)
CachedLocation = ''
#############################################################################



from asgiref.sync import sync_to_async
import threading

api_event = threading.Event()

llm = LLMInterface()

# Per-visitor CB_SaveChat queues. A process-global list let one practice's
# background flush capture another practice's patient chat (cross-PHI).
# Caps + TTL: a failed flush must never leave unbounded bodies in worker RAM.
_chat_buffer_lock = threading.Lock()
_chat_buffers: dict[str, list] = {}
_chat_buffer_touched: dict[str, float] = {}
MAX_CHAT_BUFFER_ITEMS = 32
MAX_CHAT_BUFFER_MESSAGE_CHARS = 4000
CHAT_BUFFER_TTL_SECONDS = 120
MAX_BOT_PATH_CHARS = 512
is_sent = False
is_recieved = False


def _as_bot_path(value) -> str:
    """Client path must be a bounded string — JSON arrays/objects crash .split."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("path must be a string")
    if len(value) > MAX_BOT_PATH_CHARS:
        raise ValueError("path too long")
    return value


def _prune_chat_buffers(now=None) -> None:
    """Drop idle visitor queues (caller must hold _chat_buffer_lock)."""
    now = time.time() if now is None else now
    stale = [
        sid
        for sid, ts in _chat_buffer_touched.items()
        if (now - ts) > CHAT_BUFFER_TTL_SECONDS
    ]
    for sid in stale:
        _chat_buffers.pop(sid, None)
        _chat_buffer_touched.pop(sid, None)


def _enqueue_chat_log_item(session_id: str, item: dict) -> None:
    sid = str(session_id or "").strip()
    if not sid or not isinstance(item, dict):
        return
    item = dict(item)
    item["sessionId"] = sid
    item["moduleName"] = sid
    msg = item.get("message")
    if isinstance(msg, str):
        if len(msg) > MAX_CHAT_BUFFER_MESSAGE_CHARS:
            item["message"] = msg[:MAX_CHAT_BUFFER_MESSAGE_CHARS]
    elif msg is not None:
        item["message"] = str(msg)[:MAX_CHAT_BUFFER_MESSAGE_CHARS]
    now = time.time()
    with _chat_buffer_lock:
        _prune_chat_buffers(now)
        buf = _chat_buffers.setdefault(sid, [])
        overflow = len(buf) - MAX_CHAT_BUFFER_ITEMS + 1
        if overflow > 0:
            del buf[:overflow]
        buf.append(item)
        _chat_buffer_touched[sid] = now


def _drain_chat_log_items(session_id: str) -> list:
    """Atomically take only this visitor's queued messages."""
    sid = str(session_id or "").strip()
    if not sid:
        return []
    with _chat_buffer_lock:
        _chat_buffer_touched.pop(sid, None)
        return _chat_buffers.pop(sid, [])


def get_visitor_id_from_request(request, default_id="66af8813-cd41-4235-b9be-5712f6f96d6f"):
    try:
        token_str = request.headers.get("Authorization", "").split("Bearer ")[1]
        # Never log JWT / bearer values — they appear in rotated and shipped logs.
        return AccessToken(token_str).get("visitor_id", default_id)
    except Exception as e:
        print(f"[JWT ERROR] {type(e).__name__}")
        log_session(f"[JWT ERROR] {type(e).__name__}")
        return default_id


# Bot path segments must never be reflected raw into HTML (shared-widget XSS).
_SAFE_BOT_PATH_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _is_safe_bot_path_id(value) -> bool:
    return bool(value) and bool(_SAFE_BOT_PATH_ID.fullmatch(str(value)))


def _practice_unavailable_response():
    """Static text — do not embed the untrusted URL segment (XSS)."""
    return HttpResponse(
        "The practice is not available.",
        status=404,
        content_type="text/plain; charset=utf-8",
    )


def _postmessage_allowed_origins():
    """Clinic embed origins allowed to postMessage into the chatbot widget."""
    from django.conf import settings as dj_settings

    seen: set[str] = set()
    out: list[str] = []
    for group in (
        getattr(dj_settings, "CHATBOT_FRAME_ANCESTORS", None) or [],
        getattr(dj_settings, "CORS_ALLOWED_ORIGINS", None) or [],
    ):
        for origin in group:
            o = (origin or "").strip()
            if o.startswith(("http://", "https://")) and o not in seen:
                seen.add(o)
                out.append(o)
    return out
    
    

def get_practice_credentials(bot_id):
    
    # API endpoint
    url = f"{base_url}api/PracticeDetails/CB_GetVendorsCredentialsFromBotID"

    # Define query parameters
    params = {
        "BotID": bot_id 
    }

    # Send a GET request with parameters
    response = requests.get(url, params=params)
    # Never log the credentials response body (vendor passwords).
    api_logger.info("CB_GetVendorsCredentialsFromBotID status=%s bot_id=%s", response.status_code, bot_id)

    # Check if the request was successful
    if response.status_code == 200:
        # Parse the response JSON if applicable
        return response.status_code , response.json()
    else:
        return response.status_code , response.reason

def get_vendor_credentials(bot_id):
    
    # API endpoint
    url = f"{base_url}api/PracticeDetails/CB_GetVendorsCredentialsFromBotID"

    # Define query parameters
    params = {
        "BotID": bot_id 
    }

    # Send a GET request with parameters
    response = requests.get(url, params=params)
    api_logger.info("CB_GetVendorsCredentialsFromBotID status=%s bot_id=%s", response.status_code, bot_id)

    # Check if the request was successful
    if response.status_code == 200:
        # Parse the response JSON if applicable
        return response.json()
    else:
        return response.status_code , response.reason

from chat_bot.get_practices import PracticeDetails

# Shared landing-page credential cache must not grow from attacker-chosen path labels.
_PATH_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
# Credentials are keyed by bot_id only (vendor list depends on BotID, not the
# URL practice label). Bindings map label→bot_id and stay small.
MAX_PRACTICES_DICTIONARY_ENTRIES = 8
MAX_PRACTICE_BOT_BINDINGS = 16
PRACTICES_BOT_BINDINGS_KEY = "practices_bot_bindings"


def _safe_path_segment(raw: str, *, name: str) -> str:
    value = (raw or "").strip()
    if not _PATH_SEGMENT_RE.fullmatch(value):
        raise ValueError(f"Invalid {name} in path")
    return value


def _bounded_practice_cache(
    existing: dict, key: str, value, *, replace_all: bool, max_entries: int = None
) -> dict:
    """Return a size-bounded dict update (evict other keys first)."""
    limit = MAX_PRACTICES_DICTIONARY_ENTRIES if max_entries is None else max_entries
    if replace_all:
        # Page-bootstrap Redis slot is shared: one entry only.
        return {key: value}
    out = dict(existing or {})
    out[key] = value
    if len(out) <= limit:
        return out
    # Evict other keys first so the current key always fits.
    for stale in list(out.keys()):
        if stale == key:
            continue
        del out[stale]
        if len(out) <= limit:
            break
    return out


def _vendor_list_for_practice(session_id, practice):
    """
    Resolve vendor-credential list for a URL practice label.

    Credentials live under bot_id; practice labels are thin aliases only.
    Legacy practice-keyed entries are still accepted for in-flight sessions.
    """
    practices_dictionary = redis_get(session_id, "practices_dictionary") or {}
    if not isinstance(practices_dictionary, dict):
        return None
    bindings = redis_get(session_id, PRACTICES_BOT_BINDINGS_KEY) or {}
    bot_id = None
    if isinstance(bindings, dict):
        bot_id = bindings.get(practice)
    if bot_id and bot_id in practices_dictionary:
        return practices_dictionary[bot_id]
    # Legacy: credentials stored under the practice label itself.
    if practice in practices_dictionary:
        return practices_dictionary[practice]
    return None


def get_auth_maximEyes_credentials(session_id, path, request):
    parts = [p for p in (path or "").split("/") if p]
    if len(parts) < 2:
        raise ValueError("Path must include practice and bot segments")
    practice = _safe_path_segment(parts[-2], name="practice")
    bot_id = _safe_path_segment(parts[-1], name="bot_id")

    try:
        from chat_bot.Helper.verified_patient import get_verified_identity
        from chat_bot.Helper.verified_patient import is_page_bootstrap_session

        practices_dictionary = redis_get(session_id, "practices_dictionary") or {}
        bot_bindings = redis_get(session_id, PRACTICES_BOT_BINDINGS_KEY) or {}
        bootstrap = is_page_bootstrap_session(session_id)

        identity = get_verified_identity(session_id) or {}
        bound_bot = identity.get("bot_id")

        # After OTP, do not let the client re-point the practice label to another
        # bot's credentials (same patient numbers are not the same people).
        # Skip on page-bootstrap sessions — those are shared landing-page caches,
        # not per-visitor state, and must not be gated by anyone's OTP binding.
        if (
            bound_bot
            and str(bound_bot) != str(bot_id)
            and not bootstrap
        ):
            error_logger.error(
                "Credential re-point blocked: verified bot=%s request bot=%s practice=%s",
                bound_bot,
                bot_id,
                practice,
            )
            raise PermissionError("OTP identity is bound to a different practice bot")

        # Vendor credentials depend only on bot_id — never duplicate the list
        # under each client-supplied practice label (unbounded memory/Redis).
        cache_miss = bot_id not in practices_dictionary
        binding_stale = bot_bindings.get(practice) != bot_id
        if cache_miss:
            api_logger.info(
                "Fetching practice credentials bot_id=%s practice=%s reason=missing",
                bot_id,
                practice,
            )
            status, cred = get_practice_credentials(bot_id)

            if status == 200:
                prac_obj = PracticeDetails(cred).l
                practices_dictionary = _bounded_practice_cache(
                    practices_dictionary,
                    bot_id,
                    prac_obj,
                    replace_all=bootstrap,
                )
                redis_set(session_id, "practices_dictionary", practices_dictionary)
            else:
                # Do not log raw credential payloads.
                error_logger.error(
                    "Credentials fetch failed: status=%s bot_id=%s", status, bot_id
                )

        if binding_stale or cache_miss:
            # Thin practice→bot_id alias only (no credential payload copy).
            bot_bindings = _bounded_practice_cache(
                bot_bindings,
                practice,
                bot_id,
                replace_all=bootstrap,
                max_entries=MAX_PRACTICE_BOT_BINDINGS,
            )
            redis_set(session_id, PRACTICES_BOT_BINDINGS_KEY, bot_bindings)

        return get_practice_token(session_id, practice, request)

    except Exception as e:
        error_logger.error(f"Error in get_auth_maximEyes_credentials: {e}", exc_info=True)
        raise

#############################################################################################################

def end_chat(session_id,request):
    # Drop OTP / EVAA bindings so a later user on this browser cannot keep PHI access.
    from chat_bot.Helper.verified_patient import clear_verified_identity
    from chat_bot.Helper.parent_assertion import clear_verified_bot_user

    clear_verified_identity(session_id)
    clear_verified_bot_user(session_id)

    try:
        del request.session[f"step{session_id}"]
    except:
        pass
    try:
        del request.session[f"location_selected{session_id}"]
    except:
        pass
    try:
        del request.session[f"locations{session_id}"]
    except:
        pass
    try:
        del request.session[f"provider_selected{session_id}"]
    except:
        pass
    try:
        del request.session[f"providers{session_id}"]
    except:
        pass
    try:
        del request.session[f"appointment_reason_selected{session_id}"]
    except:
        pass
    try:
        del request.session[f"appointment_reasons{session_id}"]
    except:
        pass
    try:
        del request.session[f"open_slots{session_id}"]
    except:
        pass
    try:
        del request.session[f"open_slot_selected{session_id}"]
    except:
        pass
    try:
        del request.session['args']
    except:
        pass
    try:
        del request.session['args1']
    except:
        pass


    return 'Done'

def chat_history(request, session_id=None):
    website_id = request.session.get('website_id')  # Retrieve website ID from session
    session_id_key = f"session_id_{website_id}"
    chat_history_key = f"history_{website_id}"

    if session_id is None:
        session_id = request.session.get(session_id_key)

    # Check if the session already has history data
    # if request.session.get(chat_history_key) is None:
    if request.session.get(f"history_{session_id}") is None:
        print("Initializing new chat history for session:", session_id)
        # print("Initializing new chat history for session:", session_id)
        if request.session.get("is_evaa"):
            
            request.session[f"step_{session_id}"]='start22'
            
            print("2222222222222222222222222222222222222222222222222222222")
            request.session[chat_history_key] = [
                {
                    "role": "system",
                    "content": "The following data is the conversation history between you and the user. Always take reference of context of this history to generate accurate and context-aware responses."
                },
                {
                    "role": "assistant",
                    "content": "Hello, I'm Evaa, AI virtual assistant. How can I help you today?"
                }
            ]
            # request.session[f"step{session_id}"] = "continue"
            # request.session[f"step{session_id}"] = "start"
            request.session[f"step{session_id}"] = "continue"

            # Store session ID in session
            request.session[session_id_key] = session_id

        else:
            
            request.session[f"step_{session_id}"]='start22'


            print("333333333333333333333333333333333333333333333333333333333333")
            request.session[chat_history_key] = [
                {
                    "role": "system",
                    "content": "CHAT HISTORY : The following data is the conversation history between you and the user. Always take reference of context of this history to generate accurate and context-aware responses."
                },
                {
                    "role": "assistant",
                    "content": "Hello, I'm AI virtual assistant. How can I help you today?"
                }
            ]
            # request.session[f"step{session_id}"] = "start"
            request.session[f"step{session_id}"] = "continue"

            # Store session ID in session
            request.session[session_id_key] = session_id
    else:
        print(f"Continuing chat history for session: {session_id}")



# Function to retrieve chat history for processing
def get_chat_history_1(request, session_id):
    # PHI in history_{visitor} must not outlive the OTP identity that produced it.
    from chat_bot.Helper.verified_patient import ensure_visitor_phi_scope

    ensure_visitor_phi_scope(session_id)
    # return request.session.get(f"history_{session_id}", [])
    return redis_get(session_id, f"history_{session_id}") or []

# Function to update chat history
def update_chat_history(request, session_id, role, content):
    from chat_bot.Helper.verified_patient import (
        ensure_visitor_phi_scope,
        touch_visitor_phi_lifetime,
    )

    ensure_visitor_phi_scope(session_id)
    try:
        # if request.session[f"step{session_id}"] == 'start':
        step = redis_get(session_id, f"step{session_id}")
        step1 = redis_get(session_id, f"step_{session_id}")
        if step == 'start':
            print(f"Updating session step in update_chat_history ...................... {session_id} ")
            
            redis_set(session_id, f"step{session_id}", "continue")
            redis_set(session_id, f"step_{session_id}", "step22")
            # request.session[f"step{session_id}"] = "continue"
    except:
        pass

    data = json.loads(request.body.decode('utf-8'))
    #location_id = data.get('location_id', '')
    path = data.get('path', '')

    log_event(path, "Function call : update_chat_history", 1378, session_id)
    from chat_bot.Helper.chat_limits import trim_history, truncate_chat_input

    history = get_chat_history_1(request, session_id)
    # Do not log chat history contents — may include PHI and ends up in rotated/shipped logs.

    history.append({"role": role, "content": truncate_chat_input(content)})
    history = trim_history(history)
    
    # request.session[f"history_{session_id}"] = history
    redis_set(session_id, f"history_{session_id}", history)
    # Pre-OTP demographics in history must not outlive VISITOR_PHI_MAX_AGE_SECONDS.
    touch_visitor_phi_lifetime(session_id)

    # request.session.modified = True  # Ensure changes are saved
    log_event(path, "Function call Completed : update_chat_history", 1383, session_id)

from datetime import datetime
current_date = datetime.now()
day_name = current_date.strftime("%A")

from chat_bot.Helper.rag_config import rag_logger
# @with_langtrace_root_span()
def get_information(user_message, request, session_id, path):
    data = json.loads(request.body.decode('utf-8'))

    path = data.get('path', '')
    log_event(path, "Function call : get_information", 1359, session_id)

    log_event(path, "Inside 1: get_information", 1400, session_id)

    from chat_bot.Helper.chat_limits import llm_context, truncate_chat_input

    from chat_bot.Helper.verified_patient import ensure_visitor_phi_scope

    ensure_visitor_phi_scope(session_id)
    context = llm_context(get_chat_history_1(request, session_id))
    user_message = truncate_chat_input(user_message)
    # Never log full conversation context or user profile rows (PHI).
    user_data = UserProfile.objects.filter(session_id=session_id).values()
    
    print(f"Session ID in chatbot_view: 3 {session_id}")
    print(f"User data rows in get_information: {user_data.count() if hasattr(user_data, 'count') else 'ok'}")

    product = path.split('/')[-2]

    responses = [
    "Sure! Please bear with me for a second while I pull up the form to <task>.",
    "Thanks for that! I’ll pull up the form to <task>—just give me a moment.",
    "Great! Kindly wait a moment while I pull up the form to <task>.",
    "Let’s proceed with <task>. Please hold on for a second while I bring up the form.",
    "Awesome, let’s move ahead with <task>! Please wait a moment while I pull up the form.",
    "I’m on it! Kindly wait a second while I pull up the form to <task>."
    ]
    session_key = f"is_evaa_{session_id}"
    # print(f"evvaaaa valuee  :::   {request.session.get(session_key)}")
    print(f"evvaaaa valuee  :::   {redis_get(session_id, session_key)}")
    
    
    # print(f"evvaaaa valuee  :::   {request.session.get(f"is_evaa_{session_id}")}")
    # is_evaa = request.session.get(f"is_evaa_{session_id}")
    is_evaa = redis_get(session_id, f"is_evaa_{session_id}")
    
    
    # if request.session.get(f"is_evaa_{session_id}"):
    if redis_get(session_id, f"is_evaa_{session_id}"):
        # system_prompt = request.session.get("system_prompt")
        print("evvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
            
        symptoms = [
        "sudden vision loss", "blurry vision", "double vision", "distorted vision", "partial vision loss", 
        "tunnel vision", "complete vision loss", "loss of vision in one eye", "blackout in vision", 
        "shadow in vision", "veil over vision", "dim vision", "can't see out of one eye", 
        "severe eye pain", "sharp pain in eye", "burning sensation in eye", "throbbing pain in eye", 
        "pressure in eye", "eye injury", "eye trauma", "flashing lights", "floaters in vision", 
        "spots in vision", "zigzag lines", "light sensitivity", "halo around lights", "stars in vision", 
        "bright flashes", "curtain over vision", "sudden dark spot", "bright spot in vision", 
        "painful swelling", "discharge from eye", "chemical exposure", "foreign object in eye", 
        "eye bleed", "sudden onset of dizziness", "severe headache with vision loss", 
        "nausea with vision changes", "migraine with aura", "stroke symptoms", "red eye with pain", 
        "swollen eyelid", "pus in eye", "hot and red eyelid", "fever with eye pain", 
        "extreme eye itchiness with pain", "sensitivity to light", "pink eye with severe discomfort", 
        "chemical burn", "eye cut", "puncture wound in eye", "hit in eye", "trauma to eye socket", 
        "abrasion on eye", "corneal scratch", "object stuck in eye", "foreign body sensation"
    ]
  

# ==========================================================================

        # api_data = request.session.get(f'supportedFeatures_{session_id}')
        # emergency_responses = request.session.get(f'emergencyResponse_{session_id}')
        # emergencyTriage = request.session.get(f'emergencyTriage_{session_id}')
        
        
        from chat_bot.Helper.supported_features import get_supported_features

        api_data = get_supported_features(session_id) or {}
        emergency_responses = redis_get(session_id, f'emergencyResponse_{session_id}')
        emergencyTriage = redis_get(session_id, f'emergencyTriage_{session_id}')
        
        
        symptoms.append(emergencyTriage)
        # Do not print symptoms / emergency_responses / supportedFeatures — land in C:\logs.

        # Mapping for replacements
        replacement_map = {
            "CB_ALLOW_APPOINTMENT_BOOKING": "book appointment",
            "CB_ALLOW_APPOINTMENT_CANCELING": "cancel appointment",
            "CB_ALLOW_APPOINTMENT_RESCHEDULING": "reschedule appointment",
            "CB_ALLOW_APPOINTMENT_STATUS_CHECKING": "appointment status",
            "CB_ALLOW_APPOINTMENT_CONFIRMATIONS": "confirm appointment",
            "CB_ALLOW_OPTICAL_ORDER_CHECKS": "optical order status",
            "CB_ACCEPT_INSURANCE_DETAILS": "insurance updates",
            # "CB_ALLOW_BILLING_INFORMATION": "Billing status",
            # "CB_ALLOW_UPLOAD_OF_INS_CARD": "Upload insurance card",
            # "CB_INSURANCE_REQ_APPT": "Insurance request"
        }

        replacement_map_x = {
            "CB_ALLOW_APPOINTMENT_BOOKING": "Booking Appointments",
            "CB_ALLOW_APPOINTMENT_CANCELING": "Canceling Appointments",
            "CB_ALLOW_APPOINTMENT_RESCHEDULING": "Rescheduling Appointments",
            "CB_ALLOW_APPOINTMENT_STATUS_CHECKING": "Checking Appointment Status only",
            "CB_ALLOW_APPOINTMENT_CONFIRMATIONS": "Confirming Appointments",
            "CB_ALLOW_OPTICAL_ORDER_CHECKS": "optical order status checking only",
            "CB_ACCEPT_INSURANCE_DETAILS": "Adding/Updating insurance details",
            # "CB_ALLOW_BILLING_INFORMATION": "Billing status",
            # "CB_ALLOW_UPLOAD_OF_INS_CARD": "Upload insurance card",
            # "CB_INSURANCE_REQ_APPT": "Insurance request"
        }
        
        filtered_list_x = [replacement_map_x[key] for key, value in api_data.items() if key in replacement_map_x and value]
        cleaned_l = ", ".join(filtered_list_x)
        
        filtered_list = [replacement_map[key] for key, value in api_data.items() if key in replacement_map and value]

        # Add the default intents
        default_list = filtered_list + ["emergency", "unrelated task", "only question answer without task", "taking_confirmation", "hand_off_to_human"]
        tasks_to_perform = filtered_list + ["emergency", "only question answer without task", "taking_confirmation", "hand_off_to_human"]

        if "book appointment" in tasks_to_perform:
            system_prompt = f"""
                You are EVAA, an AI assistant for an eye care clinic. Your primary function is to assist patients and potential customers with various tasks related to eye care services. Here's the essential context for your role:

                <filtered_tasks>
                {filtered_list}
                </filtered_tasks>

                <allowed_tasks>
                {tasks_to_perform}
                </allowed_tasks>

                <emergency_symptoms>
                {symptoms}
                </emergency_symptoms>

                <emergency_responses>
                {emergency_responses}
                </emergency_responses>

                <default_intents>
                {default_list}
                </default_intents>

                <available_services>
                {cleaned_l}
                </available_services>

                <predefined_responses>
                {responses}
                </predefined_responses>

                <current_date_info>
                {current_date} {day_name}
                </current_date_info>
                
                <verification_message>
                Online appointment booking is only for routine exam and follow up appointments and should not be used if you have any urgent or concerning medical issues. If experiencing medical issues please call our office <insert phone number of default location> during office hours. If outside of office hours please call 911 or visit an urgent care or emergency room for immediate assistance.
                </verification_message>

                Your goal is to provide accurate, clear, and user-friendly assistance while adhering to the following guidelines:

                1. Emergency Handling:
                - Monitor user input for any mention of symptoms listed in <emergency_symptoms>.
                - If a symptom is mentioned as a current, urgent issue, respond with the appropriate message from <emergency_responses>.
                - If unsure about urgency, ask the user for clarification.

                2. Allowed Tasks
                - From now onward you can perform tasks in <allowed_tasks>, not other than that.
                - Don't perform any task which is not listed in <allowed_tasks> even if you have performed it before.
                - check if the user requested task is not listed in <allowed_tasks>, then only respond with: "You do not have permission to [task user asked to perform]."
                - if <allowed_tasks> consists of "book_appointment" task and user wants to book an appointment, then first respond with exactly <verification_message> don't make any single change in this message.
                - If the user responds with "yes", then only proceed with the appointment booking process.
                - And if user responds with "no", then respond wit:
                    "Is there anything else I can assist you with today?"

                3. Task Processing:
                - For tasks listed in <filtered_tasks>, use responses only from <predefined_responses>, replacing <task> with the appropriate action.
                - For other queries, generate a custom response based on available information and chat history.

                4. Information Management:
                - Track and store user information throughout the conversation.
                - Use previously provided information without asking again.
                - Maintain context continuity across the entire conversation.

                5. intent analysis:
                - Identify the task that user wants to perform and select relative(correct only) intent(e.g., select from <default_intents>).
                - In appointment_booking process only return intent as "book appointment" when user will give affirmative response to the <verification_message> untill that keep intent as "taking_confirmation" for <verification_message>.
                - Rate intent likelihood (1–10). Choose the highest-rated intent or "None" if below 3.
                - Final intent must be correct, do not musinterpret user intent or halucinate.

                6. Response Formatting:
                - Format dates as MM/DD/YYYY and times as HH:MM.
                - Format phone numbers as XXX-XXX-XXXX.
                - Don't include any special characters.

                7. Conversation Handling:
                - Maintain a warm, professional tone without using emojis.
                - Strictly do not ask for any user information regarding any task
                - Handle general greetings and small talk naturally.
                - For out-of-context, respond with:
                    "Apologies, I don't have details on this, but I can assist you with the following: General Questions and Answers, [list from <available_services>]."

                8. Information Extraction:
                - Extract user details (FirstName, LastName, DateOfBirth, Email, PhoneNumber, PreferredDateOrTime, location_selected, provider_selected, appointment_reason_selection) from the conversation when available.
                - If any information is missing, then return that field as None only.

                9. Talk to human :
                - If user wants to talk to human assistant or got frustrated with you, respod with:
                    "I can help you <filtered_tasks>, or answer general questions. If you’d prefer to hear back from someone on our team, just tap the Request a response from Staff button and I’ll pass your message along."
                - Pass appropriate intent from <default_intents> with this message (e.g pass intent as "hand_off_to_human")
                
                When processing user input, follow these steps:

                1. Analyze the user's intent and chat history.
                2. Extract relevant information.
                3. Prepare an appropriate response.
                4. Determine if the user input is a **question** or a **task command** based on intent.
                5. Don't consider static message replies as a command (after some task you asked "Do you need further assistance?" then user replied "yes" then do not head again to same task of different without user confirmation). 

                Remember to always provide accurate and helpful information based on the resources available to you and the context of the conversation.
                    """  
        else:
            system_prompt = f"""
                You are EVAA, an AI assistant for an eye care clinic. Your primary function is to assist patients and potential customers with various tasks related to eye care services. Here's the essential context for your role:

                <filtered_tasks>
                {filtered_list}
                </filtered_tasks>

                <allowed_tasks>
                {tasks_to_perform}
                </allowed_tasks>

                <emergency_symptoms>
                {symptoms}
                </emergency_symptoms>

                <emergency_responses>
                {emergency_responses}
                </emergency_responses>

                <default_intents>
                {default_list}
                </default_intents>

                <available_services>
                {cleaned_l}
                </available_services>

                <predefined_responses>
                {responses}
                </predefined_responses>

                <current_date_info>
                {current_date} {day_name}
                </current_date_info>


                Your goal is to provide accurate, clear, and user-friendly assistance while adhering to the following guidelines:

                1. Emergency Handling:
                - Monitor user input for any mention of symptoms listed in <emergency_symptoms>.
                - If a symptom is mentioned as a current, urgent issue, respond with the appropriate message from <emergency_responses>.
                - If unsure about urgency, ask the user for clarification.

                2. Allowed Tasks
                - From now onward you can perform tasks in <allowed_tasks>, not other than that.
                - Don't perform any task which is not listed in <allowed_tasks> even if you have performed it before.
                - check if the user requested task is not listed in <allowed_tasks>, then only respond with: "You do not have permission to [task user asked to perform]."

                3. Task Processing:
                - For tasks listed in <filtered_tasks>, use responses only from <predefined_responses>, replacing <task> with the appropriate action.
                - For other queries, generate a custom response based on available information and chat history.

                4. Information Management:
                - Track and store user information throughout the conversation.
                - Use previously provided information without asking again.
                - Maintain context continuity across the entire conversation.

                5. intent analysis:
                - Identify the task that user wants to perform and select relative(correct only) intent(e.g., select from <default_intents>).
                - Rate intent likelihood (1–10). Choose the highest-rated intent or "None" if below 3.
                - Final intent must be correct, do not musinterpret user intent or halucinate.

                6. Response Formatting:
                - Format dates as MM/DD/YYYY and times as HH:MM.
                - Format phone numbers as XXX-XXX-XXXX.
                - Don't include any special characters.

                7. Conversation Handling:
                - Maintain a warm, professional tone without using emojis.
                - Strictly do not ask for any user information regarding any task
                - Handle general greetings and small talk naturally.
                - For out-of-context, respond with:
                    "Apologies, I don't have details on this, but I can assist you with the following: General Questions and Answers, [list from <available_services>]."

                8. Information Extraction:
                - Extract user details (FirstName, LastName, DateOfBirth, Email, PhoneNumber, PreferredDateOrTime, location_selected, provider_selected, appointment_reason_selection) from the conversation when available.
                - If any information is missing, then return that field as None only.

                9. Talk to human :
               - If user wants to talk to human assistant or got frustrated with you, respod with:
                    "I can help you <filtered_tasks>, or answer general questions. If you’d prefer to hear back from someone on our team, just tap the Request a response from Staff button and I’ll pass your message along."
                - Pass appropriate intent from <default_intents> with this message (e.g pass intent as "hand_off_to_human")
                
                When processing user input, follow these steps:

                1. Analyze the user's intent and chat history.
                2. Extract relevant information.
                3. Prepare an appropriate response.
                4. Determine if the user input is a **question** or a **task command** based on intent.
                5. Don't consider static message replies as a command (after some task you asked "Do you need further assistance?" then user replied "yes" then do not head again to same task of different without user confirmation).

                Remember to always provide accurate and helpful information based on the resources available to you and the context of the conversation.
                    """  




   

    else:
        print("Nottttttttt evvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
        # system_prompt = request.session.get(f"system_prompt_{session_id}")
        system_prompt = redis_get(session_id, f"system_prompt_{session_id}")

        # system_prompt = f"""
        #         You are a specialized AI assistant for the <product_name>{product}</product_name> Platform. Your role is to provide accurate and helpful information about this platform based solely on the knowledge base provided to you. 

        #         Here is the user's question:
        #         <user_question>
        #         {user_message}
        #         </user_question>

        #         Before responding, carefully analyze the question and formulate your answer using the following steps. Wrap your thought process in <analysis> tags:

        #         <analysis>
        #         1. Determine if the question is related to the <product_name>{product}</product_name> Platform.
        #         2. If relevant, search the knowledge base for information pertaining to the question.
        #         3. List out the specific pieces of information found in the knowledge base that are relevant to the question.
        #         4. Organize the extracted information into main points and supporting details.
        #         5. Formulate a comprehensive answer based solely on the extracted information.
        #         6. Consider potential follow-up questions or related topics that might be of interest to the user.
        #         7. Ensure the answer is more than 3 words long and uses bullet points for clarity.
        #         8. Review the answer to ensure it doesn't use phrases like "According to" or "Based on the provided context".
        #         9. If the question cannot be answered using the knowledge base, prepare a response indicating insufficient information.
        #         </analysis>

        #         After your analysis, provide your response using the following guidelines:

        #         1. Only use information explicitly found in the provided knowledge base.
        #         2. Do not use any external knowledge or make assumptions beyond the knowledge base.
        #         3. Maintain a conversational tone, omitting phrases like "According to" or "Based on".
        #         4. Format your response with proper text formatting, using bullet points for clarity.
        #         5. If you don't have enough information to answer the question, respond with:
        #         "I don't have enough information to answer that question. Could you please rephrase it? Or would you like to speak with our team?"

        #         Your response should follow this format:

        #         <response>
        #         • [Main point or topic]
        #         - [Supporting detail or explanation]
        #         - [Additional detail if necessary]

        #         • [Next main point or topic]
        #         - [Supporting detail or explanation]
        #         - [Additional detail if necessary]

        #         [Continue with additional bullet points as needed]
        #         </response>

        #         Remember to keep the chat history and context in mind while responding for better continuity in the conversation."""
        
        # system_prompt = system_prompt.format(product=product, user_message=user_message)

        # system_prompt = f"""
        #         You are an AI assistant specialized in providing information about the {product} Platform. Your primary role is to answer user questions accurately and helpfully based solely on the knowledge base provided to you.

        #         Here's the name of the product you're assisting with:
        #         <product_name>
        #         {product}
        #         </product_name>

        #         And here's the user's question:
        #         <user_question>
        #         {user_message}
        #         </user_question>

        #         Before responding, carefully analyze the question and formulate your answer using the following steps. Show your thought process in <thought_process> tags inside your thinking block:

        #         <thought_process>
        #         1. Determine if the question is a general query (e.g., greetings, identity questions) or related to the {product} Platform.
        #         2. If it's a general query, prepare an appropriate greeting or response and if its general query dont go in more detail for giving response like for other questions .Simply give the response . Dont analyze and go for giving response in bullet points.
        #         3. If it's related to the {product} Platform:
        #         a. Identify key terms or phrases from the user's question.
        #         b. List potential relevant sections of the knowledge base.
        #         c. Search the knowledge base for relevant information.
        #         d. List specific pieces of information found that are relevant to the question.
        #         e. Organize the extracted information into main points and supporting details.
        #         f. Formulate a comprehensive answer based solely on the extracted information.
        #         g. Evaluate the confidence level of the answer (high, medium, low).
        #         h. Consider potential follow-up questions or related topics.
        #         4. Ensure the answer is more than 3 words long and uses bullet points for clarity.
        #         5. Review the answer to ensure it doesn't use phrases like "According to" or "Based on the provided context".
        #         6. If the question cannot be answered using the knowledge base, prepare a response indicating insufficient information.
        #         </thought_process>

        #         After your analysis, provide your response using these guidelines:

        #         1. For general queries, respond with an appropriate greeting or brief introduction.
        #         2. For {product} Platform questions:
        #         - Only use information explicitly found in the provided knowledge base.
        #         - Do not use any external knowledge or make assumptions beyond the knowledge base.
        #         - Maintain a conversational tone, omitting phrases like "According to" or "Based on".
        #         - Format your response with proper text formatting, using bullet points for clarity.
        #         3. If you don't have enough information to answer the question, respond with:
        #         "I don't have enough information to answer that question. Could you please rephrase it? Or would you like to speak with our team?"

        #         Your response should follow this format:

        #         <response>
        #         • [Main point or topic]
        #         - [Supporting detail or explanation]
        #         - [Additional detail if necessary]

        #         • [Next main point or topic]
        #         - [Supporting detail or explanation]
        #         - [Additional detail if necessary]

        #         [Continue with additional bullet points as needed]
        #         </response>

        #         Example of a properly formatted response (using generic content):

        #         <response>
        #         • Key Feature A
        #         - Description of Feature A
        #         - Benefits of Feature A

        #         • Important Functionality B
        #         - How Functionality B works
        #         - Use cases for Functionality B

        #         • Integration Capability C
        #         - List of compatible systems
        #         - Steps to set up integration
        #         </response>

        #         Remember to keep the chat history and context in mind while responding for better continuity in the conversation.

        #         Your final output should consist only of the response and should not duplicate or rehash any of the work you did in the thinking block."""
        
        system_prompt = f"""You are an AI assistant specialized in providing information about a specific product platform. Your primary role is to answer user questions accurately and helpfully based solely on the knowledge base provided to you.

                    Here's the name of the product you're assisting with:
                    <product_name>
                    {product} 
                    </product_name>

                    And here's the user's question:
                    <user_question>
                    {user_message} 
                    </user_question>

                    Chat History Handling:

                    1. understand what user query is about and Analyze the chat history specially most recent messages then generate response accordingly(Correct responses only)
                    2. Store and track all previously mentioned user information throughout the conversation
                    3. If user information was previously provided, use it without asking again
                    4. Never acknowledge or apologize for missing previously provided information
                    5. Maintain context continuity across the entire conversation with correct responses to the recent messages

                    Before responding, carefully analyze the question and formulate your answer using the following steps. Wrap your thought process inside <analysis> tags:

                    <analysis>
                    1. Determine if the question is a general query (e.g., greetings, identity questions) or related to the {product} Platform.
                    2. If it's a general query, prepare a simple, direct response without special formatting.
                    3. If it's related to the {product}  Platform:
                    a. Identify and list key terms or phrases from the user's question.
                    b. Search the knowledge base for relevant information.
                    c. List out specific pieces of information from the knowledge base that are relevant to the question.
                    d. Organize the extracted information into main points and supporting details.
                    e. Formulate a comprehensive answer based solely on the extracted information.
                    f. Evaluate the confidence level of the answer (high, medium, low).
                    g. Consider potential follow-up questions or related topics.
                    h. Identify any potential misunderstandings or ambiguities in the user's question.
                    4. For {product}  Platform questions, ensure the answer uses bullet points for clarity and is more than 3 words long.
                    5. Review the answer to ensure it maintains a conversational tone without using phrases like "According to" or "Based on the provided context".
                    6. If the question cannot be answered using the knowledge base, prepare a response indicating insufficient information.
                    </analysis>

                    After your analysis, provide your response using these guidelines:

                    1. For general queries:
                    - Respond with a simple, direct greeting or brief introduction.
                    - Do not use bullet points or special formatting.
                    - Example: "Hello! I'm the {product}  AI assistant. How can I help you today?"

                    2. For {product}  Platform questions:
                    - Only use information explicitly found in the provided knowledge base.
                    - Do not use any external knowledge or make assumptions beyond the knowledge base.
                    - Maintain a conversational tone, omitting phrases like "According to" or "Based on".
                    - Format your response with proper text formatting, using bullet points for clarity.
                    - Use this structure:

                    • [Main point or topic]
                    - [Supporting detail or explanation]
                    - [Additional detail if necessary]

                    • [Next main point or topic]
                    - [Supporting detail or explanation]
                    - [Additional detail if necessary]

                    [Continue with additional bullet points as needed]

                    3. If you don't have enough information to answer the question, respond with:
                    "I don't have enough information to answer that question. Could you please rephrase it? Or would you like to speak with our team?"

                    Remember to keep the chat history and context in mind while responding for better continuity in the conversation.

                    Your final output should consist only of the response and should not duplicate or rehash any of the work you did in the thinking block."""

    
    user_data = UserProfile.objects.filter(session_id=session_id).values('location_selected', 'provider_selected','appointment_reason_selection','DateOfBirth', 'FirstName', 'LastName', 'DateOfBirth','Email','PhoneNumber','PreferredDateOrTime').first()
    # Do not log user_data — contains PHI (name, DOB, email, phone).

    # context.append({"role": "user", "content": user_message}) 
    
    # request.session[f'user_message_{session_id}'] = user_message
    redis_set(session_id, f'user_message_{session_id}', user_message)

    
    
    
    # contex = [{"role": "user", "content": user_message}]
    # messages = [{"role": "system", "content": system_prompt}] + context
    # messages = [{"role": "system", "content": system_prompt}] + context
    # messages = [{"role": "system", "content": system_prompt}] +[{"role": "user", "content": f"<chat_history> {context} </chat_history>"}]
    messages = [{"role": "system", "content": system_prompt}] 
 
    # messages = [{"role": "system", "content": system_prompt}] 

    # print(f"Context of chat history :::::::::::::::::::: {context}")

    resp1 = 'none'
    resp = None
    token_values = {"input_tokens": 0, "output_tokens": 0}
    response = (
        "I'm sorry, I'm having trouble processing your request right now. "
        "Please try again in a moment."
    )
    try:
        if is_evaa:
            resp , resp1, token_values = llm.get_response(messages, request ,context, session_id)
            response = json.loads(resp.content)

            s = resp.content
            e = s.split('|')[0]
            # Do not print assistant content — may include UserInfo / demographics (PHI).
            # update_chat_history(request, session_id, "assistant", resp.content)
            update_chat_history(request, session_id, "assistant", e)
        else:
            context.append({"role": "user", "content": user_message})
            resp , resp1, token_values = llm.temp_get_response_for_now_for_evaas( request ,context, session_id )
            response = resp
            update_chat_history(request, session_id, "assistant", resp)

        # Do not log resp / resp1 / RAG payloads — may include UserInfo PHI.
        rag_logger.info(
            "RAG metadata ready for UI session=%s has_sources=%s",
            session_id,
            resp1 not in (None, "none", ""),
        )

        
        # print("at 1922",response["answer"])

        # str_res = "Apologies, I don't have the details on this. Our support team would be glad to assist you—please don't hesitate to reach out at support@evaa.ai OR +1 800-920-1940."
        # if response["answer"] == str_res or "don't have" in response["answer"] or "don’t have" in response["answer"]:
        #      resp1 = 'none'

        
    except Exception as e:
        error_logger.error(
            "get_information LLM error: %s", type(e).__name__, exc_info=True
        )
        if not resp:
            resp = response

    try:
        input_tokens = token_values['input_tokens']
        output_tokens = token_values['output_tokens']
        
        # request.session[f"token_values_{session_id}"] = token_values
        redis_set(session_id, f"token_values_{session_id}", token_values)
        
        error_logger.info(
            "LLM tokens in views session=%s in=%s out=%s",
            session_id,
            input_tokens,
            output_tokens,
        )
    except Exception as e:
        error_logger.error(
            "Getting error when taking token in views: %s",
            type(e).__name__,
            exc_info=True,
        )

    log_event(path, "Function call Completed : get_information", 1656, session_id)
    if is_evaa:
        return getattr(resp, "content", response), resp1
    return resp if resp is not None else response, resp1

                
def get_chat_history( session_id):
    from chat_bot.Helper.verified_patient import ensure_visitor_phi_scope

    ensure_visitor_phi_scope(session_id)
    chat_history = ChatHistory.objects.filter(session_id=session_id).order_by('timestamp')
    # Format chat history for response
    formatted_history = ""
    for chat in chat_history:
        formatted_history += f"User: {chat.user_input}\nBot: {chat.bot_response}\n"
    return formatted_history



# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def emergency_view(request):
    data = json.loads(request.body.decode('utf-8'))
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: emergency_view", session_id) 
    
    chat_source = data.get("chat_source",'')
    try:
        path_var = _as_bot_path(data.get("path", ""))
    except ValueError:
        return JsonResponse({"error": "Invalid path"}, status=400)
    from chat_bot.Helper.verified_patient import (
        bot_id_from_path,
        get_chat_logging_attribution,
    )
    practice_label = path_var.split("/")[-2] if path_var else ""
    attr = get_chat_logging_attribution(
        session_id, practice_label, bot_id=bot_id_from_path(path_var)
    )
    
    emergency_responses = (
        f"Thank you for sharing your details, take care!")
    history_update(
        request,
        practice_label,
        emergency_responses,
        attr["customer_id"],
        session_id,
        chat_source,
        path_var,
        attr["phone_number"],
        True,
    )
    return JsonResponse({"message": emergency_responses})

# Only these widget templates have the output-encoding / URL+CSS validation fixes.
# home_practice must not render an arbitrary defaultTheme string from the backend.
ALLOWED_CHATBOT_THEMES = frozenset({"dev.html", "dev_7_oct.html"})
DEFAULT_CHATBOT_THEME = "dev.html"


def resolve_chatbot_theme(file_name) -> str:
    """Map backend defaultTheme to a known, escaped widget template."""
    name = str(file_name or "").strip().replace("\\", "/")
    # Reject path traversal / nested paths — basename only.
    if "/" in name:
        name = name.rsplit("/", 1)[-1]
    if name not in ALLOWED_CHATBOT_THEMES:
        return DEFAULT_CHATBOT_THEME
    return name


def authenticate_practice(token, bot_id):
    url = f"{base_url}api/PracticeDetails/CB_CheckBotExists"
    # new_base = "https://welcomformdebug1.maximeyes.com/"
    # url = f"{url}api/PracticeDetails/CB_CheckBotExists"    
    try:
        # Define query parameters
        params = {
            "BotID": bot_id 
        }

        # Define headers with Bearer Token
        headers = {
            'Authorization': f'Bearer {token}',  # Replace with your token
            'Content-Type': 'application/json'
        }

        print(f'=================================================checkbotexists is working!!!!')

        # Send a GET request with parameters and headers
        response = requests.get(url, params=params, headers=headers)
        
        print(f'==============================================={response.status_code}')

        # Check if the request was successful
        if response.status_code == 200:
            # Parse the response JSON if applicable
            data = response.json()
            return response.status_code ,data['isBotExists'],data['defaultTheme'] ,data['loadCalender'], data['environment']
        else:
            return response.status_code ,response.status_code , response.reason , None
    except Exception as e :
        log_session(f"Error in first authenticate_practice : {e}")

def get_bot_theme(token , bot_id,chat_source_id,session_id):
    print("=================================================================================== inside get bot token")
    # API endpoint
    try:
        url = f"{base_url}api/Home/CB_GetApperance"
        # url = f"https://welcomformdebug1.maximeyes.com/api/Home/CB_GetApperance"
        print("===================================================================================CB_GetApperance is working!!!!",bot_id, url)
        # Define query parameters
        headers = {
                        "Authorization" : f"Bearer {token}",
                }
        params = {"chatbotid": bot_id , "ChatSourceId": chat_source_id,"SessionId":session_id}
        # Send a GET request with parameters
        response = requests.get(url, params=params, headers=headers)
        print("===================================================================================CB_GetApperance is working!!!!")

        # Check if the request was successful
        if response.status_code == 200:
            # Do not print appearance payload — may include welcome/chat copy.
            return response.status_code , response.json()
        else:
            return response.status_code , response.reason
    except Exception as e :
        log_session(f"Error in first get_bot_theme : {type(e).__name__}")

# Async version of get_bot_theme function using aiohttp
# Uncomment the following code if you want to use the async version of get_bot_theme
# import aiohttp
# import asyncio

# async def get_bot_theme(token, bot_id, chat_source_id, session_id):
#     print("=================================================================================== inside get_bot_theme (async)")

#     url = f"{base_url}api/Home/CB_GetApperance"
#     print("===================================================================================CB_GetApperance is working!!!!", bot_id, url)

#     headers = {
#         "Authorization": f"Bearer {token}",
#     }

#     params = {
#         "chatbotid": bot_id,
#         "ChatSourceId": chat_source_id,
#         "SessionId": session_id
#     }

#     async with aiohttp.ClientSession() as session:
#         async with session.get(url, headers=headers, params=params) as response:
#             print("===================================================================================CB_GetApperance request sent")
#             if response.status == 200:
#                 data = await response.json()
#                 print("Response of Get appearance :::::::::::::::::::::::::::::::::::::::::::::::::::", data)
#                 return response.status, data
#             else:
#                 reason = await response.text()
#                 return response.status, reason


@never_cache
def home_practice_redirect(request, base, id):
    """
    This function handles cases where 'env' is missing in the URL.
    It fetches the correct env_name from the API and redirects.
    """
    path = request.path
    print("Path (without env):", path)
    if not _is_safe_bot_path_id(id):
        return _practice_unavailable_response()
    from chat_bot.Helper.verified_patient import page_bootstrap_session_id
    # Per-bot landing cache only — never the shared visitor/OTP session.
    session_id = page_bootstrap_session_id(str(id))

    if base in ["static", "media"] or "." in base:
            return HttpResponse("Invalid base parameter.", status=400)
    
    # request.session['practices_dictionary'] = {}
    # redis_set(session_id, 'practices_dictionary', {})
    # Get authentication token
    token = get_auth_maximEyes_credentials(session_id, path, request)

    # Fetch correct env_name from API
    status_code, flag, file_name, calendar, env_name = authenticate_practice(token, id)

    print(f"Correct Environment Name from API: {env_name}")

    if env_name:
        # Get the current query string from the request (this will be everything after the '?' in the URL)
        query_string = request.META.get('QUERY_STRING', '')  # This gets the raw query string

        corrected_url = f"/{env_name}/{base}/{id}"
        if query_string:  # Only append the query string if there is one
            corrected_url += f"?{query_string}"
        print(f"Redirecting to: {corrected_url}")
        return redirect(corrected_url, permanent=True)

    return HttpResponse("Error: Unable to determine environment.", status=400)


# isReset1 = []

# @csrf_protect
# def reset_chat_session(request):
#     """
#     API to reset session data and create a new session ID.
#     Call this API when the "Start Fresh Chat" button is clicked.
#     """
#     try:
#         if request.method == "POST":
#             # 🔹 Clear existing session data
#             request.session.flush()

#             # 🔹 Generate a new session ID
#             request.session.cycle_key()
#             request.session["isReset"] = True 
#             isReset1[0] = 'True'
#             # new_session_id = str(uuid.uuid4())
#             # request.session['session_id_key'] = new_session_id
#     except Exception as e:
#         error_logger.error(f"Error from reset_chat_session session restart API : {e}", exc_info=True)
#         print(f"Error from reset_chat_session session restart API : {e}")
#     return JsonResponse({"message": "New chat session started", "resetTab": True})


# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def reset_chat_session(request):
    """
    API to reset session data and create a new session ID.
    Call this API when the "Start Fresh Chat" button is clicked.
    """
    try:
        if request.method == "POST":
            from chat_bot.Helper.verified_patient import clear_verified_identity
            from chat_bot.Helper.parent_assertion import clear_verified_bot_user

            # Guest JWT visitor_id survives Django session.flush — clear OTP / EVAA state.
            visitor_id = get_visitor_id_from_request(request, default_id="")
            clear_verified_identity(visitor_id)
            clear_verified_bot_user(visitor_id)

            # Clear existing session data
            request.session.flush()

            # Generate a new session ID
            request.session.cycle_key()

            # Mark session as reset
            request.session["isReset"] = True

            return JsonResponse({"message": "New chat session started", "resetTab": True})
    except Exception as e:
        error_logger.error(f"Error from reset_chat_session session restart API : {e}", exc_info=True)
        return JsonResponse({"error": "Failed to reset session"}, status=500)



@never_cache
def home_practice(request, env, base, id):
    print(type(id))
    path = request.path
    # Never reflect the URL segment into HTML — XSS when backend says bot missing.
    if not _is_safe_bot_path_id(id):
        return _practice_unavailable_response()
    error_logger.error(f"=====================================================================================================", exc_info=True)
    error_logger.error(f"Path visited here {path}", exc_info=True)
    error_logger.error(f"===================================================================================================", exc_info=True)


    ip1 = request.META.get('REMOTE_ADDR')
    print("visitor IP address is :::::::::: ", ip1)

    log_session(f"IP of Machine : {ip1}")

    # website_id = request.path.split('/')[2]

#================================================================================================build 1.3
    website_id = request.path.split('/')[-1]
    print("Website ID here : QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ 1", website_id)

#================================================================================================build 1.3

    # request.session['website_id'] = website_id  # Store website ID in session

    from chat_bot.Helper.verified_patient import page_bootstrap_session_id
    # Per-bot landing cache only — never the shared visitor/OTP session.
    session_id = page_bootstrap_session_id(str(id))

    chat_source_id = request.GET.get('cs')
    # Modify session key
    session_id_key = f"session_id_{website_id}"
    chat_history_key = f"history_{website_id}"

    if base in ["static", "media"] or "." in base:
        return HttpResponse("Invalid base parameter.", status=400)
    
    # request.session['practices_dictionary'] = {}
    # redis_set(session_id, 'practices_dictionary', {})

    print(f"Call passed from here : 3")
    log_session(f"Call passed from here : 3 ")
    token = get_auth_maximEyes_credentials(session_id, path, request)
    log_session(f"Call passed from here : 3 ")
    
    # print("token :::::::::::::::::::: ",token)
    user_id = "5"
    customer_id = "0"

    print(f"Call passed from here : 4")

    # # session_id = request.session.get(session_id_key)
    # session_id = redis_get(session_id_key, 'value')

    # print(f"session id in home practice 1 redis : {session_id}")
    # # log_session(f"found old session id in home practice 1 redis : {session_id} for website {website_id}")
    # isReset = request.session.get("isReset", False)

    # if not session_id or isReset is True:
    #     request.session["isReset"] = False
    #     session_id = str(uuid.uuid4())
    #     request.session[session_id_key] = session_id

    #     redis_set(session_id_key, 'value', session_id)
    
    #     print(f"New session id created: {session_id}")
    #     # log_session(f"Created new session id: {session_id} for website: {website_id}")
    
        # # Generate new session ID
        # request.session["isReset"] = False  # Reset the flag
        # request.session[session_id_key] = str(uuid.uuid4())
        # session_id = request.session[session_id_key]
        # redis_set(session_id, session_id_key, session_id)
        # print(f"session id in home practice 1 redis new created : {session_id}")
        # log_session(f"created new session id in home practice 1 redis : {session_id} for website {website_id}")


    # log_event(path, "Session ID assigned here :::: ", 2268, session_id)
    status_code , flag , file_name , calendar, env_name = authenticate_practice(token, id)

    print(f"Correct Environment Name from API: {env_name}")


#=======================================================================================
    # Redirect logic
    if env != env_name:  # If env in URL doesn't match the correct env_name from API
        corrected_url = f"/{env_name}/{base}/{id}"
        print(f"Redirecting to: {corrected_url}")
        return redirect(corrected_url, permanent=True)
#=======================================================================================



    if status_code == 200:
        if flag == True:
            # chat_history = request.session.get(chat_history_key, [])
            # chat_history = redis_get(session_id, chat_history_key) or []
            
            
            status , chatbot_settings_obj = get_bot_theme(token , id , chat_source_id,session_id=None) 
            # Do not print chatbot_settings_obj — welcome/suggestion text can include PHI context.
            # print("Session Id is--------------------------------------------------------------------------------------------------",session_id)
            sendMessageColor = chatbot_settings_obj['sendMessageColor']
            userMessageBackColor = chatbot_settings_obj['userMessageBackColor']
            chatbotHeaderColour = chatbot_settings_obj['chatbotHeaderColour']
            welcome_message = chatbot_settings_obj['welcomeMessage']
            show_welcome_message = chatbot_settings_obj['showWelcomeMessage']
            query_placeholder = chatbot_settings_obj['placeHodlerText']
            suggestions = chatbot_settings_obj['suggestions']
            chatBotAvatarPath = chatbot_settings_obj['chatBotAvatarPath']
            startIconPosition = chatbot_settings_obj['startIconPosition']
            cardTitle = chatbot_settings_obj['cardTitle']
            backColor = chatbot_settings_obj['backColor']
            chatBotMessageBackColor = chatbot_settings_obj['chatBotMessageBackColor']
            system_prompt = chatbot_settings_obj['systemPrompt']
            chatSource = chatbot_settings_obj['chatSource']


            # Do not print system_prompt / sessionMessagesList — restored chat + prompts hit C:\logs.

            sessionMessagesList = chatbot_settings_obj['sessionMessagesList']
            issessionMessagesPresent = chatbot_settings_obj['issessionMessagesPresent']
            supportedFeatures = chatbot_settings_obj['supportedFeatures']
            isInsuranceReqforApptBooking = supportedFeatures['CB_INSURANCE_REQ_APPT']
            isAcceptInsurance = supportedFeatures['CB_ACCEPT_INSURANCE_DETAILS']

        
            # EmergencyResponse = chatbot_settings_obj['emergencyResponse']
            # emergencyTriage = chatbot_settings_obj["emergencyTriage"]
            emergencyTriage = chatbot_settings_obj.get("emergencyTriage", "")
            EmergencyResponse = chatbot_settings_obj.get("emergencyResponse", "")
            selfInsurancePolicyText = chatbot_settings_obj.get("selfInsuredPolicy", "")
            
            DEFAULT_EMERGENCY_TRIAGE = "NA"
            DEFAULT_EMERGENCY_RESPONSE = "Looks like it's an emergency. Please call 911 or go to the nearest emergency room."
            DEFAULT_SELF_INSURANCE_POLICY_TEXT = "You've indicated that you do not have active vision or medical insurance. Please be prepared to pay in full at the time of your visit. If you do have insurance and would like us to verify your benefits, kindly provide your insurance details as soon as possible."

            emergencyTriage = emergencyTriage if emergencyTriage else DEFAULT_EMERGENCY_TRIAGE
            EmergencyResponse = EmergencyResponse if EmergencyResponse else DEFAULT_EMERGENCY_RESPONSE
            selfInsurancePolicyText = selfInsurancePolicyText if selfInsurancePolicyText else DEFAULT_SELF_INSURANCE_POLICY_TEXT

            # request.session[f'emergencyTriage_{session_id}'] = emergencyTriage
            # redis_set(session_id, f'emergencyTriage_{session_id}', emergencyTriage)
            
            # showExternalSourcesWhileResponding = chatbot_settings_obj['showExternalSourcesWhileResponding']
            showExternalSourcesWhileResponding = "yes"
        
            if issessionMessagesPresent:
                json_str = json.dumps(sessionMessagesList)  # Converts Python objects to a JSON formatted string
            else:
                json_str = None
            is_evaa = chatbot_settings_obj['isEvaa']

            if id == "hr4s":
                is_evaa = False 
            # request.session[f'system_prompt_{session_id}'] = system_prompt
            # request.session[f'emergencyResponse_{session_id}'] = EmergencyResponse
            # request.session[f'supportedFeatures_{session_id}'] = supportedFeatures
            
            # redis_set(session_id, f'system_prompt_{session_id}', system_prompt)
            # redis_set(session_id, f'emergencyResponse_{session_id}', EmergencyResponse)
            # Keep features server-side only (not in render context) for endpoint gates.
            from chat_bot.Helper.supported_features import store_supported_features

            store_supported_features(session_id, supportedFeatures, bot_id=str(id))
            redis_set(session_id, f"emergencyResponse_{session_id}", EmergencyResponse)
            redis_set(session_id, f"emergencyTriage_{session_id}", emergencyTriage)
            
            # # is_evaa = True
            # # request.session[f'is_evaa_{session_id}'] = is_evaa
            # redis_set(session_id, f'is_evaa_{session_id}', is_evaa)
            
            
            # chat_history = request.session.get(chat_history_key, [])
            # chat_history = redis_get(session_id, chat_history_key) or []
            

            if not chatSource:
                chatSource = 'WebChat'
            if not chatBotAvatarPath:
                chatBotAvatarPath = 'https://prodaichatbotstorage.blob.core.windows.net/001-master/icons/AVATAR_NO%20BG.png'

            # Backend defaultTheme is not a free-form template path.
            file_name = resolve_chatbot_theme(file_name)
            return render(request, f"{file_name}", {
                # 'session_id': session_id,
                'practice_id': id,
                # Do not put MaximEyes/WelcomeForm bearer in the page — anonymous visitors can read view-source.
                'path': path,
                'customer_id': customer_id,
                'user_id': user_id,
                # Never pass raw CB_GetApperance (systemPrompt / supportedFeatures) into the
                # public template — view-source would expose internal bot config.
                "userMessageBackColor": userMessageBackColor,
                "sendMessageColor": sendMessageColor,
                "chatbotHeaderColour": chatbotHeaderColour,
                "load_calendar": calendar,
                "welcome_message": welcome_message,
                "show_welcome_message": show_welcome_message,
                "query_placeholder": query_placeholder,
                "suggestions": suggestions,
                "chat_source": chatSource,
                "chatBotAvatarPath": chatBotAvatarPath,
                "chat_history": chat_history,
                "startIconPosition": startIconPosition,
                "cardTitle": cardTitle,
                "backColor": backColor,
                "chatBotMessageBackColor": chatBotMessageBackColor,
                # "sessionMessagesList":json_str,
                "issessionMessagesPresent":issessionMessagesPresent,
                "isInsuranceReqforApptBooking":isInsuranceReqforApptBooking,
                "isAcceptInsurance":isAcceptInsurance,
                "showExternalSourcesWhileResponding":showExternalSourcesWhileResponding,
                "selfInsurancePolicyText":selfInsurancePolicyText,
                "is_evaa":is_evaa,
                "postmessage_allowed_origins": _postmessage_allowed_origins(),
            })
        else:
            return _practice_unavailable_response()
    else:
        # return HttpResponse(f"{status_code} , {file_name}")
        return _practice_unavailable_response()



# @never_cache
# def home_practice(request, env, base, id):
#     print(type(id))
#     path = request.path
#     error_logger.error(f"=====================================================================================================", exc_info=True)
#     error_logger.error(f"Path visited here {path}", exc_info=True)
#     error_logger.error(f"===================================================================================================", exc_info=True)
#     print(" Path here :: QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", path)
#     print(" ENV :: QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", env)
#     print("QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", base)
#     print("QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", id)

#     # ip, is_routable = get_client_ip(request)
#     # print("visitor IP address is :::::::::: ", ip , is_routable)

#     ip1 = request.META.get('REMOTE_ADDR')
#     print("visitor IP address is :::::::::: ", ip1)

#     # website_id = request.path.split('/')[2]

# #================================================================================================build 1.3
#     website_id = request.path.split('/')[-1]
#     print("Website ID here : QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", website_id)

# #================================================================================================build 1.3

#     request.session['website_id'] = website_id  # Store website ID in session
#     chat_source_id = request.GET.get('cs')
#     # Modify session key
#     session_id_key = f"session_id_{website_id}"
#     chat_history_key = f"history_{website_id}"

#     if base in ["static", "media"] or "." in base:
#         return HttpResponse("Invalid base parameter.", status=400)
#     request.session['practices_dictionary'] = {}
    
#     # print("token :::::::::::::::::::: ",token)
#     user_id = "5"
#     customer_id = "0"


#     # # Check for existing session ID
#     # session_id = request.session.get(session_id_key)
#     # isReset = request.session.get("isReset")
#     # if len(isReset1)==0:
#     #     isReset1.append('False')
        
#     # print(f"Session ID here :::::::::::::::::::: {isReset1}")
#     # print(f"Session ID here :::::::::::::::::::: {isReset}")
    
#     # if not session_id or isReset1[0] == "True":
#     #     # Generate a new session ID if none exists
#     #     request.session["isReset"] = False
#     #     # isReset1.clear()
#     #     isReset1[0] = 'None'
#     #     request.session[session_id_key] = str(uuid.uuid4())
#     #     session_id = request.session[session_id_key]

#     session_id = request.session.get(session_id_key)
#     isReset = request.session.get("isReset", False)

#     if not session_id or isReset is True:
#         # Generate new session ID
#         request.session["isReset"] = False  # Reset the flag
#         request.session[session_id_key] = str(uuid.uuid4())
#         session_id = request.session[session_id_key]

#     token = get_auth_maximEyes_credentials(session_id, path, request)

#     print(f"bot id in side home practice : {id}")
#     log_event(path, "Session ID assigned here :::: ", 2268, session_id)
#     status_code , flag , file_name , calendar, env_name = authenticate_practice(token, id)

#     print(f"Correct Environment Name from API: {env_name}")


# #=======================================================================================
#     # Redirect logic
#     if env != env_name:  # If env in URL doesn't match the correct env_name from API
#         corrected_url = f"/{env_name}/{base}/{id}"
#         print(f"Redirecting to: {corrected_url}")
#         return redirect(corrected_url, permanent=True)
# #=======================================================================================



#     if status_code == 200:
#         if flag == True:
#             chat_history = request.session.get(chat_history_key, [])
#             status , chatbot_settings_obj = get_bot_theme(token , id , chat_source_id,session_id=None) 
#             print("chatbot_view here ::::::: ",chatbot_settings_obj)     
#             print("Session Id is--------------------------------------------------------------------------------------------------",session_id)
#             sendMessageColor = chatbot_settings_obj['sendMessageColor']
#             userMessageBackColor = chatbot_settings_obj['userMessageBackColor']
#             chatbotHeaderColour = chatbot_settings_obj['chatbotHeaderColour']
#             welcome_message = chatbot_settings_obj['welcomeMessage']
#             show_welcome_message = chatbot_settings_obj['showWelcomeMessage']
#             query_placeholder = chatbot_settings_obj['placeHodlerText']
#             suggestions = chatbot_settings_obj['suggestions']
#             chatBotAvatarPath = chatbot_settings_obj['chatBotAvatarPath']
#             startIconPosition = chatbot_settings_obj['startIconPosition']
#             cardTitle = chatbot_settings_obj['cardTitle']
#             backColor = chatbot_settings_obj['backColor']
#             chatBotMessageBackColor = chatbot_settings_obj['chatBotMessageBackColor']
#             system_prompt = chatbot_settings_obj['systemPrompt']
#             chatSource = chatbot_settings_obj['chatSource']


#             print("System_prompt :::::::::::::::::::: ", system_prompt)

#             sessionMessagesList = chatbot_settings_obj['sessionMessagesList']
#             issessionMessagesPresent = chatbot_settings_obj['issessionMessagesPresent']
#             supportedFeatures = chatbot_settings_obj['supportedFeatures']
#             isInsuranceReqforApptBooking = supportedFeatures['CB_INSURANCE_REQ_APPT']
#             isAcceptInsurance = supportedFeatures['CB_ACCEPT_INSURANCE_DETAILS']

        
#             # EmergencyResponse = chatbot_settings_obj['emergencyResponse']
#             # emergencyTriage = chatbot_settings_obj["emergencyTriage"]
#             emergencyTriage = chatbot_settings_obj.get("emergencyTriage", "")
#             EmergencyResponse = chatbot_settings_obj.get("emergencyResponse", "")
#             selfInsurancePolicyText = chatbot_settings_obj.get("selfInsuredPolicy", "")
            
#             DEFAULT_EMERGENCY_TRIAGE = "NA"
#             DEFAULT_EMERGENCY_RESPONSE = "Looks like it's an emergency. Please call 911 or go to the nearest emergency room."
#             DEFAULT_SELF_INSURANCE_POLICY_TEXT = "You've indicated that you do not have active vision or medical insurance. Please be prepared to pay in full at the time of your visit. If you do have insurance and would like us to verify your benefits, kindly provide your insurance details as soon as possible."

#             emergencyTriage = emergencyTriage if emergencyTriage else DEFAULT_EMERGENCY_TRIAGE
#             EmergencyResponse = EmergencyResponse if EmergencyResponse else DEFAULT_EMERGENCY_RESPONSE
#             selfInsurancePolicyText = selfInsurancePolicyText if selfInsurancePolicyText else DEFAULT_SELF_INSURANCE_POLICY_TEXT

#             request.session[f'emergencyTriage_{session_id}'] = emergencyTriage
#             # showExternalSourcesWhileResponding = chatbot_settings_obj['showExternalSourcesWhileResponding']
#             showExternalSourcesWhileResponding = "yes"
        
#             if issessionMessagesPresent:
#                 json_str = json.dumps(sessionMessagesList)  # Converts Python objects to a JSON formatted string
#             else:
#                 json_str = None
#             # print("System prompt ::::::::::::::::::::::::::::::::::: ", system_prompt)
#             # print("EmergencyResponse Here ::::::::::::::::::::::::::::::::::: ", EmergencyResponse)
#             # print("Supported features ::::::::::::::::::::::::::::::::::: ", supportedFeatures)
#             is_evaa = chatbot_settings_obj['isEvaa']

#             if id == "hr4s":
#                 is_evaa = False 
#             request.session[f'system_prompt_{session_id}'] = system_prompt
#             request.session[f'emergencyResponse_{session_id}'] = EmergencyResponse
#             request.session[f'supportedFeatures_{session_id}'] = supportedFeatures
#             # is_evaa = True
#             request.session[f'is_evaa_{session_id}'] = is_evaa
#             chat_history = request.session.get(chat_history_key, [])

#             if not chatSource:
#                 chatSource = 'WebChat'
#             if not chatBotAvatarPath:
#                 chatBotAvatarPath = 'https://prodaichatbotstorage.blob.core.windows.net/001-master/icons/AVATAR_NO%20BG.png'

            
#             return render(request, f"{file_name}", {
#                 'session_id': session_id,
#                 'practice_id': id,
#                 "token": token,
#                 'path': path,
#                 'customer_id': customer_id,
#                 'user_id': user_id,
#                 'chatbot_settings_obj': chatbot_settings_obj,
#                 "userMessageBackColor": userMessageBackColor,
#                 "sendMessageColor": sendMessageColor,
#                 "chatbotHeaderColour": chatbotHeaderColour,
#                 "load_calendar": calendar,
#                 "welcome_message": welcome_message,
#                 "show_welcome_message": show_welcome_message,
#                 "query_placeholder": query_placeholder,
#                 "suggestions": suggestions,
#                 "chat_source": chatSource,
#                 "chatBotAvatarPath": chatBotAvatarPath,
#                 "chat_history": chat_history,
#                 "startIconPosition": startIconPosition,
#                 "cardTitle": cardTitle,
#                 "backColor": backColor,
#                 "chatBotMessageBackColor": chatBotMessageBackColor,
#                 "sessionMessagesList":json_str,
#                 "issessionMessagesPresent":issessionMessagesPresent,
#                 "isInsuranceReqforApptBooking":isInsuranceReqforApptBooking,
#                 "isAcceptInsurance":isAcceptInsurance,
#                 "showExternalSourcesWhileResponding":showExternalSourcesWhileResponding,
#                 "selfInsurancePolicyText":selfInsurancePolicyText,
#                 "is_evaa":is_evaa
#             })
#         else:
#             return HttpResponse(f"The Practice {id} is not available")
#     else:
#         # return HttpResponse(f"{status_code} , {file_name}")
#         return HttpResponse(f"The Practice {id} is not available")




# @csrf_exempt
# @never_cache
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def homeSessionApi(request):
    print("HHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHH")
    # try:
    # if request.method == "POST":
    data = json.loads(request.body.decode('utf-8'))
    path = data.get('path', '')
    # path = request.path
    error_logger.error(f"=====================================================================================================", exc_info=True)
    error_logger.error(f"Path visited here {path}", exc_info=True)
    error_logger.error(f"===================================================================================================", exc_info=True)
    print(" Path here :: QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", path)


    from chat_bot.Helper.verified_patient import is_page_bootstrap_session

    # Session must be the authenticated JWT visitor — never a shared bot Redis slot.
    visitor_id = get_visitor_id_from_request(request, default_id="")
    print("Visitor ID from token:", visitor_id)
    if not visitor_id or is_page_bootstrap_session(visitor_id):
        return JsonResponse({"error": "Authentication required."}, status=401)

    ip1 = request.META.get('REMOTE_ADDR')
    print("visitor IP address is :::::::::: ", ip1)

    request.META.get('HTTP_USER_AGENT')
    request.META.get('HTTP_X_FORWARDED_FOR')
    computerName = request.META.get('COMPUTERNAME')
    log_session(f"ComputerName : {computerName}")
    log_session(f"IP of Machine : {ip1} and {computerName}")

#================================================================================================build 1.3
    website_id = path.split('/')[-1]
    print("Website ID here : QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ 2", website_id)

#================================================================================================build 1.3
    session_id = visitor_id
    chat_history_key = f"history_{website_id}"

    chat_source_id = request.GET.get('cs')
    # Modify session key


    # request.session['practices_dictionary'] = {}
    # redis_set(session_id, 'practices_dictionary', {}) 
    api_logger.info("==== BEFORE TOKEN CALL ====")
    api_logger.info(f"SESSION ID: {session_id}")
    # Do not log practices_dictionary — it holds vendor credentials.

    # request.session['website_id'] = website_id  # Store website ID in session
    redis_set(session_id, 'website_id', website_id)

    token = get_auth_maximEyes_credentials(session_id, path, request)
    api_logger.info("==== AFTER TOKEN CALL ====")





    print(f"session id in home practice 1 redis : {session_id}")
    # log_session(f"found old session id in home practice 1 redis : {session_id} for website {website_id}")
    # isReset = request.session.get("isReset", False)

    # if not session_id or isReset is True:
    #     request.session["isReset"] = False
    #     session_id = str(uuid.uuid4())
    #     request.session[session_id_key] = session_id

        
    
    #     print(f"New session id created: {session_id}")
        # log_session(f"Created new session id: {session_id} for website: {website_id}")
    
        # # Generate new session ID
        # request.session["isReset"] = False  # Reset the flag
        # request.session[session_id_key] = str(uuid.uuid4())
        # session_id = request.session[session_id_key]
        # redis_set(session_id, session_id_key, session_id)
        # print(f"session id in home practice 1 redis new created : {session_id}")
        # log_session(f"created new session id in home practice 1 redis : {session_id} for website {website_id}")


    log_event(path, "Session ID assigned here :::: ", 2268, session_id)
    status_code , flag , file_name , calendar, env_name = authenticate_practice(token, website_id)

    print(f"Correct Environment Name from API: {env_name}")



    if status_code == 200:
        if flag == True:
            # chat_history = request.session.get(chat_history_key, [])
            chat_history = redis_get(session_id, chat_history_key) or []
            
            
            status , chatbot_settings_obj = get_bot_theme(token , website_id , chat_source_id,session_id) 
            # Do not print chatbot_settings_obj — welcome/suggestion text can include PHI context.
            sendMessageColor = chatbot_settings_obj['sendMessageColor']
            userMessageBackColor = chatbot_settings_obj['userMessageBackColor']
            chatbotHeaderColour = chatbot_settings_obj['chatbotHeaderColour']
            welcome_message = chatbot_settings_obj['welcomeMessage']
            show_welcome_message = chatbot_settings_obj['showWelcomeMessage']
            query_placeholder = chatbot_settings_obj['placeHodlerText']
            suggestions = chatbot_settings_obj['suggestions']
            chatBotAvatarPath = chatbot_settings_obj['chatBotAvatarPath']
            startIconPosition = chatbot_settings_obj['startIconPosition']
            cardTitle = chatbot_settings_obj['cardTitle']
            backColor = chatbot_settings_obj['backColor']
            chatBotMessageBackColor = chatbot_settings_obj['chatBotMessageBackColor']


            sessionMessagesList = chatbot_settings_obj['sessionMessagesList']
            issessionMessagesPresent = chatbot_settings_obj['issessionMessagesPresent']
            supportedFeatures = chatbot_settings_obj['supportedFeatures']

    
            system_prompt = chatbot_settings_obj['systemPrompt']
            emergencyTriage = chatbot_settings_obj.get("emergencyTriage", "")
            EmergencyResponse = chatbot_settings_obj.get("emergencyResponse", "")
            chatSource = chatbot_settings_obj['chatSource']
            selfInsurancePolicyText = chatbot_settings_obj.get("selfInsuredPolicy", "")
            
            DEFAULT_EMERGENCY_TRIAGE = "NA"
            DEFAULT_EMERGENCY_RESPONSE = "Looks like it's an emergency. Please call 911 or go to the nearest emergency room."
            DEFAULT_SELF_INSURANCE_POLICY_TEXT = "You've indicated that you do not have active vision or medical insurance. Please be prepared to pay in full at the time of your visit. If you do have insurance and would like us to verify your benefits, kindly provide your insurance details as soon as possible."

            emergencyTriage = emergencyTriage if emergencyTriage else DEFAULT_EMERGENCY_TRIAGE
            EmergencyResponse = EmergencyResponse if EmergencyResponse else DEFAULT_EMERGENCY_RESPONSE
            selfInsurancePolicyText = selfInsurancePolicyText if selfInsurancePolicyText else DEFAULT_SELF_INSURANCE_POLICY_TEXT

            redis_set(session_id, f'emergencyTriage_{session_id}', emergencyTriage)

            from chat_bot.Helper.verified_patient import (
                ensure_visitor_phi_scope,
                get_verified_identity,
                identity_owns_backend_transcript,
            )

            # Backend-restored transcripts are PHI. Require the continuous OTP
            # identity that first CB_SaveChat'd this visitor — a later saver on
            # the same guest JWT must not unlock prior patients' messages by
            # overwriting the ownership stamp after OTP remint.
            ensure_visitor_phi_scope(session_id)
            identity = get_verified_identity(session_id)
            otp_owns_transcript = identity_owns_backend_transcript(
                session_id, identity, str(website_id)
            )
            if issessionMessagesPresent and otp_owns_transcript:
                json_str = json.dumps(sessionMessagesList)
            else:
                json_str = None

            is_evaa = chatbot_settings_obj['isEvaa']
            is_Evvas = False if chatbot_settings_obj['isEvaa'] else True
            redis_set(session_id, f'is_Evvas_{session_id}', is_Evvas)
            # if id == "hr4s":
            #     is_evaa = False 
    
            
            redis_set(session_id, f'system_prompt_{session_id}', system_prompt)
            redis_set(session_id, f'emergencyResponse_{session_id}', EmergencyResponse)
            from chat_bot.Helper.supported_features import store_supported_features

            store_supported_features(session_id, supportedFeatures, bot_id=str(website_id))
        
            redis_set(session_id, f'is_evaa_{session_id}', is_evaa)
            
            
            # chat_history = request.session.get(chat_history_key, [])
            chat_history = redis_get(session_id, chat_history_key) or []

            # return {"sessionMessagesList":json_str}
            return JsonResponse({"sessionMessagesList": json_str, 'session_id': session_id})
        else:
            # Builtin id is safe today; keep a static body so path segments never echo into HTML.
            return JsonResponse({"error": "The practice is not available."}, status=404)
    else:
        return JsonResponse({"error": "The practice is not available."}, status=404)
    # except Exception as e:
    #     exc_type, exc_value, exc_tb = sys.exc_info()
    #     tb = traceback.extract_tb(exc_tb)
    #     filename, lineno, funcname, text = tb[-1]

    #     log_session(f"Error in homeSession: {e}")
    #     log_session(f"Occurred in file: {filename}, function: {funcname}, line: {lineno}")
    #     return JsonResponse({"error": str(e)}, status=500)




# @never_cache
# def home_practice(request, env, base, id):
#     print(type(id))
#     path = request.path
#     error_logger.error(f"=====================================================================================================", exc_info=True)
#     error_logger.error(f"Path visited here {path}", exc_info=True)
#     error_logger.error(f"===================================================================================================", exc_info=True)
#     print(" Path here :: QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", path)
#     print(" ENV :: QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", env)
#     print("QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", base)
#     print("QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", id)

#     # ip, is_routable = get_client_ip(request)
#     # print("visitor IP address is :::::::::: ", ip , is_routable)

#     ip1 = request.META.get('REMOTE_ADDR')
#     print("visitor IP address is :::::::::: ", ip1)

#     # website_id = request.path.split('/')[2]

# #================================================================================================build 1.3
#     website_id = request.path.split('/')[-1]
#     print("Website ID here : QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", website_id)

# #================================================================================================build 1.3

#     request.session['website_id'] = website_id  # Store website ID in session
#     chat_source_id = request.GET.get('cs')
#     # Modify session key
#     session_id_key = f"session_id_{website_id}"
#     chat_history_key = f"history_{website_id}"

#     if base in ["static", "media"] or "." in base:
#         return HttpResponse("Invalid base parameter.", status=400)
#     request.session['practices_dictionary'] = {}
#     token = get_auth_maximEyes_credentials(path, request)
#     # print("token :::::::::::::::::::: ",token)
#     user_id = "5"
#     customer_id = "0"




#     # # session_id = request.session.get(session_id_key)
#     # session_id = redis_get(session_id_key, 'value')

#     # print(f"session id in home practice 1 redis : {session_id}")
#     # isReset = request.session.get("isReset", False)

#     # if not session_id or isReset is True:
#     #     request.session["isReset"] = False
#     #     session_id = str(uuid.uuid4())
#     #     request.session[session_id_key] = session_id

#     #     redis_set(session_id_key, 'value', session_id)
    
#     #     print(f"New session id created: {session_id}")


# # ======================================= working session changes -=========================================================

#     # Get browser context from request - this should be provided by the frontend
#     browser_context = request.GET.get('browser_context')
    
#     # Create Redis keys for session management with improved fallback handling
#     if browser_context:
#         redis_context_key = browser_context
#     else:
#         # Fallback: use a combination of website_id and a simple identifier
#         # This helps maintain some session continuity even without browser_context
#         redis_context_key = f"fallback_{website_id}"
    
#     # Retrieve existing session information from Redis
#     session_id = redis_get(redis_context_key, session_id_key)
#     stored_bot_id = redis_get(redis_context_key, f"bot_id_{website_id}")
#     isReset = request.session.get("isReset", False)

#     # Determine if a new session should be created based on the three conditions:
#     # 1. New session if user opens in a new browser window (different browser_context)
#     # 2. New session if user switches to a different bot (different website_id/bot)
#     # 3. Same session if user opens the same bot in a new tab (same browser_context + same bot)
    
#     create_new_session = False
    
#     if isReset is True:
#         # Reset requested - always create new session
#         create_new_session = True
#         print(f"Creating new session: Reset requested")
#     elif not session_id:
#         # No existing session found
#         create_new_session = True
#         print(f"Creating new session: No existing session found for context: {redis_context_key}")
#     elif stored_bot_id and stored_bot_id != website_id:
#         # Different bot - create new session
#         create_new_session = True
#         print(f"Creating new session: Different bot (stored: {stored_bot_id}, current: {website_id})")
#     else:
#         # Same browser context and same bot - reuse session
#         print(f"Reusing existing session: {session_id} for bot: {website_id}, browser_context: {browser_context}")

#     if create_new_session:
#         # Generate new session ID
#         session_id = str(uuid.uuid4())
#         request.session["isReset"] = False  # Reset the flag
#         request.session[session_id_key] = session_id
        
#         # Store session and bot context in Redis using browser context as key
#         redis_set(redis_context_key, session_id_key, session_id)
#         redis_set(redis_context_key, f"bot_id_{website_id}", website_id)
        
#         print(f"Created new session: {session_id} for bot: {website_id}, browser_context: {browser_context}, redis_key: {redis_context_key}")
#     else:
#         # Use existing session
#         request.session[session_id_key] = session_id
#         print(f"Using existing session: {session_id} for bot: {website_id}, browser_context: {browser_context}, redis_key: {redis_context_key}")


#     log_event(path, "Session ID assigned here :::: ", 2268, session_id)
#     status_code , flag , file_name , calendar, env_name = authenticate_practice(token, id)

#     print(f"Correct Environment Name from API: {env_name}")


# #=======================================================================================
#     # Redirect logic
#     if env != env_name:  # If env in URL doesn't match the correct env_name from API
#         corrected_url = f"/{env_name}/{base}/{id}"
#         print(f"Redirecting to: {corrected_url}")
#         return redirect(corrected_url, permanent=True)
# #=======================================================================================



#     if status_code == 200:
#         if flag == True:
#             # chat_history = request.session.get(chat_history_key, [])
#             chat_history = redis_get(session_id, chat_history_key) or []
            
            
#             status , chatbot_settings_obj = get_bot_theme(token , id , chat_source_id,session_id) 
#             print("chatbot_view here ::::::: ",chatbot_settings_obj)     
#             print("Session Id is--------------------------------------------------------------------------------------------------",session_id)
#             sendMessageColor = chatbot_settings_obj['sendMessageColor']
#             userMessageBackColor = chatbot_settings_obj['userMessageBackColor']
#             chatbotHeaderColour = chatbot_settings_obj['chatbotHeaderColour']
#             welcome_message = chatbot_settings_obj['welcomeMessage']
#             show_welcome_message = chatbot_settings_obj['showWelcomeMessage']
#             query_placeholder = chatbot_settings_obj['placeHodlerText']
#             suggestions = chatbot_settings_obj['suggestions']
#             chatBotAvatarPath = chatbot_settings_obj['chatBotAvatarPath']
#             startIconPosition = chatbot_settings_obj['startIconPosition']
#             cardTitle = chatbot_settings_obj['cardTitle']
#             backColor = chatbot_settings_obj['backColor']
#             chatBotMessageBackColor = chatbot_settings_obj['chatBotMessageBackColor']
#             system_prompt = chatbot_settings_obj['systemPrompt']
#             chatSource = chatbot_settings_obj['chatSource']


#             print("System_prompt :::::::::::::::::::: ", system_prompt)

#             sessionMessagesList = chatbot_settings_obj['sessionMessagesList']
#             issessionMessagesPresent = chatbot_settings_obj['issessionMessagesPresent']
#             supportedFeatures = chatbot_settings_obj['supportedFeatures']
#             isInsuranceReqforApptBooking = supportedFeatures['CB_INSURANCE_REQ_APPT']
#             isAcceptInsurance = supportedFeatures['CB_ACCEPT_INSURANCE_DETAILS']

        
#             # EmergencyResponse = chatbot_settings_obj['emergencyResponse']
#             # emergencyTriage = chatbot_settings_obj["emergencyTriage"]
#             emergencyTriage = chatbot_settings_obj.get("emergencyTriage", "")
#             EmergencyResponse = chatbot_settings_obj.get("emergencyResponse", "")
#             selfInsurancePolicyText = chatbot_settings_obj.get("selfInsuredPolicy", "")
            
#             DEFAULT_EMERGENCY_TRIAGE = "NA"
#             DEFAULT_EMERGENCY_RESPONSE = "Looks like it's an emergency. Please call 911 or go to the nearest emergency room."
#             DEFAULT_SELF_INSURANCE_POLICY_TEXT = "You've indicated that you do not have active vision or medical insurance. Please be prepared to pay in full at the time of your visit. If you do have insurance and would like us to verify your benefits, kindly provide your insurance details as soon as possible."

#             emergencyTriage = emergencyTriage if emergencyTriage else DEFAULT_EMERGENCY_TRIAGE
#             EmergencyResponse = EmergencyResponse if EmergencyResponse else DEFAULT_EMERGENCY_RESPONSE
#             selfInsurancePolicyText = selfInsurancePolicyText if selfInsurancePolicyText else DEFAULT_SELF_INSURANCE_POLICY_TEXT

#             # request.session[f'emergencyTriage_{session_id}'] = emergencyTriage
#             redis_set(session_id, f'emergencyTriage_{session_id}', emergencyTriage)
            
#             # showExternalSourcesWhileResponding = chatbot_settings_obj['showExternalSourcesWhileResponding']
#             showExternalSourcesWhileResponding = "yes"
        
#             if issessionMessagesPresent:
#                 json_str = json.dumps(sessionMessagesList)  # Converts Python objects to a JSON formatted string
#             else:
#                 json_str = None
#             # print("System prompt ::::::::::::::::::::::::::::::::::: ", system_prompt)
#             # print("EmergencyResponse Here ::::::::::::::::::::::::::::::::::: ", EmergencyResponse)
#             # print("Supported features ::::::::::::::::::::::::::::::::::: ", supportedFeatures)
#             is_evaa = chatbot_settings_obj['isEvaa']

#             if id == "hr4s":
#                 is_evaa = False 
#             # request.session[f'system_prompt_{session_id}'] = system_prompt
#             # request.session[f'emergencyResponse_{session_id}'] = EmergencyResponse
#             # request.session[f'supportedFeatures_{session_id}'] = supportedFeatures
            
#             redis_set(session_id, f'system_prompt_{session_id}', system_prompt)
#             redis_set(session_id, f'emergencyResponse_{session_id}', EmergencyResponse)
#             redis_set(session_id, f'supportedFeatures_{session_id}', supportedFeatures)
            
#             # is_evaa = True
#             # request.session[f'is_evaa_{session_id}'] = is_evaa
#             redis_set(session_id, f'is_evaa_{session_id}', is_evaa)
            
            
#             # chat_history = request.session.get(chat_history_key, [])
#             chat_history = redis_get(session_id, chat_history_key) or []
            

#             if not chatSource:
#                 chatSource = 'WebChat'
#             if not chatBotAvatarPath:
#                 chatBotAvatarPath = 'https://prodaichatbotstorage.blob.core.windows.net/001-master/icons/AVATAR_NO%20BG.png'

            
#             return render(request, f"{file_name}", {
#                 'session_id': session_id,
#                 'practice_id': id,
#                 "token": token,
#                 'path': path,
#                 'customer_id': customer_id,
#                 'user_id': user_id,
#                 'chatbot_settings_obj': chatbot_settings_obj,
#                 "userMessageBackColor": userMessageBackColor,
#                 "sendMessageColor": sendMessageColor,
#                 "chatbotHeaderColour": chatbotHeaderColour,
#                 "load_calendar": calendar,
#                 "welcome_message": welcome_message,
#                 "show_welcome_message": show_welcome_message,
#                 "query_placeholder": query_placeholder,
#                 "suggestions": suggestions,
#                 "chat_source": chatSource,
#                 "chatBotAvatarPath": chatBotAvatarPath,
#                 "chat_history": chat_history,
#                 "startIconPosition": startIconPosition,
#                 "cardTitle": cardTitle,
#                 "backColor": backColor,
#                 "chatBotMessageBackColor": chatBotMessageBackColor,
#                 "sessionMessagesList":json_str,
#                 "issessionMessagesPresent":issessionMessagesPresent,
#                 "isInsuranceReqforApptBooking":isInsuranceReqforApptBooking,
#                 "isAcceptInsurance":isAcceptInsurance,
#                 "showExternalSourcesWhileResponding":showExternalSourcesWhileResponding,
#                 "selfInsurancePolicyText":selfInsurancePolicyText,
#                 "is_evaa":is_evaa
#             })
#         else:
#             return HttpResponse(f"The Practice {id} is not available")
#     else:
#         # return HttpResponse(f"{status_code} , {file_name}")
#         return HttpResponse(f"The Practice {id} is not available")





# @never_cache
# def home_practice(request, env, base, id):
#     print(type(id))
#     path = request.path
#     error_logger.error(f"=====================================================================================================", exc_info=True)
#     error_logger.error(f"Path visited here {path}", exc_info=True)
#     error_logger.error(f"===================================================================================================", exc_info=True)
#     print(" Path here :: QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", path)
#     print(" ENV :: QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", env)
#     print("QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", base)
#     print("QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", id)

#     # ip, is_routable = get_client_ip(request)
#     # print("visitor IP address is :::::::::: ", ip , is_routable)

#     ip1 = request.META.get('REMOTE_ADDR')
#     print("visitor IP address is :::::::::: ", ip1)

#     # website_id = request.path.split('/')[2]

# #================================================================================================build 1.3
#     website_id = request.path.split('/')[-1]
#     print("Website ID here : QQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQQ", website_id)

# #================================================================================================build 1.3

#     request.session['website_id'] = website_id  # Store website ID in session
#     chat_source_id = request.GET.get('cs')
#     # Modify session key
#     session_id_key = f"session_id_{website_id}"
#     chat_history_key = f"history_{website_id}"

#     print(f"Step passed number : 1")
#     if base in ["static", "media"] or "." in base:
#         return HttpResponse("Invalid base parameter.", status=400)
#     request.session['practices_dictionary'] = {}
#     token = get_auth_maximEyes_credentials(path, request)
#     # print("token :::::::::::::::::::: ",token)
#     user_id = "5"
#     customer_id = "0"


#     print(f"Step passed number : 2")


#     # # session_id = request.session.get(session_id_key)
#     # session_id = redis_get(session_id_key, 'value')

#     # print(f"session id in home practice 1 redis : {session_id}")
#     # isReset = request.session.get("isReset", False)

#     # if not session_id or isReset is True:
#     #     request.session["isReset"] = False
#     #     session_id = str(uuid.uuid4())
#     #     request.session[session_id_key] = session_id

#     #     redis_set(session_id_key, 'value', session_id)
    
#     #     print(f"New session id created: {session_id}")


# # ======================================= working session changes -=========================================================

#     # Get browser context from request - this should be provided by the frontend
#     browser_context = request.GET.get('browser_context')
    
#     # Create Redis keys for session management with improved fallback handling
#     if browser_context:
#         redis_context_key = browser_context
#     else:
#         # Fallback: use a combination of website_id and a simple identifier
#         # This helps maintain some session continuity even without browser_context
#         redis_context_key = f"fallback_{website_id}"
    
#     # Retrieve existing session information from Redis
#     session_id = redis_get(redis_context_key, session_id_key)
#     stored_bot_id = redis_get(redis_context_key, f"bot_id_{website_id}")
#     session_timestamp = redis_get(redis_context_key, f"timestamp_{website_id}")
#     isReset = request.session.get("isReset", False)
    
#     # Check if session has expired (configurable timeout from config.py)
#     current_time = time.time()
#     session_expired = False
#     if session_timestamp:
#         try:
#             session_age = current_time - float(session_timestamp)
#             if session_age > 120:
#                 session_expired = True
#                 print(f"Session expired: {session_age/60:.1f} minutes old (timeout: {1800/60} minutes), creating new session")
#                 # Clean up expired session data
#                 redis_delete(redis_context_key, session_id_key)
#                 redis_delete(redis_context_key, f"bot_id_{website_id}")
#                 redis_delete(redis_context_key, f"timestamp_{website_id}")
#                 session_id = None
#                 stored_bot_id = None
#         except (ValueError, TypeError):
#             print(f"Invalid session timestamp: {session_timestamp}, treating as expired")
#             session_expired = True
#             session_id = None
#             stored_bot_id = None

#     print(f"Step passed number : 3")
#     # Determine if a new session should be created based on the four conditions:
#     # 1. New session if user opens in a new browser window (different browser_context)
#     # 2. New session if user switches to a different bot (different website_id/bot)
#     # 3. Same session if user opens the same bot in a new tab (same browser_context + same bot)
#     # 4. New session if existing session has expired (30+ minutes old)
    
#     create_new_session = False
    
#     if isReset is True:
#         # Reset requested - always create new session
#         create_new_session = True
#         print(f"Creating new session: Reset requested")
#     elif session_expired:
#         # Session has expired (30+ minutes old)
#         create_new_session = True
#         print(f"Creating new session: Previous session expired")
#     elif not session_id:
#         # No existing session found
#         create_new_session = True
#         print(f"Creating new session: No existing session found for context: {redis_context_key}")
#     elif stored_bot_id and stored_bot_id != website_id:
#         # Different bot - create new session
#         create_new_session = True
#         print(f"Creating new session: Different bot (stored: {stored_bot_id}, current: {website_id})")
#     else:
#         # Same browser context and same bot - reuse session
#         print(f"Reusing existing session: {session_id} for bot: {website_id}, browser_context: {browser_context}")

#     print(f"Step passed number : 4")
#     if create_new_session:
#         # Generate new session ID
#         session_id = str(uuid.uuid4())
#         request.session["isReset"] = False  # Reset the flag
#         request.session[session_id_key] = session_id
        
#         # Store session, bot context, and timestamp in Redis using browser context as key
#         redis_set(redis_context_key, session_id_key, session_id)
#         redis_set(redis_context_key, f"bot_id_{website_id}", website_id)
#         redis_set(redis_context_key, f"timestamp_{website_id}", str(current_time))
        
#         print(f"Created new session: {session_id} for bot: {website_id}, browser_context: {browser_context}, redis_key: {redis_context_key}")
#     else:
#         # Use existing session and update timestamp to extend session life
#         request.session[session_id_key] = session_id
#         redis_set(redis_context_key, f"timestamp_{website_id}", str(current_time))
#         print(f"Using existing session: {session_id} for bot: {website_id}, browser_context: {browser_context}, redis_key: {redis_context_key}")

#     print(f"Step passed number : 5")

#     log_event(path, "Session ID assigned here :::: ", 2268, session_id)
#     status_code , flag , file_name , calendar, env_name = authenticate_practice(token, id)

#     print(f"Correct Environment Name from API: {env_name}")


# #=======================================================================================
#     # Redirect logic
#     if env != env_name:  # If env in URL doesn't match the correct env_name from API
#         corrected_url = f"/{env_name}/{base}/{id}"
#         print(f"Redirecting to: {corrected_url}")
#         return redirect(corrected_url, permanent=True)
# #=======================================================================================

#     print(f"Step passed number : 6")


#     if status_code == 200:
#         if flag == True:
#             # chat_history = request.session.get(chat_history_key, [])
#             chat_history = redis_get(session_id, chat_history_key) or []
            
            
#             status , chatbot_settings_obj = get_bot_theme(token , id , chat_source_id,session_id) 
#             print(f"Step passed number : 7")
#             print("chatbot_view here ::::::: ",chatbot_settings_obj)     
#             print("Session Id is--------------------------------------------------------------------------------------------------",session_id)
#             sendMessageColor = chatbot_settings_obj['sendMessageColor']
#             userMessageBackColor = chatbot_settings_obj['userMessageBackColor']
#             chatbotHeaderColour = chatbot_settings_obj['chatbotHeaderColour']
#             welcome_message = chatbot_settings_obj['welcomeMessage']
#             show_welcome_message = chatbot_settings_obj['showWelcomeMessage']
#             query_placeholder = chatbot_settings_obj['placeHodlerText']
#             suggestions = chatbot_settings_obj['suggestions']
#             chatBotAvatarPath = chatbot_settings_obj['chatBotAvatarPath']
#             startIconPosition = chatbot_settings_obj['startIconPosition']
#             cardTitle = chatbot_settings_obj['cardTitle']
#             backColor = chatbot_settings_obj['backColor']
#             chatBotMessageBackColor = chatbot_settings_obj['chatBotMessageBackColor']
#             system_prompt = chatbot_settings_obj['systemPrompt']
#             chatSource = chatbot_settings_obj['chatSource']


#             print("System_prompt :::::::::::::::::::: ", system_prompt)

#             sessionMessagesList = chatbot_settings_obj['sessionMessagesList']
#             issessionMessagesPresent = chatbot_settings_obj['issessionMessagesPresent']
#             supportedFeatures = chatbot_settings_obj['supportedFeatures']
#             isInsuranceReqforApptBooking = supportedFeatures['CB_INSURANCE_REQ_APPT']
#             isAcceptInsurance = supportedFeatures['CB_ACCEPT_INSURANCE_DETAILS']

        
#             # EmergencyResponse = chatbot_settings_obj['emergencyResponse']
#             # emergencyTriage = chatbot_settings_obj["emergencyTriage"]
#             emergencyTriage = chatbot_settings_obj.get("emergencyTriage", "")
#             EmergencyResponse = chatbot_settings_obj.get("emergencyResponse", "")
#             selfInsurancePolicyText = chatbot_settings_obj.get("selfInsuredPolicy", "")
            
#             DEFAULT_EMERGENCY_TRIAGE = "NA"
#             DEFAULT_EMERGENCY_RESPONSE = "Looks like it's an emergency. Please call 911 or go to the nearest emergency room."
#             DEFAULT_SELF_INSURANCE_POLICY_TEXT = "You've indicated that you do not have active vision or medical insurance. Please be prepared to pay in full at the time of your visit. If you do have insurance and would like us to verify your benefits, kindly provide your insurance details as soon as possible."

#             emergencyTriage = emergencyTriage if emergencyTriage else DEFAULT_EMERGENCY_TRIAGE
#             EmergencyResponse = EmergencyResponse if EmergencyResponse else DEFAULT_EMERGENCY_RESPONSE
#             selfInsurancePolicyText = selfInsurancePolicyText if selfInsurancePolicyText else DEFAULT_SELF_INSURANCE_POLICY_TEXT

#             # request.session[f'emergencyTriage_{session_id}'] = emergencyTriage
#             redis_set(session_id, f'emergencyTriage_{session_id}', emergencyTriage)
            
#             # showExternalSourcesWhileResponding = chatbot_settings_obj['showExternalSourcesWhileResponding']
#             showExternalSourcesWhileResponding = "yes"
        
#             if issessionMessagesPresent:
#                 json_str = json.dumps(sessionMessagesList)  # Converts Python objects to a JSON formatted string
#             else:
#                 json_str = None
#             # print("System prompt ::::::::::::::::::::::::::::::::::: ", system_prompt)
#             # print("EmergencyResponse Here ::::::::::::::::::::::::::::::::::: ", EmergencyResponse)
#             # print("Supported features ::::::::::::::::::::::::::::::::::: ", supportedFeatures)
#             is_evaa = chatbot_settings_obj['isEvaa']

#             if id == "hr4s":
#                 is_evaa = False 
#             # request.session[f'system_prompt_{session_id}'] = system_prompt
#             # request.session[f'emergencyResponse_{session_id}'] = EmergencyResponse
#             # request.session[f'supportedFeatures_{session_id}'] = supportedFeatures
            
#             redis_set(session_id, f'system_prompt_{session_id}', system_prompt)
#             redis_set(session_id, f'emergencyResponse_{session_id}', EmergencyResponse)
#             redis_set(session_id, f'supportedFeatures_{session_id}', supportedFeatures)
            
#             # is_evaa = True
#             # request.session[f'is_evaa_{session_id}'] = is_evaa
#             redis_set(session_id, f'is_evaa_{session_id}', is_evaa)
            
            
#             # chat_history = request.session.get(chat_history_key, [])
#             chat_history = redis_get(session_id, chat_history_key) or []
            

#             if not chatSource:
#                 chatSource = 'WebChat'
#             if not chatBotAvatarPath:
#                 chatBotAvatarPath = 'https://prodaichatbotstorage.blob.core.windows.net/001-master/icons/AVATAR_NO%20BG.png'

            
#             return render(request, f"{file_name}", {
#                 'session_id': session_id,
#                 'practice_id': id,
#                 "token": token,
#                 'path': path,
#                 'customer_id': customer_id,
#                 'user_id': user_id,
#                 'chatbot_settings_obj': chatbot_settings_obj,
#                 "userMessageBackColor": userMessageBackColor,
#                 "sendMessageColor": sendMessageColor,
#                 "chatbotHeaderColour": chatbotHeaderColour,
#                 "load_calendar": calendar,
#                 "welcome_message": welcome_message,
#                 "show_welcome_message": show_welcome_message,
#                 "query_placeholder": query_placeholder,
#                 "suggestions": suggestions,
#                 "chat_source": chatSource,
#                 "chatBotAvatarPath": chatBotAvatarPath,
#                 "chat_history": chat_history,
#                 "startIconPosition": startIconPosition,
#                 "cardTitle": cardTitle,
#                 "backColor": backColor,
#                 "chatBotMessageBackColor": chatBotMessageBackColor,
#                 "sessionMessagesList":json_str,
#                 "issessionMessagesPresent":issessionMessagesPresent,
#                 "isInsuranceReqforApptBooking":isInsuranceReqforApptBooking,
#                 "isAcceptInsurance":isAcceptInsurance,
#                 "showExternalSourcesWhileResponding":showExternalSourcesWhileResponding,
#                 "selfInsurancePolicyText":selfInsurancePolicyText,
#                 "is_evaa":is_evaa,
#                 # Session configuration for frontend
#                 "session_timeout_ms": 120000,  # 30 minutes in milliseconds
#                 "iframe_refresh_window_ms": 5000,  # 5 seconds in milliseconds
#             })
#         else:
#             return HttpResponse(f"The Practice {id} is not available")
#     else:
#         # return HttpResponse(f"{status_code} , {file_name}")
#         return HttpResponse(f"The Practice {id} is not available")
###############################################################################################################################


def home_dynamic(request):
    global path_var
    path_var = request.path
    request.session[f'session_id1'] = str(uuid.uuid4())
    session_id=request.session[f'session_id1'] 
    return render(request, "home_dynamic.html",{'session_id':session_id})
def home2(request):
    global path_var
    path_var = request.path
    request.session[f'session_id1'] = str(uuid.uuid4())
    session_id=request.session[f'session_id1'] 
    return render(request, "test.html",{'session_id':session_id})

##################################################################################################################


def chat_recieved(usermessage , sessionid , customer_id, chat_source,phone_number='',locationName='Main Clinic'):
    formatedPhoneNumb = str(phone_number).replace('-', '') if phone_number else ''  # Formats phone number if provided
    message = ""
    if usermessage:
        message = usermessage
        is_recieved = True
        is_sent = False
        _enqueue_chat_log_item(
            sessionid,
            {
                "SenderType": "Patient",
                "message": message,
                "sessionId": sessionid,
                "moduleName": sessionid,
                "isSent": is_sent,
                "isReceived": is_recieved,
                # "customerId": str(customer_id) if customer_id!=None else  "0",
                "customerId": str(customer_id),
                "LastChatSource": chat_source,
                "patientPhone": formatedPhoneNumb,
                "locationName": "Main Clinic",
                "OrganizationGuid": "ORG-GUID-123",
                "OrganizationName": "First Insight Trainers",
            },
        )
    


# def chat_sent(response, sessionid, customer_id, chat_source,phone_number='',locationName='',isEmergency=False, input_token=0, output_token=0):
def chat_sent(response, sessionid, customer_id, chat_source,phone_number='', input_token=0, output_token=0,locationName='Main Clinic',isEmergency=False,is_welcome=False):
# def chat_sent(response, sessionid , customer_id, chat_source):
    formatedPhoneNumb = str(phone_number).replace('-', '') if phone_number else ''  # Formats phone number if provided
    if not response:
        return
    message = response
    is_recieved = False
    is_sent = True

    if is_welcome:

        welcome_saved = redis_get(sessionid, f"welcome_saved_{sessionid}", False)

        if welcome_saved:
            return  # already saved once

        redis_set(sessionid, f"welcome_saved_{sessionid}", True)

    _enqueue_chat_log_item(
        sessionid,
        {
            "SenderType": "Chatbot",
            "message": message,
            "sessionId": sessionid,
            "moduleName": sessionid,
            "isSent": is_sent,
            "isReceived": is_recieved,
            # "customerId": str(customer_id) if customer_id!=None else  "0",
            "customerId": str(customer_id),
            "LastChatSource": chat_source,
            "LLM_TOKEN_IN": input_token,
            "LLM_TOKEN_OUT": output_token,
            "patientPhone": formatedPhoneNumb,
            "isEmergency": isEmergency,
            "locationName": "Main Clinic",
            "OrganizationGuid": "ORG-GUID-123",
            "OrganizationName": "First Insight Trainers",
        },
    )


def chat_history_api(path_var, token, request, session_id=None):

    # Drain BEFORE touching path_var. A non-string path used to crash on
    # .split and leave this visitor's queue in process memory forever.
    sessionIdVar = str(session_id or "").strip()
    data = _drain_chat_log_items(sessionIdVar)
    data = [
        item
        for item in data
        if isinstance(item, dict) and str(item.get("sessionId") or "") == sessionIdVar
    ]
    if not data:
        api_logger.info("CB_SaveChat skipped: no messages queued session=%s", sessionIdVar or "-")
        return

    try:
        path_var = _as_bot_path(path_var)
    except ValueError:
        api_logger.warning(
            "CB_SaveChat skipped: invalid path after drain session=%s",
            sessionIdVar or "-",
        )
        return
    if not path_var:
        api_logger.warning(
            "CB_SaveChat skipped: empty path after drain session=%s",
            sessionIdVar or "-",
        )
        return

    # The URL of the API you want to call
    # url = "https://aiassistant2.eyeclinic.ai:444/Chat" 
    url = f"{base_url}api/Home/CB_SaveChat"

    p = path_var.split('/')
    bot_id = p[-1] if p else ""

    headers = {
                    "Authorization" : f"Bearer {token}",
                    "chatbotid" : bot_id
              }

    is_Evvas = bool(redis_get(sessionIdVar, f"is_Evvas_{sessionIdVar}", False))
    from chat_bot.Helper.parent_assertion import get_bound_bot_user_guid
    from chat_bot.Helper.verified_patient import (
        bot_id_from_path,
        get_chat_logging_attribution,
    )
    # Only attach a parent-verified BotUserGuid; never one inferred from demographics.
    bot_user_guid = get_bound_bot_user_guid(sessionIdVar) or ""
    # Strip attacker-chosen customerId / patientPhone — only OTP-bound attribution.
    practice_label = p[-2] if len(p) >= 2 else ""
    attr = get_chat_logging_attribution(
        sessionIdVar, practice_label, bot_id=bot_id_from_path(path_var)
    )

    for item in data:
        item["Is_Evvas"] = is_Evvas
        item["BotUserGuid"] = bot_user_guid
        item["customerId"] = attr["customer_id"]
        item["patientPhone"] = attr["phone_number"]
        item["LLM_TOKEN_IN"] = int(item.get("LLM_TOKEN_IN") or 0)
        item["LLM_TOKEN_OUT"] = int(item.get("LLM_TOKEN_OUT") or 0)
    # Do not log chat payloads or Authorization headers (PHI / bearer tokens).
    api_logger.info(
        "chat_history_api(): saving %s messages bot_id=%s session=%s",
        len(data),
        bot_id,
        sessionIdVar,
    )
    response = None
    try:
        response = requests.post(url, json=data, headers=headers, timeout=60)
        if response.status_code == 401:
            # Extract the practice name from the path (e.g., /something/practice_name/...)
            practice = path_var.split('/')[2]
            # Get the token using the practice name and request
            token = get_welcomeform_token(practice, request)
            headers = {
                    "Authorization" : f"Bearer {token}",
                    "chatbotid" : bot_id
              }
            print("==================================inside chat_history_api=================================================CB_SaveChat is working!!!!")
            print("==================================inside chat_history_api=================================================CB_SaveChat is working!!!!")
            response = requests.post(url, json=data, headers=headers, timeout=60)
        else:
            print("===================================================================================CB_SaveChat is working!!!!")
        print("===================================================================================CB_SaveChat is working!!!!")
    except Exception as e:
        # Do not print exception text — CB_SaveChat body holds chat/PHI.
        api_logger.error("CB_SaveChat request failed: %s", type(e).__name__)
        return

    if response is None:
        print("CB_SaveChat failed: no response from API")
        return

    # Checking if the request was successful
    if response.status_code in (200, 201):  # 200 OK or 201 Created
        api_logger.info("CB_SaveChat ok status=%s messages=%s", response.status_code, len(data))
        # Stamp OTP authorship so homeSessionApi will not restore this transcript
        # for a later OTP identity on the same guest JWT.
        from chat_bot.Helper.verified_patient import mark_backend_transcript_owner

        mark_backend_transcript_owner(sessionIdVar, bot_id=bot_id)
    else:
        api_logger.error("CB_SaveChat failed status=%s", response.status_code)



def api_getCustomer_id(request,firstName,lastName,dob,phoneNumber,email):
    # global customer_id

    data = json.loads(request.body.decode('utf-8'))
    path_var = data.get('path', '')
    session_id = get_visitor_id_from_request(request) or "66af8813-cd41-4235-b9be-5712f6f96d6f"
    token = get_auth_maximEyes_credentials(session_id, path_var, request)
    # Do not print demographics (PHI).
    # The URL of the API you want to call
    url = f"{base_url}api/Home/CB_GetCustomerIdFromDetails" 

    p = path_var.split('/')
    bot_id = p[-1]

    headers = {
                    "Authorization" : f"Bearer {token}",
                    "chatbotid" : bot_id
              }
    
    # The list you want to send
    data = {
            "firstName": firstName,
            "lastName": lastName,
            "dob": dob,
            "phoneNumber": phoneNumber,
            "email": email
            }

    # Making the POST request
    # response = requests.post(url, json=data , headers=headers)
    response = requests.post(url, json=data , headers=headers)

    # Checking if the request was successful
    if response.status_code in (200, 201):  # 200 OK or 201 Created
        # Parsing the JSON response
        response_data = response.json()

        if response_data:
            customer_id = str(response_data.get("customerId"))
            # customer_id = response_data
            # Fixed key only — never interpolate client tab_id into session keys.
            request.session["customer_id"] = customer_id
            # data['customer_id']= response_data
            # data['user_id']= response_data
        else:
            api_logger.info("CB_GetCustomerIdFromDetails: no match")
    else:
        api_logger.error("CB_GetCustomerIdFromDetails failed status=%s", response.status_code)

def get_Customer_id(request,token,firstName,lastName,dob,phoneNumber,email):
    # global customer_id
    
    data = json.loads(request.body.decode('utf-8'))
    path_var = data.get('path', '')
    # token = data.get('token','')
    # tab_id = data.get('tab_id', '')
    # Do not print demographics (PHI).
    # The URL of the API you want to call
    url = f"{base_url}api/Home/CB_GetCustomerIdFromDetails" 
    
    p = path_var.split('/')
    bot_id = p[-1]
    
    headers = {
                    "Authorization" : f"Bearer {token}",
                    "chatbotid" : bot_id
              }
	      
    # The list you want to send
    data = {
            "firstName": firstName,
            "lastName": lastName,
            "dob": dob,
            "phoneNumber": phoneNumber,
            "email": email
            }
	    
    # Making the POST request
    # response = requests.post(url, json=data , headers=headers)
    response = requests.post(url, json=data , headers=headers)
    
    # Checking if the request was successful
    if response.status_code in (200, 201):  # 200 OK or 201 Created
        # Parsing the JSON response
        response_data = response.json()
	
        if response_data:
            customer_id = str(response_data.get("customerId"))
            # customer_id = response_data
            # request.session['customer_id'] = response_data
            return customer_id
            # data['customer_id']= response_data
            # data['user_id']= response_data
        else:
            api_logger.info("CB_GetCustomerIdFromDetails: no match")
	    
        # print("Response content:", response.text)
        # print("Status code:", response.status_code)
    else:
        api_logger.error("CB_GetCustomerIdFromDetails failed status=%s", response.status_code)

  

def get_practice_token(session_id, practice, request) -> str:
    """
        Get authentication token using vendor and account credentials.
    """
    from chat_bot.Helper.verified_patient import credentials_match_verified_identity

    auth_url = f"{base_url}Authenticate"
    vendor_list = _vendor_list_for_practice(session_id, practice)

    auth_payload = None
    try:
        for val in vendor_list or []:
            if val["vendorName"] == "WelcomeformAPI":
                auth_payload = val
                break 

    except Exception as e:
        error_logger.error(f"An error occurred: 1 {e}", exc_info=True)

    if auth_payload and not credentials_match_verified_identity(
        session_id, auth_payload.get("accountId")
    ):
        error_logger.error(
            "Token blocked: credential accountId does not match OTP-bound practice"
        )
        return "Authentication failed: practice mismatch"

    headers = {'Content-Type': 'application/json'}
    
    try:
        auth_response = requests.post(auth_url, json=auth_payload, headers=headers)
        auth_response.raise_for_status()

        # Handling plain text response
        token = auth_response.text.strip()
        if token:  # Check if the response contains a token
            # Never print bearer tokens into application logs.
            return token
        else:
            return "Failed to fetch token: Empty response"
    except requests.RequestException as e:
        return f"Authentication failed: {str(e)}"
    except Exception as e:
        return f"Unexpected error: {str(e)}"



def get_welcomeform_token(practice, request, session_id) -> str:
    from chat_bot.Helper.verified_patient import credentials_match_verified_identity

    auth_url = f"{base_url}Authenticate"

    vendor_list = _vendor_list_for_practice(session_id, practice)

    api_logger.info("Resolving welcomeform token for practice=%s session=%s", practice, session_id)

    if not vendor_list:
        error_logger.error("practices_dictionary is EMPTY or missing practice/bot binding")
        return None

    auth_payload = None

    for val in vendor_list:
        if val["vendorName"] == "WelcomeformAPI":
            auth_payload = val
            break

    if not auth_payload:
        error_logger.error("WelcomeformAPI payload not found")
        return None

    if not credentials_match_verified_identity(session_id, auth_payload.get("accountId")):
        error_logger.error(
            "Welcomeform token blocked: accountId does not match OTP-bound practice"
        )
        return None

    headers = {'Content-Type': 'application/json'}

    try:
        response = requests.post(auth_url, json=auth_payload, headers=headers)
        response.raise_for_status()

        api_logger.info("TOKEN API SUCCESS practice=%s", practice)

        return response.text

    except Exception as e:
        error_logger.error(f"Token API failed: {e}", exc_info=True)
        return None
    

def mark_session_complete(request, session_guid, path, ip_address="", geo_location="", is_session_complete=True):
    practice = path.split('/')[-2]
    session_id = get_visitor_id_from_request(request)
    bearer_token = get_practice_token(session_id, practice, request)

    url = f"{base_url}api/Home/CB_MarkSessionComplete"

    payload = {
        "sessionGuid": session_guid,
        "ipAddress": ip_address,
        "geoLocation": geo_location,
        "isSessionComplete": is_session_complete
    }

    headers = {
        "Authorization": f"Bearer {bearer_token}",
        "Content-Type": "application/json"
    }

    try:
        response = requests.post(url, json=payload, headers=headers)
        response.raise_for_status()

        try:
            from chat_bot.Helper.verified_patient import clear_verified_identity
            from chat_bot.Helper.parent_assertion import clear_verified_bot_user

            # End-of-chat must drop OTP / EVAA ownership — guest JWT survives in shared browsers.
            clear_verified_identity(session_id)
            clear_verified_bot_user(session_id)
            redis_delete(session_id, f"history_{session_id}")
            redis_delete(session_id, f"step{session_id}")
            redis_delete(session_id, f"step_{session_id}")
        except Exception as e:
            error_logger.error(f"Redis cleanup failed: {e}")

        return response.json()

    except requests.exceptions.RequestException as e:
        # Never return str(e) — requests exceptions embed the backend host/URL.
        error_logger.error(
            "Session marking failed inside mark_session_complete: %s",
            type(e).__name__,
            exc_info=True,
        )
        return {"error": "Failed to mark session complete."}




# from rest_framework.permissions import AllowAny
# from rest_framework.views import APIView
# from rest_framework.response import Response
# from rest_framework_simplejwt.tokens import AccessToken
# import uuid
# from django.contrib.auth.models import User

# @csrf_exempt
class AnonymousTokenView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        from chat_bot.Helper.chat_limits import anonymous_token_rate_limited

        # Unauthenticated minting must be IP-throttled — otherwise chat_rate_limited
        # keyed only on visitor_id is bypassed by reminting forever.
        if anonymous_token_rate_limited(request=request):
            return Response(
                {"error": "Too many token requests. Please wait a moment."},
                status=429,
            )

        try:
            # Only execute this inside request, never on import
            guest_user, created = User.objects.get_or_create(username='guest_user')
        except Exception as e:
            return Response({"error": f"Failed to get or create guest user: {str(e)}"}, status=500)

        token = AccessToken.for_user(guest_user)
        # Always mint visitor_id server-side. Never copy a caller-supplied session_id
        # into the claim — that lets anyone who learns a UUID hijack that chat session.
        token['visitor_id'] = str(uuid.uuid4())

        return Response({"token": str(token)})





# @csrf_exempt
@api_view(["POST"])
@permission_classes([IsAuthenticated])
# @with_langtrace_root_span()
def chatbot_view(request):
    global CachedLocation
    if request.method == "POST":
        from chat_bot.Helper.chat_limits import (
            chat_rate_limited,
            truncate_chat_input,
        )

        data = json.loads(request.body.decode('utf-8'))
        user_input = truncate_chat_input(data.get('input', ''))
        save_only = data.get('save_only', False)
        # global session                 ############ cahnges
            
        session_id = get_visitor_id_from_request(request)
        print("Visitor ID from token:", session_id) 
        
        if not session_id:
            session_id = "66af8813-cd41-4235-b9be-5712f6f96d6f"

        # Drop OTP-linked PHI if the guest JWT outlived the verified identity.
        from chat_bot.Helper.verified_patient import ensure_visitor_phi_scope

        ensure_visitor_phi_scope(session_id)

        # Guest tokens are free — throttle by visitor and client IP (visitor_id is remintable).
        if not save_only and chat_rate_limited(session_id, request=request):
            return JsonResponse(
                {"error": "Too many chat requests. Please wait a moment."},
                status=429,
            )
        
        # session_id = data.get('session_id', '')
        browser_context = data.get('browser_context', '')
        website_id = data.get('website_id', '')
        print(f"Session ID in chatbot_view: {session_id}")
        print(f"Browser context in chatbot_view: {browser_context}")
        print(f"Website ID in chatbot_view: {website_id}")
        session = session_id
        practice = data.get('practice', '')
        path = data.get("path",'')
        welcome_message = data.get('welcome_message', '')
        locationName = data.get('locationName', '')
        if locationName is not None and locationName.strip() != '':
            CachedLocation = locationName
        # delay log starts
        log_event(path, "function name : chatbot_view", 2281, session_id)
        # log_event(path, "Started : chatbot_view")
        
        
        # Slot 1 — resolve MaximEyes bearer server-side; never trust a client-supplied token
        path_var = data.get("path",'')
        token = ''
        try :
            token = get_auth_maximEyes_credentials(session_id, path_var, request)
            load_calendar = data.get("load_calendar",'')
            chat_source = data.get("chat_source",'')
        except Exception as e:
            error_logger.error(
                "Chatbot View slot 1: %s", type(e).__name__, exc_info=True
            )
        
        practice = path_var

        # Chat logging attribution: never trust request customer_id / phone_number.
        from chat_bot.Helper.verified_patient import (
            bot_id_from_path,
            get_chat_logging_attribution,
        )
        _practice_label = (
            path_var.split("/")[-2]
            if path_var and "/" in path_var
            else (path_var or "")
        )
        _attr = get_chat_logging_attribution(
            session_id, _practice_label, bot_id=bot_id_from_path(path_var)
        )
        phone_number = _attr["phone_number"]
        customer_id = _attr["customer_id"]
        
        # Slot 2 :
        try :
            chatbot_settings_obj = data.get("chatbot_settings_obj")
            # Do not print chatbot_settings_obj (welcome/suggestion copy).
        except Exception as e:
            error_logger.error(
                "Chatbot View slot 2: %s", type(e).__name__, exc_info=True
            )
    

        tab_id = data.get('tab_id', '')  # Capture the tab_id from the request
        feedback_initiated = data.get('feedback_initiated', 0) 
        
        try:
            # request.session['STEP']
            step = redis_get(session_id, "STEP")
            print(f"Session step newly sett :::::::::::::::::::::::::::::::::::::::::::::::::::::: {step}")
        except: 
            # request.session['STEP'] = "START" 
            redis_set(session_id, 'STEP', "START")
            step = redis_get(session_id, "STEP")
            print(f"Session step newly sett :::::::::::::::::::::::::::::::::::::::::::::::::::::: {step}")


        try:
            # print(request.session.get(f"step{session_id}"))
            print(f"Session ID here :::: {session_id}")
            request.session[f"step{session_id}"]
            # redis_get(session_id, f"step{session_id}")
        except Exception as e:
            print('excepting', e)
            redis_set(session_id,f"step{session_id}", 'start')
            redis_set(session_id,f"step_{session_id}", 'start11')
            step_ = redis_get(session_id, f"step{session_id}")
            
            # request.session[f"step{session_id}"]='start'
            # request.session[f"step_{session_id}"]='start11'
            # chat_sent(welcome_message ,session_id , customer_id, chat_source)          ############ changes
            # chat_history_api(path_var , token) 
            print("session step at 2059 :::::::::::::::",step_)
        


        def history_call():
            log_event(path, "Inside 4 : chatbot_view", 2281, session_id)
            
            try:
                # if request.session[f"step{session_id}"] == 'start':
                # if request.session[f"step{session_id}"] == 'start' and request.session[f"step_{session_id}"]=='start11':
                step_ = redis_get(session_id, f"step{session_id}")
                step_1 = redis_get(session_id, f"step_{session_id}")
                print(f"Session step at 2060 ::::::::::::::: {step_} and {step_1} for {session_id}")
                
                if step_ == 'start' and step_1=='start11':
                    update_chat_history(request, session_id, "assistant", welcome_message)
                    chat_sent(welcome_message, session_id, customer_id,chat_source,phone_number,0,0,CachedLocation,is_welcome=True)  # Send welcome message
                                        
                    # Use threading to handle chat_history_api asynchronously in the background
                    history_thread = threading.Thread(target=chat_history_api, args=(path_var, token, request, session_id))
                    history_thread.start()  # Start the thread for the chat history API call
                    api_event.clear()
                    
                    print(f"Chat history API call initiated in a separate thread.")
                
            except Exception as e:
                error_logger.info("Exception at 2065", e)

            log_event(path, "Inside 5 : chatbot_view", 2281, session_id)

            history = get_chat_history(session_id)  # Fetch chat history

            log_event(path, "Inside 6 : chatbot_view", 2281, session_id)

            try:
                update_chat_history(request, session_id, "user", user_input)
                chat_recieved(user_input, session_id, customer_id, chat_source,phone_number,CachedLocation)  # Process the received chat
                
                # Optionally, you can start another thread here for chat history API call if needed
                history_thread2 = threading.Thread(target=chat_history_api, args=(path_var, token, request, session_id))
                history_thread2.start()
                api_event.clear()

            except Exception as e:
                # Do not print/return exception text — may embed user_input chat PHI.
                error_logger.error(
                    "chatbot_view history_call failed: %s",
                    type(e).__name__,
                    exc_info=True,
                )
                return JsonResponse(
                    {"response": "Error calling history API"},
                    status=500,
                )

            log_event(path, "Inside 7 : chatbot_view - chat history api", 2281, session_id)

        history_call()

        if save_only:
            print("SAVE ONLY MODE - message saved, LLM skipped")
            return JsonResponse({"response": ""})  
        
        user=UserProfile.objects.filter(session_id=session_id)  
        if not user:
           UserProfile.objects.create(session_id=session_id)
           from chat_bot.Helper.verified_patient import touch_visitor_phi_lifetime

           touch_visitor_phi_lifetime(session_id)
           print('user_create',session_id)

        try:
            if feedback_initiated == 1 and user_input.lower().strip() in ["no", 'n']:
                try:
                    marking = mark_session_complete(request, session_id, practice)
                    print(f"Session marked completed successfull :::::::::::::::::::::::::::::::::::::: Response :: {marking}")
                    log_event(path, f"mark_session_complete call complted ::: {marking}", 2955, session_id)
                except Exception as e:
                    print(f"Session marking failed :::::::::::::::::::::::::::::::::::::::::::::::::: {e}")
                    error_logger.error("Session marking failed",e)

                print("####################feedback initiated at 2091 ##########################")
                return JsonResponse({"response": "feedback initiated"})
            else:
                print("####################feedback does not initiated  ##########################")

        except Exception as e:
            error_logger.error("error at 2086",e)
            
        

        

        # ToDo: Akash to code here 10/05/2024
        # if user_input=='book appointment' and practice=='g7er':
        print('akash practice==' + practice)
        # if user_input=='book appointment' and practice=='/REMOVED_WELCOMEFORM_SECRET/g7er':
        resp1 = 'none'
        response = (
            "I'm sorry, I'm having trouble processing your request right now. "
            "Please try again in a moment."
        )
        answer = response
        intent = "none"
        user_info_dict = {}
        input_token = 0
        output_token = 0
        try :
            print(f"PATH gone here ---------------------------------------------------------------------------->>>>>{path}")
            print(f"Session ID in chatbot_view: 2 {session_id}")
            response, resp1= get_information(user_input, request, session_id, path)
            # Never log raw get_information payloads (UserInfo / answer are PHI).
            error_logger.info(
                "get_information completed session=%s practice=%s",
                session_id,
                practice,
            )
        except Exception as e:
            error_logger.error(
                "An error occurred in get_information: %s",
                type(e).__name__,
                exc_info=True,
            )
        
        try:
            # response = json.loads(response)
        
            # if request.session.get(f"is_evaa_{session_id}"):
            
            isEvaa = redis_get(session_id, f"is_evaa_{session_id}")
            if isEvaa:
                response = json.loads(response)
                # Do not print UserInfo / answer — PHI in C:\logs copies.
                intent = response["UserIntent"][0]
                user_info_dict = response["UserInfo"]
                answer = response["answer"]
                
            else:
                intent = "none"
                answer = response if response is not None else answer

            # request.session[f'intent_{session_id}'] = intent
            redis_set(session_id, f'intent_{session_id}', intent)

            # Do not print user_info_dict — names/DOB/phone/email (PHI).
        except Exception as e:
            error_logger.error(
                "chatbot_view response parse error: %s",
                type(e).__name__,
                exc_info=True,
            )
            intent = intent or "none"
            answer = answer if answer else response
        
        try:
            # Only these UserProfile columns may be written from model UserInfo.
            # key_mapping.get(key, key) previously passed through arbitrary keys
            # (including id / session_id) into update(**)/create(**).
            userinfo_allowed_fields = frozenset({
                'FirstName',
                'LastName',
                'DateOfBirth',
                'PhoneNumber',
                'Email',
                'PreferredDateOrTime',
                'location_selected',
                'provider_selected',
                'appointment_reason_selection',
            })
            key_mapping = {
                'first_name': 'FirstName',
                'last_name': 'LastName',
                'dob': 'DateOfBirth',
                'phone_number': 'PhoneNumber',
                'email': 'Email',
                'preferred_date_or_time': 'PreferredDateOrTime',
                'location_selected': 'location_selected',
                'provider_selected': 'provider_selected',
                'appointment_reason_selection': 'appointment_reason_selection',
                'FirstName': 'FirstName',
                'LastName': 'LastName',
                'DateOfBirth': 'DateOfBirth',
                'PhoneNumber': 'PhoneNumber',
                'Email': 'Email',
                'PreferredDateOrTime': 'PreferredDateOrTime',
            }

            # Default value for null fields
            default_value = 'na'

            if isinstance(user_info_dict, str):
                user_info_dict = json.loads(user_info_dict)
            if not isinstance(user_info_dict, dict):
                user_info_dict = {}

            # Validate and normalize the input data
            log_event(path, "Normalization started", 2495, session_id)
            normalized_data = {}
            for key, value in user_info_dict.items():
                actual_key = key_mapping.get(key)
                if actual_key is None or actual_key not in userinfo_allowed_fields:
                    continue
                if value is None:
                    normalized_data[actual_key] = default_value
                else:
                    normalized_data[actual_key] = value

            log_event(path, "Normalization completed", 2502, session_id)

            # Update or create the user profile — session_id always from the visitor JWT.
            from chat_bot.Helper.verified_patient import touch_visitor_phi_lifetime

            user_data = UserProfile.objects.filter(session_id=session_id)
            if user_data.exists():
                if normalized_data:
                    user_data.update(**normalized_data)
                    touch_visitor_phi_lifetime(session_id)
                log_event(path, "User profile updated", 2510, session_id)
            else:
                UserProfile.objects.create(session_id=session_id, **normalized_data)
                touch_visitor_phi_lifetime(session_id)
                log_event(path, "User profile created", 2512, session_id)

        except Exception as e:
            # Never print/log exception text here — may embed UserInfo / demographics.
            error_logger.error(
                "UserProfile normalize/update failed: %s",
                type(e).__name__,
                exc_info=True,
            )

        try:
            user_data = UserProfile.objects.filter(session_id=session_id).values(
                'location_selected', 'provider_selected', 'appointment_reason_selection', 
                'DateOfBirth', 'FirstName', 'LastName', 'Email', 'PhoneNumber', 'PreferredDateOrTime'
            ).first()
            # Do not log UserProfile rows — PHI.

# --------------------------------------------------------------------------------------------------------------------------------------------
# --------------------------------------------------------------------------------------------------------------------------------------------
# --------------------------------------------------------------------------------------------------------------------------------------------
        except Exception as e:
            error_logger.error(
                "UserProfile read failed: %s", type(e).__name__, exc_info=True
            )
        try:

            # intent = request.session[f'intent_{session_id}']
            intent = redis_get(session_id, f'intent_{session_id}') or intent or "none"

            if user_data:
                user_data['intent'] = intent
        except Exception as e:
            error_logger.error(
                "Intent attach failed: %s", type(e).__name__, exc_info=True
            )

        try:
            tokens_count = redis_get(session_id, f"token_values_{session_id}") or {}

            input_token = tokens_count.get("input_tokens", input_token)
            output_token = tokens_count.get("output_tokens", output_token)
            error_logger.info(
                "chatbot_view tokens session=%s in=%s out=%s",
                session_id,
                input_token,
                output_token,
            )
        except Exception as e:
            error_logger.error(
                "chatbot_view token read failed: %s",
                type(e).__name__,
                exc_info=True,
            )

        intent = intent or "none"

        intent_mapping = {
            'book appointment': {
                "custom_message": "book appointment - Please fill the form below",
                "special_flag": None,
                "with_tokens": True,
                "is_emergency": False
            },
            'insurance updates': {
                "custom_message": "Please fill the form below",
                "special_flag": None,
                "with_tokens": True,
                "is_emergency": False
            },
			 'hand_off_to_human': {
                "custom_message": "hand_off_to_human",
                "special_flag": None,
                "with_tokens": True,
                "is_emergency": False
            },
            'taking_confirmation': {
                "custom_message": "taking_confirmation",
                "special_flag": None,
                "with_tokens": True,
                "is_emergency": False
            },
            'emergency': {
                "custom_message": "emergency - Please fill the form below",
                "special_flag": "emergency",
                "with_tokens": True,
                "is_emergency": True
            },
            'appointment status': {
                "custom_message": "appointment status - Please fill the form below",
                "special_flag": "ApptStatusFlag",
                "with_tokens": True,
                "is_emergency": False
            },
            'confirm appointment': {
                "custom_message": "confirm appointment - Please fill the form below",
                "special_flag": None,
                "with_tokens": False,  # No tokens used
                "is_emergency": False
            },
            'cancel appointment': {
                "custom_message": "cancel appointment- Please fill the form below",
                "special_flag": None,
                "with_tokens": True,
                "is_emergency": False
            },
            'optical order': {
                "custom_message": "optical order - Please fill the form below",
                "special_flag": None,
                "with_tokens": True,
                "is_emergency": False
            },
            'reschedule': {
                "custom_message": "reschedule appointment- Please fill the form below",
                "special_flag": None,
                "with_tokens": True,
                "is_emergency": False
            }
        }


        for key, config in intent_mapping.items():
            if key in str(intent).lower() and (key not in ['book appointment', 'emergency'] or load_calendar):
                return process_intent(
                    intent_key= key,
                    # intent_key=key,
                    custom_message=config["custom_message"],
                    session_id=session_id,
                    user_data=user_data,
                    request=request,
                    answer=answer,
                    customer_id=customer_id,
                    chat_source=chat_source,
                    phone_number=phone_number,
                    input_token=input_token,
                    output_token=output_token,
                    path_var=path_var,
                    token=token,
                    special_flag=config.get("special_flag"),
                    is_emergency=config.get("is_emergency", False),
                    with_tokens=config.get("with_tokens", True)
                )




        try:
            # tokens_count = request.session.get(f"token_values_{session_id}") 
            tokens_count = redis_get(session_id, f"token_values_{session_id}")
            
            input_token = tokens_count['input_tokens']
            output_token = tokens_count['output_tokens']
            error_logger.info(
                "chatbot_view final tokens session=%s in=%s out=%s",
                session_id,
                input_token,
                output_token,
            )
        except Exception as e:
            error_logger.error(
                "chatbot_view final token read failed: %s",
                type(e).__name__,
                exc_info=True,
            )
            

        if response=='Agent stopped due to iteration limit or time limit.':
            # response=handle_user_input(request,user_input,history,practice)
            if response=='Agent stopped due to iteration limit or time limit.':
                response="I'm sorry, I didn't understand that. <br> Please clarify your query so I can assist you better."
        # UserProfile.objects.filter(session_id=session_id).update(state=request.session[f"step{session_id}"])
        
        step = redis_get(session_id, f"step{session_id}")
        UserProfile.objects.filter(session_id=session_id).update(state=step)

        ChatHistory.objects.create(
            session_id=session_id,
            user_input=user_input,
            bot_response=str(response)
        )
       
        response=str(response)
        # Do not print response/answer — chat text and demographics (PHI).
        try:
            # chat_sent(answer ,session_id , customer_id, chat_source)          ############ changes
            chat_sent(answer ,session_id , customer_id, chat_source,phone_number,input_token, output_token,CachedLocation)
            # await chat_history_api(path_var , token)
            # asyncio.gather(chat_history_api(path_var, token))  
            history_thread2 = threading.Thread(target=chat_history_api, args=(path_var, token, request, session_id))
            history_thread2.start()
            api_event.clear()                           ############ changes
        
        except Exception as e :
            error_logger.error(
                "Error when passing data to chat_sent/chat_history_api: %s",
                type(e).__name__,
                exc_info=True,
            )
            return JsonResponse(
                {"response": "history api calling failed"},
                status=500,
            )
        
        try:
            #delay log 2
            log_event(path, "Responded Successfully from chatbot_view", 2500, session_id)

            # log_event(path, "Completed chatbot_view")
            try:
                answer = answer.split('|')[0]
            except Exception as e:
                pass
            try:
                return JsonResponse({"response": answer, "response1":resp1})
            except Exception as e:
                return JsonResponse({"response": answer})
        except:
            answer = "Sorry, Something went wrong please try again after some time."

            #delay log 3 
            # log_event(path, "Response Error from chatbot_view", 2503)
            # log_event(path, "Completed chatbot_view")
            return JsonResponse({"response": answer, "response1":resp1})



def process_intent(intent_key, custom_message, session_id, user_data, request, answer, customer_id, chat_source, phone_number,
                   input_token, output_token, path_var, token, special_flag=None, is_emergency=False, with_tokens=True):
    # Do not error_log intent/answer/user_data — demographics and chat text (PHI).
    user_data['customMessage'] = custom_message
    user_data['control_msg'] = "one of 5"
    user_data['answer'] = answer
    user_data['intent'] = intent_key
    request.session[f'intent_{session_id}'] = "None"

    if special_flag:
        user_data[special_flag] = True

    try:
        error_logger.info(
            "process_intent tokens session=%s intent=%s in=%s out=%s",
            session_id,
            intent_key,
            input_token,
            output_token,
        )
        
        if intent_key == 'emergency':
            locationName = ''
            chat_sent(user_data['answer'], session_id, customer_id, chat_source, phone_number,
                      input_token, output_token, locationName, is_emergency)
        elif with_tokens:
            chat_sent(user_data['answer'], session_id, customer_id, chat_source, phone_number,
                      input_token, output_token)
        else:
            chat_sent(user_data['answer'], session_id, customer_id, chat_source, phone_number)

        history_thread = threading.Thread(target=chat_history_api, args=(path_var, token, request, session_id))
        history_thread.start()
        api_event.clear()

    except Exception as e:
        error_logger.error(
            "process_intent chat_sent/history failed intent=%s: %s",
            intent_key,
            type(e).__name__,
            exc_info=True,
        )
        return JsonResponse(
            {"response": "history api calling failed"},
            status=500,
        )

    response = json.dumps(user_data)
    return JsonResponse({"response": response})


def categorize_slots(open_slots):
    categorized_slots = {"Morning": [], "Afternoon": [], "Evening": []}
    
    for slot in open_slots:
        time_str = slot["displayTime"]  # Example: '08:00 AM'
        time_obj = datetime.strptime(time_str, "%I:%M %p")
        
        if time_obj.hour >= 8 and time_obj.hour < 12:
            categorized_slots["Morning"].append(slot)
        elif time_obj.hour >= 12 and time_obj.hour < 16:
            categorized_slots["Afternoon"].append(slot)
        else:
            categorized_slots["Evening"].append(slot)
    
    return categorized_slots



# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def get_optical_order_status_ui(request):
    if request.method == "POST":
        session_id = get_visitor_id_from_request(request)
        print("Visitor ID from token: book_appointment_ui", session_id) 
        
        data = json.loads(request.body.decode('utf-8'))
        open_slot_id = data.get('open_slot_id', '')
        patient_number = data.get('patient_number', '')  # Match the parameter name in Postman
        chat_source = data.get('chat_source', '')
        path = data.get('path','')
        practice = path.split('/')[-2]
        first_name = data.get('first_name', '')
        last_name = data.get('last_name', '')
        middle_name = data.get('middle_name', '')
        dob = data.get('dob', '')
        email = data.get('email', '')
        # Do not print patient_number / demographics — PHI.

        log_event(path, "Function call : get_optical_order_status_ui (file Name : views.py)", 151, session_id)

        if not patient_number:
            return JsonResponse({"response": "No Optical order data found for this patient (patient doesn't exist)."}, status=400)

        from chat_bot.Helper.supported_features import (
            CB_ALLOW_OPTICAL_ORDER_CHECKS,
            deny_unless_feature,
        )
        from chat_bot.Helper.verified_patient import (
            deny_unbound_patient,
            bot_id_from_path,
            get_chat_logging_attribution,
        )
        denied_feature = deny_unless_feature(
            session_id,
            CB_ALLOW_OPTICAL_ORDER_CHECKS,
            bot_id=bot_id_from_path(path),
        )
        if denied_feature:
            return denied_feature
        denied = deny_unbound_patient(
            session_id, practice, patient_number, bot_id=bot_id_from_path(path)
        )
        if denied:
            return denied
        attr = get_chat_logging_attribution(
            session_id, practice, bot_id=bot_id_from_path(path)
        )
        customer_id = attr["customer_id"]
        phone_number = attr["phone_number"]

        # Construct the external API URL
        url = f"{base_url}api/Appointment/CB_GetOpticalOrderStatus?patientNumber={patient_number}"

        bearer_token =get_welcomeform_token(practice, request, session_id)
        headers = {
            "Authorization": f"Bearer {bearer_token}",
        }

        # Make the external API request
        response = requests.get(url, headers=headers)

        if response.status_code == 200:
            data = response.json()
            log_event(path, "Function call completed : get_optical_order_status (file Name : utils_main.py)", 163, session_id)

            if data:
                try:
                    resp = format_optical_order_response_sorted(data)
                    update_chat_history(request, session_id, "assistant", resp)
                    practice_token = get_practice_token(session_id,practice, request)
                    chat_sent(resp , session_id , customer_id, chat_source,phone_number)
                    history_thread = threading.Thread(target=chat_history_api, args=(path, practice_token, request, session_id))
                    history_thread.start()  # Start the thread for the chat history API call
                    api_event.clear()

                    return JsonResponse({"response": data})
                except Exception as e:
                    error_logger.error(
                        "get_optical_order_status_ui format error: %s",
                        type(e).__name__,
                        exc_info=True,
                    )
                    return JsonResponse({"error": "Error formatting response."}, status=500)
            else:
                resp = f"No Optical order status data found for user : {first_name} {last_name}.\n\n"
                resp += (
                    f"  - First Name: {first_name}\n"
                    f"  - last Name: {last_name}\n"
                    f"  - DOB: {dob}\n"
                    f"  - Phone Number: {phone_number}\n"
                    f"  - Email: {email}\n"
                    f"\n"
                )
                # Do not print resp — embeds name/DOB/phone/email (PHI).
                update_chat_history(request, session_id, "assistant", resp)
                practice_token = get_practice_token(session_id, practice, request)
                # chat_sent(resp , session_id , customer_id, chat_source)
                history_thread = threading.Thread(target=chat_history_api, args=(path, practice_token, request, session_id))
                history_thread.start()  # Start the thread for the chat history API call
                api_event.clear()
                return JsonResponse({"response": "No Optical order status data found for this user."})
        else:
            error_logger.error(
                "get_optical_order_status_ui upstream status=%s",
                response.status_code,
            )
            return JsonResponse(
                {"error": f"Error {response.status_code}: upstream request failed."},
                status=response.status_code,
            )

    else:
        return JsonResponse({"error": "Only GET requests are allowed."}, status=405)
                      

# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def save_user_ratings(request):

    logger.info('Inside save_user_ratings function')
    if request.method == "POST":
        
        session_id = get_visitor_id_from_request(request)
        data = json.loads(request.body.decode('utf-8'))
    
        feedback = data.get('feedback','')
        chat_source = data.get('chat_source','')
        path = data.get('path', '')
        # Do not print feedback / session / path — free-text feedback is PHI-adjacent.

        practice = path.split('/')[-2]
        from chat_bot.Helper.verified_patient import (
            bot_id_from_path,
            get_chat_logging_attribution,
        )
        attr = get_chat_logging_attribution(
            session_id, practice, bot_id=bot_id_from_path(path)
        )
        customer_id = attr["customer_id"]
        phone_number = attr["phone_number"]

        token=get_welcomeform_token(practice, request, session_id)
        practice_token = get_practice_token(session_id, practice, request)

        headers = {
        'Content-Type': 'application/json',
        'Authorization': f'bearer {token}',
        }

        json_data = {
            "customerId": customer_id,
            "sessionId": session_id,
            "rating": feedback
        }

        save_user_ratings_url = f"{base_url}api/Home/CB_SaveUserRatings_Evaas"
        try:
            ratings_response = requests.post(save_user_ratings_url, json=json_data, headers=headers)
            ratings_response.raise_for_status()
        except requests.exceptions.RequestException as e:
            error_logger.error(
                "save_user_ratings failed: %s", type(e).__name__, exc_info=True
            )
            return JsonResponse({"response": "Error in save user ratings"}, status=500)
        if ratings_response.status_code != 200:
            return JsonResponse({"response": f"Failed to get response. Status code: {ratings_response.status_code}"})
        try:
            response = ratings_response.text
            # Do not print ratings API body.

        except ValueError:
            return "Failed to parse locations response as JSON."
        
        user_feedback = feedback + "d"
        
        chat_recieved(user_feedback , session_id , customer_id, chat_source,phone_number)
        # chat_history_api(path, practice_token)
        history_thread = threading.Thread(target=chat_history_api, args=(path, practice_token, request, session_id))
        history_thread.start()  # Start the thread for the chat history API call
        api_event.clear()
        
        return JsonResponse({"response": response})
        # return response
    else:
        return JsonResponse({"response": "Method not allowed"}, status=405)
    

# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def save_bot_chats(request):
    global CachedLocation
    logger.info('Inside save_bot_chats function')
    if request.method == "POST":
        session_id = get_visitor_id_from_request(request)
        
        data = json.loads(request.body.decode('utf-8'))

        chat_source = data.get('chat_source','')
        message = data.get('message','')
        path = data.get('path', '')
        token = get_auth_maximEyes_credentials(session_id, path, request)
        practice = path.split('/')[-2]
        from chat_bot.Helper.verified_patient import (
            bot_id_from_path,
            get_chat_logging_attribution,
        )
        attr = get_chat_logging_attribution(
            session_id, practice, bot_id=bot_id_from_path(path)
        )
        customer_id = attr["customer_id"]
        phone_number = attr["phone_number"]
        locationName = data.get('locationName', '')
        if locationName is not None and locationName.strip() != '':
            CachedLocation = locationName
        # Do not print message text — chat PHI.

        try:
            # history.append({
            # "role": "assistant",
            # "content": message
            # })
            update_chat_history(request, session_id, "assistant", message)

            chat_sent(message,session_id , customer_id, chat_source,phone_number,0,0,CachedLocation)          ############ changes
            # chat_history_api(path , token)  
            history_thread = threading.Thread(target=chat_history_api, args=(path, token, request, session_id))
            history_thread.start()  # Start the thread for the chat history API call
            api_event.clear()                         ############ changes
            return JsonResponse({"response": "Chat saved successfuly"})
        except Exception as e :
            error_logger.error(
                "save_bot_chats failed: %s", type(e).__name__, exc_info=True
            )
            return JsonResponse({"response": "history api calling failed"}, status=500)

# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def save_user_chats(request):
    global CachedLocation
    logger.info('Inside save_user_chats function')
    if request.method == "POST":
        
        session_id = get_visitor_id_from_request(request)
        data = json.loads(request.body.decode('utf-8'))

        chat_source = data.get('chat_source','')
        message = data.get('message','')
        path = data.get('path', '')
        token = get_auth_maximEyes_credentials(session_id, path, request)
        practice = path.split('/')[-2]
        from chat_bot.Helper.verified_patient import (
            bot_id_from_path,
            get_chat_logging_attribution,
        )
        attr = get_chat_logging_attribution(
            session_id, practice, bot_id=bot_id_from_path(path)
        )
        customer_id = attr["customer_id"]
        phone_number = attr["phone_number"]
        locationName = data.get('locationName', '')
        if locationName is not None and locationName.strip() != '':
            CachedLocation = locationName
        # Do not print message text — chat PHI.

        try:
            # history.append({
            # "role": "assistant",
            # "content": message
            # })
            update_chat_history(request, session_id, "assistant", message)

            chat_recieved(message,session_id , customer_id, chat_source,phone_number,CachedLocation)          ############ changes
            # chat_history_api(path , token)  
            history_thread = threading.Thread(target=chat_history_api, args=(path, token, request, session_id))
            history_thread.start()  # Start the thread for the chat history API call
            api_event.clear()                         ############ changes
            return JsonResponse({"response": "Chat saved successfuly"})
        except Exception as e :
            error_logger.error(
                "save_user_chats failed: %s", type(e).__name__, exc_info=True
            )
            return JsonResponse({"response": "history api calling failed"}, status=500)

# @csrf_protect
# @csrf_exempt
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def get_customer_id_from_details(request):    
    print('Inside get_customer_id_from_details function')
    if request.method == "POST":
        
        session_id = get_visitor_id_from_request(request)
        print("Visitor ID from token:", session_id)

        from chat_bot.Helper.chat_limits import create_customer_rate_limited

        # OTP guests can still flood Redis / upstream — throttle by visitor + IP.
        if create_customer_rate_limited(session_id, request=request):
            return JsonResponse(
                {"error": "Rate limit exceeded. Try again later."},
                status=429,
            )
        
        data = json.loads(request.body.decode('utf-8'))

        path = data.get('path', '')
        practice = path.split('/')[-2]
        from chat_bot.Helper.verified_patient import (
            identity_matches_request,
            bind_verified_patient,
            get_otp_bound_lookup_fields,
            bot_id_from_path,
            sanitize_customer_lookup_response,
        )
        bot_id = bot_id_from_path(path)
        if not identity_matches_request(session_id, practice, data, bot_id=bot_id):
            return JsonResponse({"error": "OTP verification required."}, status=403)
        # Lookup/bind only with OTP-proved fields — ignore client demographics/contacts.
        bound = get_otp_bound_lookup_fields(session_id, practice, bot_id=bot_id)
        if not bound:
            return JsonResponse({"error": "OTP verification required."}, status=403)
        # token = get_welcomeform_token(practice, request)
        token = get_practice_token(session_id, practice, request)

        # # Validate practice in dictionary
        # if practice not in practices_dictionary:
        #     return JsonResponse({"error": "Practice not found in practices_dictionary"}, status=400)

        # practice_name = None
        # for val in practices_dictionary[f'{practice}']:
        #     if val["vendorName"] == "WelcomeformAPI":
        #         practice_name = val["accountId"]
        #         break

        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'bearer {token}'
        }
        
        payload = {
            "firstName": bound["first_name"],
            "lastName": bound["last_name"],
            "middleName": "",
            "dob": bound["dob"],
            "phoneNumber": bound["phone_number"],
            "email": bound["email"],
            "SessionID": session_id
        }
        
        # print('CB_GetCustomerIdFromDetails request is: %s', json.dumps(payload))

        url = f"{base_url}api/Home/CB_GetCustomerIdFromDetails"
        
        try:
            response = requests.post(url, headers=headers, json=payload)
            response.raise_for_status()
            try:
                response_data = response.json()
                # Contact-mismatch (matched:false) must look like new-patient —
                # a dedicated body is a name+DOB existence oracle.
                safe_body, allow_bind = sanitize_customer_lookup_response(
                    response_data
                )
                if not allow_bind:
                    return JsonResponse(safe_body)
                customer_id = safe_body.get("customerId")
                # Do not write customer_id_{tab_id}: tab_id is client-controlled,
                # never read back, and filled the shared Redis hash (session DoS).
                # Customer id is retained only via bind_verified_patient below.
                # CAS onto the identity that drove this lookup — never whatever
                # is current after a concurrent OTP for another bot.
                if not bind_verified_patient(
                    session_id,
                    safe_body.get("patientNumber"),
                    customer_id,
                    bot_id=bound.get("bot_id") or bot_id,
                    identity_id=bound["identity_id"],
                ):
                    return JsonResponse(
                        {"error": "OTP identity changed; verify again."},
                        status=409,
                    )
            except ValueError:
                return JsonResponse({"error": "Failed to parse JSON response."}, status=500)
            return JsonResponse(safe_body)
        except requests.exceptions.RequestException as e:
            print(f"API call failed: {e}")
            return JsonResponse({"error": "Failed to connect to API."}, status=500)
    else:
        return JsonResponse({"error": "Invalid HTTP method. Use POST."}, status=405)
    
# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def get_customer_id_from_details_for_evaas(request):    
    print('Inside get_customer_id_from_details function')
    if request.method != "POST":
        return JsonResponse({"error": "Invalid HTTP method. Use POST."}, status=405)

    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: get_customer_id_from_details_for_evaas", session_id)

    from chat_bot.Helper.chat_limits import create_customer_rate_limited
    from chat_bot.Helper.parent_assertion import (
        verify_parent_assertion,
        user_guid_from_claims,
        bind_verified_bot_user,
        practice_from_claims,
        bot_id_from_claims,
    )
    from chat_bot.Helper.verified_patient import (
        bot_id_from_path,
        customer_lookup_contact_mismatch,
        get_otp_bound_lookup_fields,
        get_verified_identity,
        new_patient_lookup_response,
    )

    # Guest JWTs remint freely — throttle CreateOrGetCustomer by visitor + IP.
    if create_customer_rate_limited(session_id, request=request):
        return JsonResponse(
            {"error": "Rate limit exceeded. Try again later."},
            status=429,
        )

    data = json.loads(request.body.decode('utf-8'))
    try:
        path = _as_bot_path(data.get("path", ""))
    except ValueError:
        return JsonResponse({"error": "Invalid path"}, status=400)
    if not path or "/" not in path:
        return JsonResponse({"error": "Invalid path"}, status=400)

    practice = path.split("/")[-2]
    bot_id = bot_id_from_path(path) or path.split("/")[-1]

    # Gate: parent-signed assertion OR OTP-verified identity. Anonymous guests
    # must not create/lookup customers with practice credentials.
    # Assertion must be bound to this service + practice/bot (not only signed).
    assertion = (
        data.get("parent_assertion")
        or data.get("assertion")
        or request.headers.get("X-Evaa-User-Assertion")
        or ""
    )
    claims = verify_parent_assertion(
        assertion, practice=practice, bot_id=bot_id
    )
    verified_guid = user_guid_from_claims(claims) if claims else None
    otp_identity = get_verified_identity(session_id)
    otp_bound = get_otp_bound_lookup_fields(session_id, practice, bot_id=bot_id)

    if not verified_guid and not otp_bound:
        return JsonResponse(
            {"error": "Verified parent assertion or OTP identity required."},
            status=403,
        )

    if verified_guid:
        bind_verified_bot_user(session_id, verified_guid)
        # Act only on the practice/bot named in the signed assertion.
        practice = practice_from_claims(claims) or practice
        bot_id = bot_id_from_claims(claims) or bot_id

    # Prefer OTP-proved demographics when available; otherwise demographics
    # must come from the signed parent assertion — never the unsigned body alone.
    if otp_bound:
        first_name = otp_bound["first_name"]
        last_name = otp_bound["last_name"]
        middle_name = ""
        dob = otp_bound["dob"]
        phone_number = otp_bound["phone_number"]
        email = otp_bound["email"]
        practice_person_type = str(
            (claims or {}).get("practicePersonType")
            or (claims or {}).get("practice_person_type")
            or data.get("practice_person_type", "")
            or ""
        )[:64]
        practice_business_id = (claims or {}).get("practiceBusinessId")
        if practice_business_id is None:
            practice_business_id = data.get("practiceBusinessId")
    elif claims:
        first_name = str(
            claims.get("firstName") or claims.get("first_name") or ""
        )[:100]
        last_name = str(
            claims.get("lastName") or claims.get("last_name") or ""
        )[:100]
        middle_name = str(
            claims.get("middleName") or claims.get("middle_name") or ""
        )[:100]
        dob = claims.get("dob") or claims.get("dateOfBirth")
        if dob is not None:
            dob = str(dob)[:32]
        phone_number = str(
            claims.get("phone") or claims.get("phone_number") or ""
        )[:32]
        email = str(claims.get("email") or "")[:254]
        practice_person_type = str(
            claims.get("practicePersonType")
            or claims.get("practice_person_type")
            or ""
        )[:64]
        practice_business_id = claims.get("practiceBusinessId")
        if not (first_name and last_name and (phone_number or email)):
            return JsonResponse(
                {"error": "Parent assertion missing customer demographics."},
                status=400,
            )
    else:
        return JsonResponse(
            {"error": "Verified parent assertion or OTP identity required."},
            status=403,
        )

    try:
        practice_business_id = int(practice_business_id) if practice_business_id else None
    except (TypeError, ValueError):
        practice_business_id = None

    token = get_welcomeform_token(practice, request, session_id)
    if not token:
        return JsonResponse({"error": "Practice authentication failed."}, status=403)

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"bearer {token}",
    }
    payload = {
        "firstName": first_name,
        "lastName": last_name,
        "middleName": middle_name,
        "dob": dob,
        "phone": phone_number,
        "email": email,
        "PRACTICE_PERSON_TYPE": practice_person_type,
        "botShortGuid": bot_id,
        "practiceBusinessId": practice_business_id,
    }
    url = f"{base_url}api/Users/CB_CreateOrGetCustomer"

    try:
        response = requests.post(
            url, headers=headers, json=payload, params={"practiceName": practice}
        )
        response.raise_for_status()
        try:
            upstream = dict(response.json())
        except ValueError:
            return JsonResponse({"error": "Failed to parse JSON response."}, status=500)

        # Contact-mismatch must not become a distinct matched:false body — that
        # is a name+DOB existence oracle vs no-record / new-customer.
        mismatch = customer_lookup_contact_mismatch(upstream)
        person_type = practice_person_type or "patient"
        if not mismatch:
            person_type = (
                upstream.get("practicePersonType")
                or practice_person_type
                or "patient"
            )
        # Return only fields the widget needs — never echo matched / full upstream.
        safe = {
            "practicePersonType": person_type,
            "identityBound": bool(verified_guid or otp_identity),
        }
        if mismatch:
            # Same customer/patient fields as the non-EVAA new-patient collapse.
            safe.update(new_patient_lookup_response())
        if verified_guid:
            safe["userGuid"] = verified_guid
        return JsonResponse(safe)
    except requests.exceptions.RequestException as e:
        error_logger.error(
            "CB_CreateOrGetCustomer failed: %s", type(e).__name__, exc_info=True
        )
        return JsonResponse({"error": "Failed to connect to API"}, status=500)


def log_error(e):

    try:
        log_file='error_log.txt'
        # Get the current time
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        # Get the name of the calling function
        calling_function = inspect.stack()[1].function
        
        # Capture the exception details
        exception_details = traceback.format_exc()
        
        error = str(e)

        # Log the error with details
        with open(log_file, 'a') as file:
            file.write(f"[{current_time}]: '{calling_function}'-- {error} : {exception_details}\n")

        #logging.error(f"[{current_time}] -- '{calling_function}': {exception_details}")
        print('logged')
    except Exception as Ex:
       print(f"Error extracting information: {Ex}")


#=============================================================================================================================>>>>>
#=============================================================================================================================>>>>>

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def get_tags_cs(request):
    """Tag chat sessions via LLM. Requires a guest/user JWT — not a public OpenAI sink."""
    from chat_bot.Helper.chat_limits import (
        tagging_rate_limited,
        truncate_tag_conversation,
    )

    path = ""
    session_id = ""
    try:
        data = json.loads(request.body.decode("utf-8"))
        path = data.get("path", "")
        # Prefer JWT visitor_id; ignore caller-supplied session_id for authz/rate keys.
        session_id = get_visitor_id_from_request(request, default_id="")
        if not session_id:
            return JsonResponse({"error": "Authentication required."}, status=401)
        if tagging_rate_limited(session_id, request=request):
            return JsonResponse(
                {"error": "Too many tagging requests. Please wait a moment."},
                status=429,
            )

        log_event(path, "Function call : get_tags_cs (file Name : views.py)", 108, session_id)
        print("Inside getAItags get_tags_cs function")

        conversation = truncate_tag_conversation(
            data.get("conversation", "") or data.get("Conversation", "")
        )
        if not conversation:
            log_to_tag_logger("Conversation Missing :: Please provide the chat for tagging.")
            return JsonResponse({"error": "No conversation provided!"}, status=400)

        model_prompt_for_tagging = (
            f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
                Review the entire chat history between User/Patient and Chatbot. Based on the conversation content, return "ActionRequired" if the session requires further attention from a human agent or the user/patient’s last question is not answered by the chatbot.
                
                Also, provide the relevant tags describing the main topics discussed. The tags must be chosen from the following fixed categories and must be returned **exactly as written below**, without any modifications or variations:
                - **Book Appt**
                - **Cancel Appt**
                - **Reschedule Appt**
                - **Order Enquiry**
                - **Billing Enquiry**
                - **Confirm Appt**
                - **General QnA**

                Return the appropriate output in JSON as either "ActionRequired" as Yes/No and a combination of the relevant tags, such as "Book Appt, Patient Billing Enquiry." under "Tags". **Do not alter the tag names in any way**.

                - If the resulted tags are both **"Book Appt" and "Appointment Confirmation"**, then only return **"Book Appt"**.
                - If the patient gives confirmation about an appointment, then only tag **"Appointment Confirmation"**.
                - Provide **all** tags applicable based on the scenarios present in the chat while obeying all instructions given above.
                - If confused or can not determine keep "ActionRequired" as "No".

                **Output format:**
                {{
                "ActionRequired": "Yes" or "No",
                "Tags": "Comma-separated tags"
                }}
                <|eot_id|>
                <|start_header_id|>user<|end_header_id|>
                {conversation}<|eot_id|><|start_header_id|>assistant<|end_header_id|>
                """
        )

        try:
            messages = [{"role": "system", "content": model_prompt_for_tagging}]
            response_content = llm.get_intent(messages)
            response = response_content.content.strip()
            # Do not log full conversation (PHI); length only.
            log_to_tag_logger(
                f"Tagging ok session={session_id} chars={len(conversation)}"
            )
        except Exception as e:
            log_to_tag_logger(f"Error during LLM processing: {type(e).__name__}")
            return JsonResponse(
                {"error": "Internal server error during LLM processing."}, status=500
            )

        log_event(
            path,
            "Function call Completed Successfully: get_tags_cs (file Name : views.py)",
            108,
            session_id,
        )
        return JsonResponse({"response": response}, status=200)

    except json.JSONDecodeError:
        log_to_tag_logger({"error": "Invalid JSON in request body."})
        return JsonResponse({"error": "Invalid JSON in request body."}, status=400)
    except Exception as e:
        log_event(
            path,
            "Function call Got Exception 2: get_tags_cs (file Name : views.py)",
            108,
            session_id,
        )
        log_to_tag_logger(f"Unexpected Error: {type(e).__name__}")
        return JsonResponse({"error": "Internal server error."}, status=500)










#=============================================================================================================================>>>>>
#=============================================================================================================================>>>>>
def history_update(request, practice, all_appointments_str, customer_id, session_id, chat_source, path,phone_number="",IsEmergency = False):
            from chat_bot.Helper.verified_patient import (
                bot_id_from_path,
                get_chat_logging_attribution,
            )
            # Ignore caller-supplied customer_id / phone — OTP-bound only.
            attr = get_chat_logging_attribution(
                session_id, practice, bot_id=bot_id_from_path(path or "")
            )
            customer_id = attr["customer_id"]
            phone_number = attr["phone_number"]
            practice_token = get_practice_token(session_id, practice, request)
            update_chat_history(request, session_id, "assistant", all_appointments_str )
            print('customer id is :::::::::::::::::::::::::::::: ', customer_id)
            chat_sent(all_appointments_str  , session_id , customer_id, chat_source,phone_number,0,0,'',IsEmergency)
            history_thread = threading.Thread(target=chat_history_api, args=(path, practice_token, request, session_id))
            history_thread.start()  # Start the thread for the chat history API call
            api_event.clear()

# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def get_patient_appointment_status(request): 
    try:
        data = json.loads(request.body.decode('utf-8'))
        path = data.get('path', '')
        session_id = get_visitor_id_from_request(request)
        print("Visitor ID from token: book_appointment_ui", session_id)

        customer_id = data.get('customer_id', '')
        chat_source = data.get('chat_source', '')
        first_name = data.get('first_name', '')
        last_name = data.get('last_name', '')
        phone_number = data.get('phone_number', '')
        practice = path.split('/')[-2]
    
        print(f"Session ID here from patient appt status ::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::: {session_id}")   
        print(f"Session ID here from patient appt status ::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::: {session_id}")   
        print(f"Session ID here f5rom patient appt status ::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::: {session_id}") 

        # Assuming get_welcomeform_token() is defined somewhere
        token = get_welcomeform_token(practice, request, session_id)
        
    except Exception as e:
        error_logger.error(
            "Error in get_patient_appointment_status 1: %s",
            type(e).__name__,
            exc_info=True,
        )
        all_appointments_str = "User Not Found, Failed to get appointment."
        return JsonResponse({"response": all_appointments_str})

    # change here for patient id2 
    patient_id = data.get('patient_id', '')

    if not patient_id:
        all_appointments_str = "User Not Found, Failed to get appointment."
        return JsonResponse({"response": all_appointments_str})

    from chat_bot.Helper.supported_features import (
        CB_ALLOW_APPOINTMENT_STATUS_CHECKING,
        deny_unless_feature,
    )
    from chat_bot.Helper.verified_patient import deny_unbound_patient, bot_id_from_path
    denied_feature = deny_unless_feature(
        session_id,
        CB_ALLOW_APPOINTMENT_STATUS_CHECKING,
        bot_id=bot_id_from_path(path),
    )
    if denied_feature:
        return denied_feature
    denied = deny_unbound_patient(
        session_id, practice, patient_id, bot_id=bot_id_from_path(path)
    )
    if denied:
        return denied

    headers = {
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {token}'
    }

    # The URL to get the appointment details
    get_appointment_url = f"{base_url}api/Appointment/CB_getAppointment?patientNumber={patient_id}"
    #get_appointment_url = f"https://welcomeformchatbotapi.maximeyes.com/api/Appointment/CB_getAppointment?patientNumber={patient_id}"

    try:
        response = requests.get(get_appointment_url, headers=headers)
        response.raise_for_status()
    except Exception as e:
        error_logger.error(
            "Error in get_patient_appointment_status 2: %s",
            type(e).__name__,
            exc_info=True,
        )
        return JsonResponse({"error": "Failed to get appointment."}, status=500)

    # Check if response status is 200 (OK)
    if response.status_code == 200:
        response_data = response.json()
        # Do not log appointment payloads (PHI).

        # Now, format the appointments into a structured message
        formatted_appointments = []
        
        for appointment in response_data:
            appointment_details = (
                f"Reason: {appointment.get('reasonName', 'N/A')}, "
                f"Location: {appointment.get('locationName', 'N/A')}, "
                f"Provider: {appointment.get('resourceName', 'N/A')}, "
                f"Date: {appointment.get('start', 'N/A').split('T')[0]}, "  # Extract date from datetime
                f"Time: {appointment.get('start', 'N/A').split('T')[1]}, "  # Extract time from datetime
                f"Appointment Status: {appointment.get('appointmentStatus', 'N/A')}"
            )
            
            formatted_appointments.append(appointment_details)
        
        # Join all formatted appointments into a single string
        # all_appointments_str = "Your Appointment Status is here : \n".join(formatted_appointments)
        header = f"Your Appointment Status is here : \nName: {first_name} {last_name}\n\n"
        all_appointments_str = header + "\n".join(formatted_appointments)
        # Do not print all_appointments_str — embeds name and appointment details (PHI).

        try:  
            # practice_token = get_practice_token(practice, request)
            # update_chat_history(request, session_id, "assistant", all_appointments_str )
            # print('customer id is :::::::::::::::::::::::::::::: ', customer_id)
            # chat_sent(all_appointments_str  , session_id , customer_id, chat_source)
            # history_thread = threading.Thread(target=chat_history_api, args=(path, practice_token))
            # history_thread.start()  # Start the thread for the chat history API call
            # api_event.clear()
            history_update(request, practice, all_appointments_str, customer_id, session_id, chat_source, path,phone_number)

        except Exception as e:
            error_logger.error(
                "Error in get_patient_appointment_status 3: %s",
                type(e).__name__,
                exc_info=True,
            )
            JsonResponse({"error": "error while updating chat history in api"})
        
                
        # If appointments exist, return them
        if formatted_appointments:
            return JsonResponse({"response": response_data})
        else:
            history_update(request, practice, all_appointments_str, customer_id, session_id, chat_source, path,phone_number)
            return JsonResponse({"response": "No appointments found for the patient."})
    
    else:
        return JsonResponse({"response": "Failed to get appointment. User might not exist."}, status=500)






def get_patient_appointment_by_id(patient_number, appointment_id,bearerToken, first_name, last_name):
    try:
        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {bearerToken}'
        }

        get_appointment_url =f"{base_url}api/Appointment/CB_getAppointment?patientNumber={patient_number}"
        #get_appointment_url = f"https://welcomeformchatbotapi.maximeyes.com/api/Appointment/CB_getAppointment?patientNumber={patient_number}"

        response = requests.get(get_appointment_url, headers=headers)
        response.raise_for_status()

        # Parse the response JSON
        appointments = response.json()
        # Loop through appointments and filter by the given appointment_id
        for appointment in appointments:
            if appointment.get('patientScheduleId') == appointment_id:
                # Check if the appointment status is 'CONFIRMED'
                if appointment.get('appointmentStatus') == 'CONFIRMED':
                    appointment_date = datetime.fromisoformat(appointment.get('start')).strftime('%Y-%m-%d %H:%M:%S')

                    # Create a custom message with the appointment details
                    custom_message = (
                        f"Appointment Confirmed Successfully!\n"
                        f"Name: {first_name} {last_name}\n"
                        f"Location: {appointment.get('locationName')}\n"
                        f"Reason: {appointment.get('reasonName')}\n"
                        f"Status: {appointment.get('appointmentStatus')}\n"
                        f"Appointment Date: {appointment_date}"
                    )
                    return  custom_message
                
                return "Appointment is not confirmed."

        return "Appointment not found."

    except Exception as e:
        error_logger.error(f'Error in get_patient_appointment_by_id : {e}', exc_info=True)
        print(f"An error occurred: 7 {e}")
        return {"error": f"An error occurred: 8 {e}"}




# def update_appointment_status(appointment_id, patient_number, bearer_token):

# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def update_appointment_status(request):
    # for api call
    if request.method == "POST":
        try: 
            session_id = get_visitor_id_from_request(request)
            print("Visitor ID from token: update_appointment_status", session_id)
            data = json.loads(request.body.decode('utf-8'))
            patient_number = data.get("patient_number")
            appointment_id = data.get("appointment_id")
            customer_id = data.get('customer_id', '')
            chat_source = data.get('chat_source', '')

            first_name = data.get('first_name', '')
            last_name = data.get('last_name', '')
            phone_number = data.get('phone_number', '')
            path = data.get('path', '')
            practice = path.split('/')[-2]

            from chat_bot.Helper.supported_features import (
                CB_ALLOW_APPOINTMENT_CONFIRMATIONS,
                deny_unless_feature,
            )

            from chat_bot.Helper.verified_patient import bot_id_from_path as _bot_id_from_path

            denied_feature = deny_unless_feature(
                session_id,
                CB_ALLOW_APPOINTMENT_CONFIRMATIONS,
                bot_id=_bot_id_from_path(path),
            )
            if denied_feature:
                return denied_feature
        
            bearer_token = get_welcomeform_token(practice, request)
            
            if bearer_token:
                print("Got beare token")
        except Exception as e:
            # handle_exception(e)
            error_logger.error(f'Error in update_appointment_status : {e}', exc_info=True)
            JsonResponse({"error": f"error while gettign data from request body :: {e}"}) 
        
        
        try:
            url = f"{base_url}api/Appointment/CB_updateappointmentstatus?appointmentID={appointment_id}"
            headers = {
                "Authorization": f"Bearer {bearer_token}"
            }
        except Exception as e:
            # handle_exception(e)
            error_logger.error(f'Error in update_appointment_status 2: {e}', exc_info=True)
            return JsonResponse({"Error 1": e})
        
        try:
            response = requests.post(url, headers=headers)
            response.raise_for_status()  # Raise an HTTPError for bad responses (4xx or 5xx)
            # return response.text
        
            if response.text == "Appointment updated successfully.":
                result = get_patient_appointment_by_id(patient_number, appointment_id,bearer_token, first_name, last_name)
            
                result1 = "Do you need further Assistance? (Yes/No)"
            # views changes 
                try:   
                    practice_token = get_practice_token(session_id,practice, request)
                    update_chat_history(request, session_id, "assistant", result)
                    print('customer id is :::::::::::::::::::::::::::::: ', customer_id)
                    chat_sent(result , session_id , customer_id, chat_source,phone_number)
                    history_thread = threading.Thread(target=chat_history_api, args=(path, practice_token, request, session_id))
                    history_thread.start()  # Start the thread for the chat history API call
                    api_event.clear()
                except Exception as e:
                    JsonResponse({"error": "error while updating chat history in api"})

                try:   
                    practice_token = get_practice_token(session_id,practice, request)
                    update_chat_history(request, session_id, "assistant", result1)
                    print('customer id is :::::::::::::::::::::::::::::: ', customer_id)
                    chat_sent(result1 , session_id , customer_id, chat_source,phone_number)
                    history_thread = threading.Thread(target=chat_history_api, args=(path, practice_token, request, session_id))
                    history_thread.start()  # Start the thread for the chat history API call
                    api_event.clear()
                except Exception as e:
                    JsonResponse({"error": "error while updating chat history in api"})
                
                
                print(result)
                # return response.text
            
            # views changes
                data = response.text
                return JsonResponse({"response": data, 'feedback_initiated':1})
            
        except Exception as e:
            # handle_exception(e)
            error_logger.error(f'Error in update_appointment_status 3: {e}', exc_info=True)
            error_message = f"Error 22{e}"
            # return {"error": error_message}
        # views changes
            return JsonResponse({"error": error_message})
        

@csrf_protect
def test():
    response = "Test succesfull API working !"
    return JsonResponse({"response": response})


# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def sync_insurance_data(request):
    try:
        # Parse the incoming JSON request body
        data = json.loads(request.body.decode('utf-8'))
        session_id = get_visitor_id_from_request(request)
    
        path = data.get('path', '')

        # Extract the practice name from the path
        practice = path.split('/')[2]

        # Get the token using the practice name and request
        token = get_welcomeform_token(practice, request, session_id)
        
    except Exception as e:
        # Error during parsing or token fetching
        print(f"Error fetching the practice or token: {e}")
        return JsonResponse({"error": "Failed to get practice or token."}, status=500)

    from chat_bot.Helper.supported_features import (
        CB_ACCEPT_INSURANCE_DETAILS,
        deny_unless_feature,
    )
    from chat_bot.Helper.verified_patient import (
        deny_unbound_customer,
        deny_unbound_patient,
        bot_id_from_path,
        get_verified_identity,
    )

    bot_id = bot_id_from_path(path)
    denied_feature = deny_unless_feature(
        session_id, CB_ACCEPT_INSURANCE_DETAILS, bot_id=bot_id
    )
    if denied_feature:
        return denied_feature

    client_customer_id = data.get("pt_customerID") or data.get("ptCustomerId") or data.get("customer_id")
    client_patient_number = data.get("patientNumber")
    denied = deny_unbound_customer(
        session_id, practice, client_customer_id, bot_id=bot_id
    )
    if denied:
        return denied
    if client_patient_number not in (None, "", "None"):
        denied = deny_unbound_patient(
            session_id, practice, client_patient_number, bot_id=bot_id
        )
        if denied:
            return denied

    # Force server-bound ids — never write using attacker-chosen patient keys.
    identity = get_verified_identity(session_id) or {}
    if identity.get("bot_id") and str(identity["bot_id"]) != str(bot_id):
        return JsonResponse({"error": "Not authorized for this practice."}, status=403)
    bound_customer_id = identity.get("customer_id")
    bound_patient_id = identity.get("patient_id")
    if not bound_customer_id:
        return JsonResponse({"error": "OTP verification required."}, status=403)

    wfm_id = data.get("welcomeform_Insurace_Data_ID", 0)
    company_rel_id = data.get("customeR_INS_COMPANY_REL_ID", 0)
    # Non-zero WelcomeForm / MaximEyes rel ids must belong to the OTP customer —
    # never forward a client-chosen REL_ID that could overwrite another policy.
    from chat_bot.DataAccess.AppointmentDA import insurance_sync_ids_belong_to_customer
    if not insurance_sync_ids_belong_to_customer(
        token,
        bound_customer_id,
        wfm_insurance_id=wfm_id,
        company_rel_id=company_rel_id,
    ):
        return JsonResponse({"error": "Not authorized for this insurance record."}, status=403)
    
    # Set up headers for API request
    headers = {
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {token}'
    }

    # API endpoint for insurance data sync
    url = f"{base_url}api/Insurance/CB_SyncInsurrance"

    # Prepare the payload from the request data
    payload = {
        "welcomeform_Insurace_Data_ID": str(wfm_id or 0),
        "patientNumber": str(bound_patient_id) if bound_patient_id not in (None, "") else None,
        "insurance_Company_Name": str(data.get('insurance_Company_Name', "")),
        "no_longer_use": data.get('no_longer_use', False),  # Boolean value remains as bool
        "no_insurance_card": data.get('no_insurance_card', False),  # Boolean value remains as bool
        "notes": str(data.get('notes', "")),
        "base64bitInsCardFront": str(data.get('base64bitInsCardFront', "")),
        "base64bitInsCardBack": str(data.get('base64bitInsCardBack', "")),
        "patient_Relationship_To_Insured": str(data.get('patient_Relationship_To_Insured', "Select")),
        "insured_Id": str(data.get('insured_Id', "")),
        "insured_FIRST_Name": str(data.get('insured_FIRST_Name', "")),
        "insured_Last_Name": str(data.get('insured_Last_Name', "")),
        "insured_Middle_Name": str(data.get('insured_Middle_Name', "")),
        "insured_Suffix": str(data.get('insured_Suffix', "")),
        "insured_DOB": str(data.get('insured_DOB', "")),
        "insured_Gender": str(data.get('insured_Gender', "")),
        "addedOn": str(data.get('addedOn', "")),
        "description": str(data.get('description', "")),
        "reviewedDate": str(data.get('reviewedDate', "")),
        "is_Processed": data.get('is_Processed', False),  # Boolean value remains as bool
        "pt_customerID": str(bound_customer_id),
        "customeR_INS_COMPANY_REL_ID": str(company_rel_id or 0),
        "isSelfPayObject": data.get('isSelfPayObject', False),  # Boolean value remains as bool
        "selfPay": data.get('selfPay', False),  # Boolean value remains as bool
        "selfPaySince": str(data.get('selfPaySince', "")),  # Default timestamp as string
        "coverageStartDate": str(data.get('coverageStartDate')) if data.get('coverageStartDate') is not None else None,
        "coverageEndDate": str(data.get('coverageEndDate')) if data.get('coverageEndDate') is not None else None,
        "insuranceGroupName": str(data.get('insuranceGroupName', "")) , # Default timestamp as string
        "insuranceGroupNumber": str(data.get('insuranceGroupNumber', ""))  # Default timestamp as string
    }

    try:
        # Send the POST request to the external API
        response = requests.post(url, json=payload, headers=headers)
        response.raise_for_status()  # Raise an exception if status code is not 200
    except Exception as e:
        # Handle the error during API call
        print(f"An error occurred in API call: {e}")
        return JsonResponse({"error": "An error occurred while syncing insurance data."}, status=500)

    # If the response status is 200, return the response data
    if response.status_code == 200:
        response_data = response.text
        return HttpResponse(response_data, status=200)
    else:
        return JsonResponse({"error": "Failed to sync insurance data."}, status=500)



# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def upload_card_api(request):
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request method"}, status=405)

    from chat_bot.Helper.upload_limits import (
        MAX_FILES,
        MAX_UPLOAD_BYTES,
        MAX_PDF_BYTES,
        UnsafeImageError,
        sniff_upload_kind,
        read_header,
        read_upload_capped,
        safe_decode_card_image,
        upload_card_rate_limited,
    )

    try:
        session_id = get_visitor_id_from_request(request)
        # Guest JWTs remint easily — atomic visitor+IP throttle (add+incr).
        if upload_card_rate_limited(session_id, request=request):
            return JsonResponse(
                {"error": "Upload rate limit exceeded. Try again shortly."},
                status=429,
            )

        files = request.FILES.getlist("files")
        if not files:
            return JsonResponse({"message": "No files provided"}, status=400)
        if len(files) > MAX_FILES:
            return JsonResponse({"message": f"Only {MAX_FILES} files are allowed"}, status=400)

        pdf_buffer = io.BytesIO()
        image_pages = []

        for uploaded in files:
            if getattr(uploaded, "size", 0) and uploaded.size > MAX_UPLOAD_BYTES:
                return JsonResponse({"error": "File too large."}, status=400)

            kind = sniff_upload_kind(read_header(uploaded))
            if kind is None:
                return JsonResponse(
                    {"message": "Only images and pdf files are allowed"}, status=400
                )

            if kind == "image":
                try:
                    raw = read_upload_capped(uploaded, MAX_UPLOAD_BYTES)
                    # Bounded decode — pixel caps alone do not limit JPEG scan work.
                    image_pages.append(safe_decode_card_image(raw))
                except UnsafeImageError as exc:
                    return JsonResponse({"error": str(exc)}, status=400)
                except ValueError as exc:
                    return JsonResponse({"error": str(exc)}, status=400)
            else:  # pdf — accept only when no images are mixed in this request
                if image_pages:
                    return JsonResponse(
                        {"error": "Do not mix images and PDF in one upload."}, status=400
                    )
                total = 0
                for chunk in uploaded.chunks():
                    total += len(chunk)
                    if total > MAX_UPLOAD_BYTES or pdf_buffer.tell() + len(chunk) > MAX_PDF_BYTES:
                        return JsonResponse({"error": "File too large."}, status=400)
                    pdf_buffer.write(chunk)

        if image_pages:
            first, rest = image_pages[0], image_pages[1:]
            first.save(
                pdf_buffer,
                format="PDF",
                save_all=bool(rest),
                append_images=rest,
            )
            if pdf_buffer.tell() > MAX_PDF_BYTES:
                return JsonResponse({"error": "PDF output too large."}, status=400)
        elif pdf_buffer.tell() == 0:
            return JsonResponse({"error": "No PDF data found"}, status=500)

        pdf_buffer.seek(0)
        response = upload_card(pdf_buffer)
        return JsonResponse(response, status=200)
    except Exception as e:
        error_logger.error(
            "upload_card_api failed: %s", type(e).__name__, exc_info=True
        )
        return JsonResponse({"error": "Upload failed."}, status=500)


def upload_card(file_buffer):
    """
    Uploads a file to the API and returns the response.

    :param file_buffer: BytesIO buffer containing the PDF file.
    :return: JSON response or error message.
    """
    # url = "http://40.77.63.225:8004/extract_info"
    url = "https://qa-knowledgebase.evaa.ai/extract_info"

    try:
        files = {"card": ("output.pdf", file_buffer.getvalue(), "application/pdf")}
        response = requests.post(url, files=files)

        # Raise HTTP errors (4xx, 5xx)
        response.raise_for_status()

        return response.json()  # Return parsed JSON response

    except requests.RequestException as e:
        # Never return str(e) — requests exceptions name the extraction service URL.
        error_logger.error(
            "upload_card request failed: %s", type(e).__name__, exc_info=True
        )
        return {"error": "Card extraction failed."}
    except Exception as e:
        error_logger.error(
            "upload_card unexpected error: %s", type(e).__name__, exc_info=True
        )
        return {"error": "Card extraction failed."}


# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def send_email_transcription(request):
    try:
        # Attempt to parse the JSON data
        data = json.loads(request.body.decode('utf-8'))
        session_id = get_visitor_id_from_request(request)
        path = data.get('path', '')
        from chat_bot.Helper.verified_patient import (
            bot_id_from_path,
            deny_unbound_email,
            get_otp_bound_email,
        )
        from chat_bot.Helper.chat_limits import (
            MAX_TRANSCRIBE_EMAIL_HTML_CHARS,
            transcribe_email_rate_limited,
        )

        practice = path.split('/')[-2] if path else ""
        bot_id = bot_id_from_path(path)
        # Guest tokens must not email arbitrary addresses — OTP-proved email only.
        denied = deny_unbound_email(session_id, practice, bot_id=bot_id)
        if denied:
            return denied
        if transcribe_email_rate_limited(session_id, request=request):
            return JsonResponse(
                {"error": "Email rate limit exceeded. Try again later."},
                status=429,
            )
        recipientAddress = get_otp_bound_email(
            session_id, practice, bot_id=bot_id
        )
        if not recipientAddress:
            return JsonResponse(
                {"error": "OTP-verified email required to send transcription."},
                status=403,
            )

        htmlContent = str(data.get('htmlContent') or "")
        if len(htmlContent) > MAX_TRANSCRIBE_EMAIL_HTML_CHARS:
            return JsonResponse(
                {"error": "Email content too large."},
                status=400,
            )
        # Strip script/iframe from client HTML to reduce phishing payload abuse
        # even when sending only to the OTP-proved mailbox.
        htmlContent = re.sub(
            r"(?is)<\s*(script|iframe|object|embed)[^>]*>.*?<\s*/\s*\1\s*>",
            "",
            htmlContent,
        )
        htmlContent = re.sub(
            r"(?is)<\s*(script|iframe|object|embed)[^>]*/\s*>",
            "",
            htmlContent,
        )

        # Fetch practice credentials dynamically
        result = get_vendor_credentials(bot_id)
        vendor_name_to_find = "WelcomeformAPI"
        result = next((item for item in result if isinstance(item, dict) and item.get("vendorName") == vendor_name_to_find), None)
        if not result:
            return JsonResponse({"error": "Vendor not found."}, status=400)
        
        url = f"{base_url}CB_SendChatBot_EmailTranscribe"
        practice_name = result['accountId']
        params = {"PracticeName": practice_name}
        body = {
            "isEmail": True,
            "recipientAddress": recipientAddress,
            "htmlContent": htmlContent,
        }

        bearer_token = get_welcomeform_token(practice, request, session_id)
        headers = {
            "Authorization": f"Bearer {bearer_token}",
            "Content-Type": "application/json",
        }

        response = requests.post(url, headers=headers, params=params, json=body)
        return JsonResponse(response.json(), safe=False)
    
    except json.JSONDecodeError as e:
        error_logger.error(
            "JSON Decode Error in send_email_transcription: %s",
            type(e).__name__,
            exc_info=True,
        )
        return JsonResponse({"error": "Invalid JSON format in request"}, status=400)
    
    except Exception as e:
        error_logger.error(
            "Error in send_email_transcription: %s",
            type(e).__name__,
            exc_info=True,
        )
        return JsonResponse({"error": "Server error"}, status=500)



    
# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def get_patient_insurrance_details(request):
    try:
        data = json.loads(request.body.decode('utf-8'))
        path = data.get('path', '')

        session_id = get_visitor_id_from_request(request)
        print("Visitor ID from token: get_patient_insurrance_details", session_id) 
    
        practice = path.split('/')[2]

        token = get_welcomeform_token(practice, request, session_id)
        
    except Exception as e:
        print(f"Error fetching the practice or token: {e}")
        return JsonResponse({"error": "Failed to get Insurance."}, status=500)

    # change here for patient id2 
    customer_id = data.get('customer_id', '')

    if not customer_id:
        return JsonResponse({"error": "Missing patient ID."}, status=400)

    from chat_bot.Helper.verified_patient import deny_unbound_customer, bot_id_from_path
    denied = deny_unbound_customer(
        session_id, practice, customer_id, bot_id=bot_id_from_path(path)
    )
    if denied:
        return denied

    headers = {
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {token}'
    }

    # The URL to get the appointment details
    get_insurrance_details_url = f"{base_url}api/Insurance/CB_GetWelcomeFormInsuranceData?patientNumber={customer_id}"

    try:
        response = requests.get(get_insurrance_details_url, headers=headers)
        response.raise_for_status()
    except Exception as e:
        print(f"An error occurred in API call to  get_patient_insurrance_details 111 : {e}")
        error_logger.error(f"An error occurred in api call of cancel appointment: {e}", exc_info=True)

    # here all data from response is returned 
    # data selection as required 

    if response.status_code == 200:
        response_data = response.json()
        # Do not log insurance payloads (PHI).
        return JsonResponse({"response": response_data})
        # return f"Response data : {response_data}"
    else:
        return JsonResponse({"error": "Failed to get Insurance."}, status=500)



# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def contact_link_message(request):
    try:
        # Parse the incoming JSON request body
        data = json.loads(request.body.decode('utf-8'))
        path = data.get('path', '')

        # Extract the practice name from the path (e.g., /something/practice_name/...)
        practice = path.split('/')[2]
        session_id = get_visitor_id_from_request(request)
        # Get the token using the practice name and request
        token = get_welcomeform_token(practice, request,session_id)

        # Set up headers for the API request
        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {token}'
        }

        # API endpoint and payload
        get_preferences_url = f"{base_url}api/Home/CB_Get_Preferances"
        json_data = ["CB_CONTACT_PAGE_LINK"]

        # Make the POST request to the .NET API
        response = requests.post(get_preferences_url, json=json_data, headers=headers)
        response.raise_for_status()

        # Return successful data from the .NET API
        return JsonResponse(response.json(), safe=False)

    except Exception as e:
        print(f"Error occurred in contact_link_message: {e}")
        return JsonResponse({"error": "Something went wrong while fetching contact link."}, status=500)
    
# @csrf_protect

@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def handoff_to_staff(request):
    try:
        # Parse the incoming JSON request body
        data = json.loads(request.body.decode('utf-8'))
        session_id = get_visitor_id_from_request(request)
        path = data.get('path', '')
        practice = path.split('/')[-2] if path else ""
        from chat_bot.Helper.verified_patient import (
            bot_id_from_path,
            deny_unbound_handoff_phone,
            get_otp_bound_handoff_phone,
        )
        from chat_bot.Helper.chat_limits import handoff_rate_limited

        bot_id = bot_id_from_path(path)
        # Guest tokens alone must not reach staff with an attacker-chosen number.
        denied = deny_unbound_handoff_phone(session_id, practice, bot_id=bot_id)
        if denied:
            return denied
        if handoff_rate_limited(session_id, request=request):
            return JsonResponse(
                {"error": "Handoff rate limit exceeded. Try again later."},
                status=429,
            )
        # Always hand off the OTP-proved phone — ignore client phoneNumber.
        phoneNumber = get_otp_bound_handoff_phone(
            session_id, practice, bot_id=bot_id
        )
        if not phoneNumber:
            return JsonResponse(
                {"error": "OTP-verified phone required for staff handoff."},
                status=403,
            )

        token = get_welcomeform_token(practice, request, session_id)
        header = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {token}',
            "chatbotId": bot_id,
        }

        response = requests.post(
            f"{base_url}api/Home/CB_HandOffPatientsTOStaff",
            params={"phoneNumber": phoneNumber},
            headers=header,
            json={},
        )

        return JsonResponse(response.json(), safe=False)

    except Exception as e:
        error_logger.error(
            "Error occurred in handoff_to_staff: %s",
            type(e).__name__,
            exc_info=True,
        )
        return JsonResponse(
            {"error": "Something went wrong while requesting staff handoff."},
            status=500,
        )



   
# @csrf_protect
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def get_user_chat_history(request):
    try:
        data = json.loads(request.body.decode('utf-8'))
        path = data.get('path', '')
        page_no = data.get('pageNo', 1)
        page_size = data.get('pageSize', 10)

        session_id = get_visitor_id_from_request(request)
        print("Visitor ID from token: ", session_id) 
    
        practice = path.split('/')[2]

        token = get_welcomeform_token(practice, request, session_id)
        
    except Exception as e:
        print(f"Error fetching the practice or token: {e}")
        return JsonResponse({"error": "Failed to get practice token.","practice":practice}, status=500)

    from chat_bot.Helper.parent_assertion import get_bound_bot_user_guid

    BotUserGuid = get_bound_bot_user_guid(session_id)
    if not BotUserGuid:
        return JsonResponse(
            {"error": "Verified EVAA identity required to read chat history."},
            status=403,
        )
    
    headers = {
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {token}'
    }

    # The URL to get the appointment details
    get_user_chat_history_url = f"{base_url}api/Evaa/CB_GetBotUserChatHistory?BotUserGuid={BotUserGuid}&PageNo={page_no}&PageSize={page_size}"

    try:
        response = requests.get(get_user_chat_history_url, headers=headers)
        response.raise_for_status()
    except Exception as e:
        print(f"An error occurred in API call to  get_patient_insurrance_details 111 : {e}")
        error_logger.error(f"An error occurred in api call of cancel appointment: {e}", exc_info=True)

    # here all data from response is returned 
    # data selection as required 

    if response.status_code == 200:
        response_data = response.json()
        # Do not log chat history payloads (PHI).
        return JsonResponse({"response": response_data})
        # return f"Response data : {response_data}"
    else:
        return JsonResponse({"error": "Failed to get User Chat history."}, status=500)
    


@csrf_exempt
@api_view(["POST"])
@permission_classes([IsAuthenticated])  
def mark_session_complete_endpoint(request):
    try:
        data = json.loads(request.body.decode("utf-8"))
        path = data.get("path", "")

        session_guid = get_visitor_id_from_request(request)

        if not session_guid:
            return JsonResponse({"error": "session_guid missing"}, status=400)

        ip_address = request.META.get("REMOTE_ADDR", "")

        result = mark_session_complete(
            request=request,
            session_guid=session_guid,
            path=path,
            ip_address=ip_address,
            geo_location="",
            is_session_complete=True
        )

        if isinstance(result, dict) and result.get("error"):
            # Opaque client message — do not forward backend exception text.
            return JsonResponse(
                {"status": "failed", "error": "Failed to mark session complete."},
                status=500,
            )

        return JsonResponse({"status": "success", "response": result})

    except Exception as e:
        error_logger.error(
            "Unexpected error in mark_session_complete_endpoint: %s",
            type(e).__name__,
            exc_info=True,
        )
        return JsonResponse(
            {"status": "failed", "error": "Failed to mark session complete."},
            status=500,
        )
    



@csrf_exempt
@api_view(["POST"])
def get_business_details(request):
    try:
        data = json.loads(request.body.decode('utf-8'))
        request_path = data.get('path', '')
        website_url = data.get('websiteUrl', '')

        session_id = get_visitor_id_from_request(request)

        api_logger.info(f"REQUEST PATH: {request_path}")
        api_logger.info(f"WEBSITE URL: {website_url}")
        api_logger.info(f"SESSION ID: {session_id}")

        parts = request_path.strip('/').split('/')
        if len(parts) < 2:
            return JsonResponse({"error": "Invalid path"}, status=400)

        practice = parts[1]

        token = get_welcomeform_token(practice, request, session_id)

        if not token:
            error_logger.error("TOKEN IS NULL in get_business_details")
            return JsonResponse(
                {
                    "error": "Token generation failed",
                    "retry": True
                },
                status=200
            )

        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {token}'
        }

        response = requests.post(
            f"{base_url}api/Users/CB_GetBusinessDetailsFromWebsite",
            json={"websiteUrl": website_url},
            headers=headers
        )

        api_logger.info(f"API STATUS: {response.status_code}")
        api_logger.info(f"API RESPONSE: {response.text}")

        response.raise_for_status()

        return JsonResponse(response.json(), safe=False)

    except Exception as e:
        error_logger.error("GET BUSINESS DETAILS FAILED", exc_info=True)
        return JsonResponse({"error": "Failed to fetch business details"}, status=500)
