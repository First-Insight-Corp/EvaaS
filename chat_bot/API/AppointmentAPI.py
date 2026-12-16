# from django.views.decorators.csrf import csrf_exempt, csrf_protect
# import json
# from chat_bot.Helper.delay_config import log_event
# from chat_bot.views import get_welcomeform_token, get_Customer_id, update_chat_history
# from chat_bot.config import base_url

# """


# views.py -> remove completely from here

# API -> 

# AppointmentAPI.py
# ChatAPI.py 

# def book appt UI 



# DataAccess ->

# AppointmentDA.py


# """

# from django.http import JsonResponse
# import json
# # from .book_appointment_api import book_appointment_api
# from chat_bot.DataAccess.AppointmentDA import book_appointment_api
# from .ChatAPI import update_chat_history_api

# @csrf_protect
# def book_appointment_ui(request):
#     data = json.loads(request.body.decode('utf-8'))
#     session_id = data.get('session_id', '')
#     path = data.get('path', '')
#     print(f'Got our session id here in appointment api ========================================= {session_id}')
#     log_event(path, "Function call : book_appointment_ui", 2755, session_id)

#     try:
#         if request.method == "POST":
#             response = book_appointment_api(request, session_id, path)
#             update_chat_history_api(request, session_id, path, response['usermessage'], response['customer_id'], data.get('chat_source', ''))
#             # update_chat_history(request, session_id, "assistant", response['usermessage'])
#             # update_chat_history(request, session_id, "assistant",  usermessage2)

#             usermessage2 = "Do you need further Assistance (Yes/No)"
#             update_chat_history_api(request, session_id, path, usermessage2 , response['customer_id'], data.get('chat_source', ''))

#             return JsonResponse(response)
#     except Exception as e :
#         print(f"E from the appointment api py file ::::::: {e}")


#==================================================


from django.views.decorators.csrf import csrf_exempt
from django.http import JsonResponse
import json
from chat_bot.views import get_visitor_id_from_request
# from chat_bot.DataAccess.AppointmentDA import (
from chat_bot.DataAccess.AppointmentDA import (
    book_appointment_api,
    get_locations_api,
    get_providers_api,
    get_appointment_reasons_api,
    get_open_slots_api,
    get_available_dates_api,
    send_otp_api,
    validate_otp_api,
    get_patient_appointment_api,
    cancel_appointment_api,
    get_preference_link_api,
    get_handoff_locations_api,
    delete_insurance_api,
    save_insurance_maximeyes_api
)
from .ChatAPI import update_chat_history_api
from chat_bot.Helper.delay_config import log_event
from chat_bot.Helper.handle_exception import handle_exception
from chat_bot.Helper.logging_config import error_logger
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated

# Define a decorator to handle exceptions and logging
def exception_handler(func):
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            handle_exception(e)
            error_logger.error(f"An error occurred in AppointmentAPI: {e}", exc_info=True)
    return wrapper


# Define a decorator to handle CSRF and JSON parsing
def api_handler(func):
    @csrf_exempt
    def wrapper(request, *args, **kwargs):
        if request.method != "POST":
            return JsonResponse({"error": "Only POST requests are allowed"})
        
        try:
            data = json.loads(request.body.decode('utf-8'))
            return func(request, data, *args, **kwargs)
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON payload"})
    return wrapper


# API endpoints
@api_handler
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def book_appointment_ui(request, data):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: book_appointment_ui", session_id) 

    path = data.get('path', '')
    phone_number = data.get('phone_number', '')
    log_event(path, "Function call : book_appointment_ui", 2755, session_id)
    data = json.loads(request.body.decode('utf-8'))
    locationName = str(data.get('selected_location_name', ''))

    # Client JS OTP is not enough — require server-side OTP identity for this bot.
    from chat_bot.Helper.verified_patient import (
        bot_id_from_path,
        get_otp_bound_lookup_fields,
    )
    practice = path.split("/")[-2] if path else ""
    if not get_otp_bound_lookup_fields(
        session_id, practice, bot_id=bot_id_from_path(path)
    ):
        return JsonResponse({"error": "OTP verification required."}, status=403)

    response = book_appointment_api(request, session_id, path)
    if response.get("rate_limited"):
        return JsonResponse(
            {"error": response.get("error") or "Too many booking attempts."},
            status=429,
        )
    if response.get("forbidden"):
        return JsonResponse(
            {"error": response.get("error") or "OTP verification required."},
            status=403,
        )
    update_chat_history_api(request, session_id, path, response['usermessage'], response['customer_id'], data.get('chat_source', ''),phone_number,locationName)
    usermessage2 = "Do you need further Assistance? (Yes/No)"
    update_chat_history_api(request, session_id, path, usermessage2, response['customer_id'], data.get('chat_source', ''),phone_number,locationName)
    
    return JsonResponse(response)


# @api_handler
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def get_locations_UI(request):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: get_locations_UI", session_id) 
    return get_locations_api(request, session_id)

# @api_handler
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def get_handoff_location_api(request):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: get_handoff_location_api", session_id)
    return get_handoff_locations_api(request, session_id)


# @api_handler
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def get_providers_ui(request):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: sendget_providers_ui_otp_ui", session_id) 
    return get_providers_api(request, session_id)


# @api_handler
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def get_appointment_reasons_ui(request):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: get_appointment_reasons_ui", session_id) 
    return get_appointment_reasons_api(request, session_id)


# @api_handler
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def get_open_slots_ui(request):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: get_open_slots_ui", session_id) 
    return get_open_slots_api(request, session_id)

# @api_handler
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def get_contact_page_link(request):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: get_contact_page_link", session_id) 
    return get_preference_link_api(request, session_id)


# @api_handler
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def get_available_dates_ui(request):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: get_open_slots_ui", session_id) 
    return get_available_dates_api(request, session_id)


# @api_handler
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def send_otp_ui(request):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: send_otp_ui", session_id) 
    return send_otp_api(request, session_id)


# @api_handler
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def validate_otp_ui(request):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: send_otp_ui", session_id) 
    return validate_otp_api(request, session_id)


# @api_handler
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def get_patient_appointment(request):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: get_open_slots_ui", session_id) 
    return get_patient_appointment_api(request, session_id)


@api_handler
@api_view(["POST"]) 
@permission_classes([IsAuthenticated])
def cancel_appointment_ui(request, data):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: get_open_slots_ui", session_id) 
    path = data.get('path', '')
    phone_number = data.get('phone_number', '')
    log_event(path, "Function call : cancel_appointment_ui", 220, session_id)
    
    response = cancel_appointment_api(request, session_id)
    if response.get("forbidden"):
        return JsonResponse(
            {"error": response.get("error") or "This action is not enabled for this practice."},
            status=403,
        )
    update_chat_history_api(request, session_id, path, response['response'], response['customer_id'], data.get('chat_source', ''),phone_number)
    usermessage2 = "Do you need further Assistance? (Yes/No)"
    update_chat_history_api(request, session_id, path, usermessage2, response['customer_id'], data.get('chat_source', ''),phone_number)
    
    return JsonResponse({"response": response["response"], 'feedback_initiated': response["feedback_initiated"]})


# @api_handler
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def delete_insurance_UI(request):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: send_otp_ui", session_id) 
    return delete_insurance_api(request, session_id)

# @api_handler
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def save_insurance_maximeyes_UI(request):
    session_id = get_visitor_id_from_request(request)
    print("Visitor ID from token: send_otp_ui", session_id) 
    return save_insurance_maximeyes_api(request, session_id)

