
#=========================================================================================

import json
import requests
from django.http import JsonResponse
from loguru import logger
from functools import wraps
from typing import Dict, Any, Optional
from datetime import datetime

from chat_bot.Helper.delay_config import log_event
from chat_bot.Helper.handle_exception import show_custom_message
from chat_bot.Helper.logging_config import error_logger
from chat_bot.views import (
    get_welcomeform_token,
    get_Customer_id,
    get_practice_token,
    get_vendor_credentials,
    update_chat_history
)
from chat_bot.config import base_url
from chat_bot.redis_session import redis_get, redis_set, redis_delete
from chat_bot.Helper.verified_patient import (
    store_otp_verified_identity,
    remember_otp_challenge,
    get_otp_challenge,
    clear_otp_challenge,
    select_single_otp_channel,
    otp_response_is_success,
    otp_code_is_well_formed,
    generate_otp_code,
    OTP_CODE_DIGITS,
    deny_unbound_patient,
    deny_unbound_customer,
    reserve_otp_attempt,
    record_otp_failure,
    clear_otp_failures,
    release_otp_send_shared,
    reserve_otp_send,
    sms_destination_allowed,
    bot_id_from_path,
    get_otp_bound_lookup_fields,
    get_otp_bound_patient_id,
    _norm_phone,
    _norm_email,
)

def api_error_handler(func):
    """Decorator to handle API errors consistently"""
    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except requests.exceptions.RequestException as e:
            error_msg = f"API error in {func.__name__}: {str(e)}"
            logger.error(error_msg)
            error_logger.error(error_msg, exc_info=True)
            return JsonResponse({"error": "An error occurred processing your request"}, status=500)
    return wrapper

def get_practice_info(request, path: str, session_id) -> tuple:
    """Get practice information and token"""
    practice = path.split('/')[-2]
    token = get_welcomeform_token(practice, request, session_id)

    # Credentials are keyed by bot_id; resolve via practice→bot binding.
    from chat_bot.views import _vendor_list_for_practice

    vendor_list = _vendor_list_for_practice(session_id, practice) or []
    practice_name = next(
        (
            val["accountId"]
            for val in vendor_list
            if val.get("vendorName") == "WelcomeformAPI"
        ),
        None,
    )
    return practice, token, practice_name

def get_headers(token: str, practice_name: Optional[str] = None) -> Dict[str, str]:
    """Generate headers for API requests"""
    headers = {
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {token}'
    }
    if practice_name:
        headers["AccountId"] = practice_name
    return headers


@api_error_handler
def book_appointment_api(request, session_id, path: str) -> Dict[str, Any]:
    data = json.loads(request.body.decode('utf-8'))
    strIsNewPatient = "False"
    practice, token, practice_name = get_practice_info(request, path, session_id)
    location_selected = data.get('location_selected', '')
    isReschedule = data.get('isReschedule', '')
    IsNewPatient = data.get('isNewPatient', '')
    if(IsNewPatient):
        strIsNewPatient = "True"

    from chat_bot.Helper.supported_features import (
        CB_ALLOW_APPOINTMENT_BOOKING,
        feature_forbidden_dict,
    )

    # Server-side OTP gate: never trust request demographics/contacts for the schedule write.
    bot_id = bot_id_from_path(path or data.get("path", ""))
    # Creating a slot always requires booking — never trust client isReschedule to
    # swap in CB_ALLOW_APPOINTMENT_RESCHEDULING when booking is disabled.
    denied_feature = feature_forbidden_dict(
        session_id,
        CB_ALLOW_APPOINTMENT_BOOKING,
        bot_id=bot_id,
        customer_id=data.get("customer_id", "0"),
    )
    if denied_feature:
        return denied_feature

    bound = get_otp_bound_lookup_fields(session_id, practice, bot_id=bot_id)
    if not bound:
        return {
            "response": "OTP verification required.",
            "error": "OTP verification required.",
            "customer_id": data.get("customer_id", "0"),
            "feedback_initiated": 0,
            "usermessage": "OTP verification required before booking.",
            "forbidden": True,
        }

    from chat_bot.Helper.chat_limits import (
        booking_contact_rate_key,
        booking_rate_limited,
    )
    from chat_bot.Helper.verified_patient import get_verified_identity

    identity = get_verified_identity(session_id) or {}
    # Tenant + contact budgets must follow OTP-bound account/contacts — not the
    # client path label, and not identity_id (reminted every OTP cycle).
    account_id = str(identity.get("account_id") or "").strip()
    if booking_rate_limited(
        session_id,
        account_id=account_id,
        identity_id=booking_contact_rate_key(
            account_id=account_id,
            phone=str(identity.get("phone") or ""),
            email=str(identity.get("email") or ""),
        ),
        request=request,
    ):
        return {
            "response": "Too many booking attempts. Try again later.",
            "error": "Too many booking attempts. Try again later.",
            "customer_id": data.get("customer_id", "0"),
            "feedback_initiated": 0,
            "usermessage": "Too many booking attempts. Try again later.",
            "forbidden": True,
            "rate_limited": True,
        }

    # Do not print appointment_data / request body — contains patient demographics (PHI).
    appointment_data = {
        "OpenSlotId": str(data.get('open_slot_id', '')),
        "ApptDate": str(data.get('from_date', '')),
        "ReasonId": str(data.get('reason_id', '')),
        "FirstName": str(bound["first_name"]),
        "LastName": str(bound["last_name"]),
        "PatientDob": str(bound["dob"]),
        "MobileNumber": str(bound["phone_number"]),
        "EmailId": str(bound["email"]),
        "SessionID": str(session_id),
        "resourceId": str(data.get('resourceId', '')),
        "locationId": str(data.get('location_selected', '')),
        "isNewPatient":strIsNewPatient,
    }
    response = requests.post(
        f"{base_url}api/Appointment/CB_OnlineScheduling",
        json=appointment_data,
        headers=get_headers(token, practice_name)
    ).text

    if response == 'Appointment scheduled successfully.':
        
        if isReschedule:
            usermessage = (
                f"Appointment Rescheduled successfully for \n Name: {bound['first_name']} {bound['last_name']} !!\n"
                f"Date of Birth: {bound['dob']}\n"
                f"Phone Number: {bound['phone_number']}\n"
                f"Email: {bound['email']}\n"
                f"Location: {data['selected_location_name']}\n"
                f"Provider: {data['selected_provider_pame']}\n"
                f"Reason: {data['selected_reason_name']}\n"
                f"resourceId: {data['resourceId']}\n"
                f"location_selected: {data['location_selected']}\n"
                f"Date: {data['from_date']}\n"
                f"Time: {data['selected_time_slot_text']}"
            )
        else:
            usermessage = (
                f"Appointment booked successfully for \n Name: {bound['first_name']} {bound['last_name']} !!\n"
                f"Date of Birth: {bound['dob']}\n"
                f"Phone Number: {bound['phone_number']}\n"
                f"Email: {bound['email']}\n"
                f"Location: {data['selected_location_name']}\n"
                f"Provider: {data['selected_provider_pame']}\n"
                f"Reason: {data['selected_reason_name']}\n"
                f"resourceId: {data['resourceId']}\n"
                f"location_selected: {data['location_selected']}\n"
                f"Date: {data['from_date']}\n"
                f"Time: {data['selected_time_slot_text']}"
            )
        
        show_custom_message("Appointment scheduled successfully! : book_appointment_api")
        
        customer_id = data.get('customer_id', '0')
        if customer_id == "0":
            practice_token = get_practice_token(practice, request)
            customer_id = get_Customer_id(
                request, practice_token,
                bound['first_name'], bound['last_name'],
                bound['dob'], bound['phone_number'],
                bound['email']
            )
        error_logger.error(f"Book appt succesfull :: {response}", exc_info=True)
        return {
            "response": response,
            'customer_id': customer_id,
            'feedback_initiated': 1,
            "usermessage": usermessage
        }
    else:
        response = "Appointment booking failed please try again after sometime."
    error_logger.error(f"Book appt fail :: {response}", exc_info=True)
    return {
        "response": response,
        'customer_id': data.get('customer_id', '0'),
        'feedback_initiated': 0,
        "usermessage": response
    }

@api_error_handler
def get_locations_api(request, session_id) -> JsonResponse:
    data = json.loads(request.body.decode('utf-8'))
    path = data['path']
    # session_id = data['session_id']
    # data = json.loads(request.body.decode('utf-8'))
    
    log_event(path, "Function call : get_locations_UI", 2513, session_id)
    logger.info('Inside get_locations_UI function')
    
    practice, token, practice_name = get_practice_info(request, path, session_id)
    
    response = requests.get(
        f"{base_url}api/PracticeDetails/CB_GetPractiseDetailsForApptBooking",
        params={"PracticeName": practice_name},
        headers=get_headers(token)
    )
    
    show_custom_message("Function call completed : get_locations_UI")
    log_event(path, "Function call completed : get_locations_UI", 2570, session_id)
    
    return JsonResponse({"response": response.json()})



@api_error_handler
def get_handoff_locations_api(request, session_id) -> JsonResponse:
    data = json.loads(request.body.decode('utf-8'))
    path = data['path']
    
    log_event(path, "Function call : get_locations_UI", 2513, session_id)
    logger.info('Inside get_locations_UI function')
    
    practice, token, practice_name = get_practice_info(request, path, session_id)
    
    response = requests.get(
        f"{base_url}api/Home/CB_GetLocationDetailsFromIOAndCommunicator",
        params={"accountId": practice_name},
        headers=get_headers(token)
    )
    
    show_custom_message("Function call completed : get_locations_UI")
    log_event(path, "Function call completed : get_locations_UI", 2570, session_id)
    
    return JsonResponse({"response": response.json()})




@api_error_handler
def get_providers_api(request, session_id) -> JsonResponse:
    data = json.loads(request.body.decode('utf-8'))
    practice, token, practice_name = get_practice_info(request, data['path'], session_id)
    
    response = requests.get(
        f"{base_url}api/Dropdown/CB_GetPracticePerson",
        params={
            "PracticeName": practice_name,
            "LocationId": data['location_id']
        },
        headers=get_headers(token)
    )
    
    params={
    "PracticeName": practice_name,
    "LocationId": data['location_id']
    }
    
    show_custom_message(f"Function call completed {practice_name} params : {params}: get_providers_api {response.json()}")
    log_event(data['path'], "Function call completed : get_providers_api", 2618, session_id)
    
    return JsonResponse({"response": response.json()})

@api_error_handler
def get_appointment_reasons_api(request, session_id) -> JsonResponse:
    data = json.loads(request.body.decode('utf-8'))
    practice, token, practice_name = get_practice_info(request, data['path'], session_id)
    
    response = requests.get(
        f"{base_url}api/Dropdown/CB_GetAppointmentReasonsList",
        params={"PracticeName": practice_name},
        headers=get_headers(token)
    )
    
    show_custom_message("Function call completed : get_appointment_reasons_api")
    log_event(data['path'], "Function call completed : get_appointment_reasons_api", 2669, data.get('session_id', ''))
    
    return JsonResponse({"response": response.json()})

@api_error_handler
def get_open_slots_api(request, session_id) -> JsonResponse:
    data = json.loads(request.body.decode('utf-8'))
    practice, token, practice_name = get_practice_info(request, data['path'], session_id)
    
    payload = {
        "fromDate": data['from_date'],
        "toDate": data['from_date'],
        "locationIds": str(data['location_id']),
        "appointmentTypeIds": "",
        "reasonIds": str(data['reason_id']),
        "resourceIds": str(data['provider_id']),
        "pageNo": 1,
        "pageSize": 500,
        "isOpenSlotsOnly": True,
        "callFrom": ""
    }
    print(f"Payload for open slot ID ::: {payload}")
    response = requests.post(
        f"{base_url}api/Appointment/CB_GetOpenSlot",
        # "https://welcomformdebug1.maximeyes.com/api/Appointment/CB_GetOpenSlot",
        json=payload,
        headers=get_headers(token, practice_name)
    )
    print(f"Response form open slot ID ::: {response.json()}")
    categorized_slots = categorize_slots(response.json())
    show_custom_message("Function call completed : get_open_slots_api")
    log_event(data['path'], "Function call completed : get_open_slots_ui", 2746, session_id)
    
    # return JsonResponse({"response": response.json()})
    return JsonResponse({"response": categorized_slots})


def categorize_slots(open_slots):
    categorized_slots = {"Morning": [], "Afternoon": [], "Evening": []}
    
    for slot in open_slots:
        time_str = slot["displayTime"]  # Example: '08:00 AM'
        time_obj = datetime.strptime(time_str, "%I:%M %p")
        
        if time_obj.hour >= 6 and time_obj.hour < 12:
            categorized_slots["Morning"].append(slot)
        elif time_obj.hour >= 12 and time_obj.hour < 16:
            categorized_slots["Afternoon"].append(slot)
        else:
            categorized_slots["Evening"].append(slot)
    
    return categorized_slots



@api_error_handler
def get_available_dates_api(request, session_id) -> JsonResponse:
    data = json.loads(request.body.decode('utf-8'))
    practice, token, practice_name = get_practice_info(request, data['path'], session_id)
    
    payload = {
        "FROMDATE": str(data['from_date']),
        "TODATE": str(data['to_date']),
        "LocationIds": str(data['location_id']),
        "ResourceIds": str(data['provider_id']),
        "ReasonIds": str(data['reason_id'])
    }
    
    print(f"payload for available dates ::: {payload}")
    
    response = requests.post(
        f"{base_url}api/Appointment/CB_GetAvailableDatesForAppointment",
        json=payload,
        headers=get_headers(token, practice_name)
    )
    
    show_custom_message("Function call completed : get_available_dates_api")
    return JsonResponse({"response": response.text})

@api_error_handler
def send_otp_api(request, session_id) -> JsonResponse:
    data = json.loads(request.body.decode('utf-8'))
    path = data['path']
    bot_id = path.split('/')[-1]
    
    vendor_info = next(
        (item for item in get_vendor_credentials(bot_id)
         if isinstance(item, dict) and item.get("vendorName") == "WelcomeformAPI"),
        None
    )
    
    if not vendor_info:
        return JsonResponse({"error": "Vendor not found."}, status=400)
    
    phone_number = data.get('phone_number') or ''
    email_id = data.get('email_id') or ''
    try:
        is_sms, is_email, phone_number, email_id = select_single_otp_channel(
            phone_number, email_id
        )
    except ValueError as e:
        return JsonResponse({"error": str(e)}, status=400)
    if is_sms and not phone_number.startswith("+1"):
        phone_number = "+1" + phone_number.replace("-", "").replace(" ", "")
    if is_sms and not sms_destination_allowed(phone_number):
        return JsonResponse(
            {"error": "SMS OTP is not available for this phone number."},
            status=400,
        )

    practice = path.split('/')[-2]
    token = get_practice_token(session_id, practice, request)

    # Tenant SMS/email budgets must key on Welcomeform accountId from bot_id —
    # never the client-supplied path practice label (fresh labels = fresh budgets).
    account_id = str(vendor_info.get("accountId") or vendor_info.get("account_id") or "")
    if not account_id:
        return JsonResponse({"error": "Vendor not found."}, status=400)

    # Preview challenge recipients for send-rate limits. Email here is the
    # single mailbox from select_single_otp_channel; otp_recipient_key collapses
    # alias forms for shared budgets without rewriting the proved identity.
    send_challenge = {
        "phone": _norm_phone(phone_number) if is_sms else "",
        "email": _norm_email(email_id) if is_email else "",
        "is_sms": is_sms,
        "is_email": is_email,
    }
    # Consume the send budget atomically BEFORE CB_SendOTP so concurrent
    # guests cannot all pass a stale read and exceed MAX_OTP_SENDS.
    if not reserve_otp_send(
        session_id, send_challenge, request=request, account_id=account_id
    ):
        return JsonResponse(
            {"error": "Too many OTP requests. Try again later."},
            status=429,
        )
    
    # One code → one recipient. Dual-channel send would mark both contacts proved.
    # Issue a cryptographically random 6-digit code locally so the keyspace
    # dwarfs renewing guess budgets (empty userOTP lets the vendor use 4 digits).
    payload = {
        "userOTP": generate_otp_code(),
        "sessionId": session_id,
        "botId": bot_id,
        "isSms": is_sms,
        "isEmail": is_email,
        "recipientAddress": email_id if is_email else "",
        "recipientPhone": phone_number if is_sms else "",
    }
    
    try:
        response = requests.post(
            f"{base_url}CB_SendOTP",
            json=payload,
            headers=get_headers(token),
            params={"PracticeName": account_id}
        )
    except requests.exceptions.RequestException:
        # Nothing delivered — do not keep tenant/global shared OTP budgets.
        release_otp_send_shared(
            send_challenge, account_id=account_id, request=request
        )
        raise
    # Record the single recipient this OTP was issued to — and the bot/account
    # that issued it so validate cannot re-point the credential label.
    if response.status_code == 200:
        try:
            remember_otp_challenge(
                session_id,
                phone=phone_number if is_sms else "",
                email=email_id if is_email else "",
                is_sms=is_sms,
                is_email=is_email,
                bot_id=bot_id,
                account_id=account_id,
            )
        except ValueError as e:
            return JsonResponse({"error": str(e)}, status=400)
    else:
        # Failed send must not lock patients out of OTP for the tenant/platform.
        release_otp_send_shared(
            send_challenge, account_id=account_id, request=request
        )
    
    # show_custom_message(f"Function call completed : send_otp_api || Response : {response.json()}")
    return JsonResponse({"response": response.json()})

@api_error_handler
def validate_otp_api(request, session_id) -> JsonResponse:
    data = json.loads(request.body.decode('utf-8'))
    path = data['path']
    practice = path.split('/')[-2]
    bot_id = path.split('/')[-1]

    challenge = get_otp_challenge(session_id)
    if not challenge:
        return JsonResponse(
            {"error": "No OTP challenge on record. Request a new code."},
            status=403,
        )
    # OTP was issued for a specific bot/account — refuse path re-pointing.
    if str(challenge.get("bot_id") or "") != str(bot_id):
        return JsonResponse(
            {"error": "OTP challenge is bound to a different practice bot."},
            status=403,
        )
    # Reject malformed codes before burning a guess slot (length must match
    # the keyspace we issue in send_otp_api).
    if not otp_code_is_well_formed(data.get("otp")):
        return JsonResponse(
            {"error": f"OTP must be {OTP_CODE_DIGITS} digits."},
            status=400,
        )
    # Consume a guess slot atomically BEFORE CB_ValidateOTP so parallel requests
    # cannot all pass a read-only check and then spray guesses. Caps are
    # recipient+IP so an outsider cannot lock the owner out of OTP.
    allowed, challenge = reserve_otp_attempt(
        session_id, practice, challenge=challenge, request=request
    )
    if not allowed or not challenge:
        return JsonResponse(
            {"error": "Too many invalid OTP attempts. Try again later."},
            status=429,
        )
    
    vendor_info = next(
        (item for item in get_vendor_credentials(bot_id)
         if isinstance(item, dict) and item.get("vendorName") == "WelcomeformAPI"),
        None
    )
    
    if not vendor_info:
        return JsonResponse({"error": "Vendor not found."}, status=400)

    account_id = str(vendor_info.get("accountId") or vendor_info.get("account_id") or "")
    if not account_id or str(challenge.get("account_id") or "") != account_id:
        return JsonResponse(
            {"error": "OTP challenge is bound to a different account."},
            status=403,
        )
    
    token = get_practice_token(session_id, practice, request)

    # Validate only against the single channel the code was sent to.
    # PracticeName must be the account recorded at send time (not a re-pointed label).
    payload = {
        "userOTP": data['otp'],
        "sessionId": session_id,
        "botId": bot_id,
        "isSms": bool(challenge.get("is_sms")),
        "isEmail": bool(challenge.get("is_email")),
        "recipientAddress": challenge.get("recipient_email") or challenge.get("email") or "",
        "recipientPhone": challenge.get("recipient_phone") or challenge.get("phone") or "",
    }
    response = requests.post(
        f"{base_url}CB_ValidateOTP",
        json=payload,
        headers=get_headers(token),
        params={"PracticeName": account_id}
    )
    show_custom_message("Function call completed : validate_otp_api")
    if otp_response_is_success(response.text):
        # Re-read live challenge — never bind from a stale pre-request snapshot.
        live = get_otp_challenge(session_id)
        if (
            not live
            or str(live.get("challenge_id") or "")
            != str(challenge.get("challenge_id") or "")
        ):
            clear_otp_challenge(session_id)
            return JsonResponse(
                {"error": "OTP challenge expired. Request a new code."},
                status=403,
            )
        try:
            store_otp_verified_identity(
                session_id,
                practice,
                data,
                bot_id=bot_id,
                account_id=account_id,
                challenge=live,
            )
        except ValueError as e:
            if record_otp_failure(
                session_id, practice, challenge=live, request=request
            ):
                return JsonResponse(
                    {"error": "Too many invalid OTP attempts. Try again later."},
                    status=429,
                )
            return JsonResponse({"error": str(e)}, status=403)
        clear_otp_failures(
            session_id, practice, challenge=live, request=request
        )
    else:
        if record_otp_failure(
            session_id, practice, challenge=challenge, request=request
        ):
            return JsonResponse(
                {"error": "Too many invalid OTP attempts. Try again later."},
                status=429,
            )
    return JsonResponse({"response": response.text})

@api_error_handler
def get_patient_appointment_api(request, session_id) -> JsonResponse:
    data = json.loads(request.body.decode('utf-8'))
    patient_id = data.get('patient_id')
    
    if not patient_id:
        return JsonResponse({"error": "Missing patient ID."}, status=400)
    
    practice, token, _ = get_practice_info(request, data['path'], session_id)
    from chat_bot.Helper.supported_features import (
        CB_ALLOW_APPOINTMENT_CANCELING,
        CB_ALLOW_APPOINTMENT_CONFIRMATIONS,
        CB_ALLOW_APPOINTMENT_RESCHEDULING,
        CB_ALLOW_APPOINTMENT_STATUS_CHECKING,
        deny_unless_any_feature,
    )

    bot_id = bot_id_from_path(data.get("path", ""))
    denied_feature = deny_unless_any_feature(
        session_id,
        (
            CB_ALLOW_APPOINTMENT_STATUS_CHECKING,
            CB_ALLOW_APPOINTMENT_CANCELING,
            CB_ALLOW_APPOINTMENT_RESCHEDULING,
            CB_ALLOW_APPOINTMENT_CONFIRMATIONS,
        ),
        bot_id=bot_id,
    )
    if denied_feature:
        return denied_feature
    denied = deny_unbound_patient(
        session_id, practice, patient_id, bot_id=bot_id
    )
    if denied:
        return denied
    
    response = requests.get(
        f"{base_url}api/Appointment/CB_getAppointment",
        params={"patientNumber": patient_id},
        headers=get_headers(token)
    )
    
    show_custom_message("Function call completed : get_patient_appointment_api")
    return JsonResponse({"response": response.json()})



def _schedule_belongs_to_patient(token: str, patient_id: Any, schedule_id: Any) -> bool:
    """Confirm ptScheduleID appears on CB_getAppointment for the OTP-bound patient."""
    try:
        response = requests.get(
            f"{base_url}api/Appointment/CB_getAppointment",
            params={"patientNumber": patient_id},
            headers=get_headers(token),
            timeout=30,
        )
        if response.status_code != 200:
            return False
        rows = response.json()
        if not isinstance(rows, list):
            return False
        target = str(schedule_id)
        for item in rows:
            if not isinstance(item, dict):
                continue
            for key in (
                "patientScheduleId",
                "ptScheduleID",
                "PtScheduleID",
                "scheduleId",
                "ScheduleID",
                "appointmentId",
                "appointmentID",
            ):
                if key in item and str(item.get(key)) == target:
                    return True
        return False
    except Exception:
        return False


@api_error_handler
def cancel_appointment_api(request, session_id) -> Dict[str, Any]:
    """
    Cancel an existing appointment and optionally prepare for rescheduling.
    Returns a dictionary with response status and additional information.
    """
    data = json.loads(request.body.decode('utf-8'))
    # Do not print cancel request body — contains patient / appointment PHI.
    schedule_id = data.get('schedule_id')
    if not schedule_id:
        error_logger.error(
            "Missing schedule_id for appointment cancellation",
            extra={"schedule_id": bool(schedule_id)},
        )
        return {
            "response": "Failed to cancel appointment: Missing required information",
            "feedback_initiated": 0,
        }

    path = data.get("path") or ""
    practice = path.split("/")[-2] if "/" in path else ""
    from chat_bot.Helper.supported_features import (
        CB_ALLOW_APPOINTMENT_CANCELING,
        feature_forbidden_dict,
    )

    bot_id = bot_id_from_path(path)
    # Cancel always requires canceling — never trust client IsAppointmentIsReschedule
    # to swap in CB_ALLOW_APPOINTMENT_RESCHEDULING when cancel is disabled.
    denied_feature = feature_forbidden_dict(
        session_id,
        CB_ALLOW_APPOINTMENT_CANCELING,
        bot_id=bot_id,
        customer_id=data.get("customer_id", "0"),
    )
    if denied_feature:
        return denied_feature

    # Always cancel as the OTP-bound patient — never the request's patient_id.
    bound_patient_id = get_otp_bound_patient_id(session_id, practice, bot_id=bot_id)
    if not bound_patient_id:
        error_logger.error(
            "Cancel blocked: no OTP-bound patient on session",
            extra={"practice": practice},
        )
        return {"response": "Not authorized for this patient.", "feedback_initiated": 0}

    client_patient_id = data.get("patient_id")
    if client_patient_id not in (None, "") and str(client_patient_id) != str(
        bound_patient_id
    ):
        error_logger.error(
            "Cancel blocked: client patient_id does not match OTP binding",
            extra={"practice": practice},
        )
        return {"response": "Not authorized for this patient.", "feedback_initiated": 0}

    token = get_welcomeform_token(practice, request, session_id)
    if not token:
        return {
            "response": "Failed to cancel appointment: practice authentication failed",
            "feedback_initiated": 0,
        }
    error_logger.info(
        "Retrieved token for appointment cancellation",
        extra={"token_present": True},
    )

    # Ownership of the appointment itself — patient label alone is not enough.
    if not _schedule_belongs_to_patient(token, bound_patient_id, schedule_id):
        error_logger.error(
            "Cancel blocked: schedule_id not listed for OTP-bound patient",
            extra={"practice": practice},
        )
        return {
            "response": "Not authorized for this appointment.",
            "feedback_initiated": 0,
        }

    response = requests.post(
        f"{base_url}api/Appointment/CB_CancelAppointment",
        params={
            "patientNumber": bound_patient_id,
            "ptScheduleID": schedule_id,
        },
        headers=get_headers(token),
    )

    response_data = response.json()

    if not response_data.get("status"):
        return {
            "response": "Failed to cancel appointment.",
            "feedback_initiated": 0,
            "customer_id": data.get("customer_id"),
        }

    if not data.get("IsAppointmentIsReschedule"):
        usermessage = (
            f"Appointment canceled successfully for : \nName: {data.get('first_name')} {data.get('last_name')}\n"
            f"Location: {data.get('selected_location_name')}\n"
            f"Provider: {data.get('selected_provider_pame')}\n"
            f"Reason: {data.get('selected_reason_name')}\n"
            f"Date: {data.get('appt_date')}\n"
            f"Time: {data.get('appt_time')}"
        )

        update_chat_history(request, session_id, "assistant", usermessage)
        show_custom_message("Appointment canceled successfully : cancel_appointment_api")

        return {
            "response": usermessage,
            "feedback_initiated": 1,
            "customer_id": data.get("customer_id"),
        }

    return {
        "response": "Appointment cancelled successfully.",
        "feedback_initiated": 0,
        "customer_id": data.get("customer_id"),
    }




_WFM_INSURANCE_ID_KEYS = (
    "welcomeform_Insurace_Data_ID",
    "welcomeform_Insurance_Data_ID",
    "wfmInsuranceId",
    "WFMInsuranceId",
    "id",
)
_INSURANCE_COMPANY_REL_ID_KEYS = (
    "customeR_INS_COMPANY_REL_ID",
    "customer_INS_COMPANY_REL_ID",
    "customerInsCompanyRelId",
    "CustomerInsCompanyRelId",
    "CUSTOMER_INS_COMPANY_REL_ID",
)


def _insurance_id_is_unset(value: Any) -> bool:
    return value is None or str(value).strip() in ("", "0", "None", "null")


def _customer_insurance_rows(token: str, customer_id: Any) -> list:
    """WelcomeForm insurance rows for the OTP-bound customer (fail closed)."""
    try:
        response = requests.get(
            f"{base_url}api/Insurance/CB_GetWelcomeFormInsuranceData?patientNumber={customer_id}",
            headers=get_headers(token),
            timeout=30,
        )
        if response.status_code != 200:
            return []
        rows = response.json()
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def _row_has_insurance_id(item: dict, target: str, keys: tuple) -> bool:
    for key in keys:
        if key in item and str(item.get(key)) == target:
            return True
    return False


def _insurance_id_belongs_to_customer(token: str, customer_id: Any, wfm_insurance_id: Any) -> bool:
    """Confirm the WelcomeForm insurance row is listed for the OTP-bound customer."""
    if _insurance_id_is_unset(wfm_insurance_id):
        return False
    target = str(wfm_insurance_id)
    for item in _customer_insurance_rows(token, customer_id):
        if isinstance(item, dict) and _row_has_insurance_id(
            item, target, _WFM_INSURANCE_ID_KEYS
        ):
            return True
    return False


def _insurance_rel_id_belongs_to_customer(
    token: str, customer_id: Any, company_rel_id: Any
) -> bool:
    """Confirm MaximEyes customeR_INS_COMPANY_REL_ID belongs to this customer."""
    if _insurance_id_is_unset(company_rel_id):
        return False
    target = str(company_rel_id)
    for item in _customer_insurance_rows(token, customer_id):
        if isinstance(item, dict) and _row_has_insurance_id(
            item, target, _INSURANCE_COMPANY_REL_ID_KEYS
        ):
            return True
    return False


def insurance_sync_ids_belong_to_customer(
    token: str,
    customer_id: Any,
    *,
    wfm_insurance_id: Any = None,
    company_rel_id: Any = None,
) -> bool:
    """
    Every non-zero insurance key in a sync payload must appear on this customer's
    WelcomeForm list. Unset (0) ids mean "create" and do not need a match.
    """
    check_wfm = not _insurance_id_is_unset(wfm_insurance_id)
    check_rel = not _insurance_id_is_unset(company_rel_id)
    if not check_wfm and not check_rel:
        return True
    rows = _customer_insurance_rows(token, customer_id)
    if check_wfm:
        target = str(wfm_insurance_id)
        if not any(
            isinstance(item, dict)
            and _row_has_insurance_id(item, target, _WFM_INSURANCE_ID_KEYS)
            for item in rows
        ):
            return False
    if check_rel:
        target = str(company_rel_id)
        if not any(
            isinstance(item, dict)
            and _row_has_insurance_id(item, target, _INSURANCE_COMPANY_REL_ID_KEYS)
            for item in rows
        ):
            return False
    return True


@api_error_handler
def delete_insurance_api(request, session_id) -> JsonResponse:
    data = json.loads(request.body.decode('utf-8'))
    path = data['path']
    WfmInsuranceId = data.get('WfmInsuranceId', 0)
    customer_id = data.get('customer_id') or data.get('ptCustomerId') or data.get('customerId')
    
    log_event(path, "Function call : delete_insurance_UI", 2513, session_id)
    logger.info('Inside delete_insurance_UI function')
    
    practice, token, practice_name = get_practice_info(request, path, session_id)
    from chat_bot.Helper.supported_features import (
        CB_ACCEPT_INSURANCE_DETAILS,
        deny_unless_feature,
    )

    bot_id = bot_id_from_path(path)
    denied_feature = deny_unless_feature(
        session_id, CB_ACCEPT_INSURANCE_DETAILS, bot_id=bot_id
    )
    if denied_feature:
        return denied_feature
    denied = deny_unbound_customer(
        session_id, practice, customer_id, bot_id=bot_id
    )
    if denied:
        return denied
    if not WfmInsuranceId:
        return JsonResponse({"error": "Missing insurance id."}, status=400)
    if not _insurance_id_belongs_to_customer(token, customer_id, WfmInsuranceId):
        return JsonResponse({"error": "Not authorized for this insurance record."}, status=403)
    
    response = requests.get(
        f"{base_url}api/Insurance/CB_DeleteInsurance?WFMInsuranceId={WfmInsuranceId}",
        headers=get_headers(token)
    )
    
    show_custom_message("Function call completed : delete_insurance_UI")
    log_event(path, "Function call completed : delete_insurance_UI", 2570, session_id)
    
    if response.status_code == 200:
        response_text = response.text.strip()
        return JsonResponse({"response": response_text})
    else:
        return JsonResponse({"error": "Failed to delete Insurance."}, status=500)

@api_error_handler
def save_insurance_maximeyes_api(request, session_id) -> JsonResponse:
    data = json.loads(request.body.decode('utf-8'))
    path = data['path']
    ptCustomerId = data.get('ptCustomerId')
    if ptCustomerId in (None, ""):
        return JsonResponse({"error": "Missing customer id."}, status=400)
    ptCustomerId = int(ptCustomerId)
    
    log_event(path, "Function call : save_insurance_maximeyes_api", 2513, session_id)
    logger.info('Inside save_insurance_maximeyes_api function')
    
    practice, token, practice_name = get_practice_info(request, path,session_id)
    from chat_bot.Helper.supported_features import (
        CB_ACCEPT_INSURANCE_DETAILS,
        deny_unless_feature,
    )

    bot_id = bot_id_from_path(path)
    denied_feature = deny_unless_feature(
        session_id, CB_ACCEPT_INSURANCE_DETAILS, bot_id=bot_id
    )
    if denied_feature:
        return denied_feature
    denied = deny_unbound_customer(
        session_id, practice, ptCustomerId, bot_id=bot_id
    )
    if denied:
        return denied
    
    response = requests.post(
        f"{base_url}api/Insurance/CB_SyncInsurranceToMaximEyes?ptCustomerId={ptCustomerId}",
        headers=get_headers(token)
    )
    
    show_custom_message("Function call completed : save_insurance_maximeyes_api")
    log_event(path, "Function call completed : save_insurance_maximeyes_api", 2570, session_id)
    
    if response.status_code == 200:
        response_text = response.text.strip()
        return JsonResponse({"response": response_text})
    else:
        return JsonResponse({"error": "Failed to sync Insurance."}, status=500)



@api_error_handler
def get_preference_link_api(request, session_id) -> JsonResponse:
    try:
        data = json.loads(request.body.decode('utf-8'))
        path = data.get('path', '')
        preference_keys = ["CB_CONTACT_PAGE_LINK"]

        practice, token, practice_name = get_practice_info(request, path, session_id)

        try:
            response = requests.post(
                f"{base_url}/api/home/CB_Get_Preferances",
                json=preference_keys,
                headers= {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {token}'
            }
                )
        except Exception as e:
            print(f"Yess errror :: {e}")

        response.raise_for_status()  # Raises error for HTTP 4xx/5xx

        print(f"Response from preferences API: {response.json()}")
        return JsonResponse({"response": response.json()})

    except requests.RequestException as e:
        print(f"Request failed: {e}")
        return JsonResponse({"error": "Failed to fetch preferences"}, status=500)
    except Exception as e:
        print(f"Unexpected error: {e}")
        return JsonResponse({"error": "Something went wrong"}, status=500)

