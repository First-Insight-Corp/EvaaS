from django.contrib import admin
from django.urls import path,include

import chat_bot.transcribe
import chat_bot.transcribe.transcribe
from. import views
from django.urls import re_path
import chat_bot.API.AppointmentAPI
# import chat_bot.API.AppointmentAPI
from django.conf import settings
from django.conf.urls.static import static


urlpatterns = [
    path("api/anonymous-token/", views.AnonymousTokenView.as_view(), name="anonymous-token"),

    path("chatbot_view", views.chatbot_view, name="chatbot_view"),
    path("homeSessionApi", views.homeSessionApi, name="homeSessionApi"),
    # path("homeSessionApi", views.homeSessionApi, name="homeSessionApi"),
    # path("cancel_appointment_ui", views.cancel_appointment_ui, name="cancel_appointment_ui"),  
    

    # path("get_providers_ui", views.get_providers_ui, name="get_providers_ui"),
    # path("get_appointment_reasons_ui", views.get_appointment_reasons_ui, name="get_appointment_reasons_ui"),
    # path("get_open_slots_ui", views.get_open_slots_ui, name="get_open_slots_ui"),
    # path("get_available_dates_ui", views.get_available_dates_ui, name="get_available_dates_ui"),
    # path("send_otp_ui", views.send_otp_ui, name="send_otp_ui"),
    # path("validate_otp_ui", views.validate_otp_ui, name="validate_otp_ui"),
    # path("get_patient_appointment", views.get_patient_appointment, name="get_patient_appointment"),
    # path("get_locations_ui", chat_bot.API.AppointmentAPI.get_locations_UI, name="get_locations_ui"),
    # path("book_appointment_ui", chat_bot.API.AppointmentAPI.book_appointment_ui, name="book_appointment_ui"),
    
    path("cancel_appointment_ui", chat_bot.API.AppointmentAPI.cancel_appointment_ui, name="cancel_appointment_ui"),  
    path("get_patient_appointment", chat_bot.API.AppointmentAPI.get_patient_appointment, name="get_patient_appointment"),
    path("validate_otp_ui", chat_bot.API.AppointmentAPI.validate_otp_ui, name="validate_otp_ui"),
    path("send_otp_ui", chat_bot.API.AppointmentAPI.send_otp_ui, name="send_otp_ui"),
    path("get_available_dates_ui", chat_bot.API.AppointmentAPI.get_available_dates_ui, name="get_available_dates_ui"),
    path("get_open_slots_ui", chat_bot.API.AppointmentAPI.get_open_slots_ui, name="get_open_slots_ui"),
    path("get_appointment_reasons_ui", chat_bot.API.AppointmentAPI.get_appointment_reasons_ui, name="get_appointment_reasons_ui"),
    path("get_patient_insurrance_details", views.get_patient_insurrance_details, name="get_patient_insurrance_details"), 
    path("sync_insurance_data", views.sync_insurance_data, name="sync_insurance_data"), 
    path("get_providers_ui", chat_bot.API.AppointmentAPI.get_providers_ui, name="get_providers_ui"),
    path("get_locations_ui", chat_bot.API.AppointmentAPI.get_locations_UI, name="get_locations_ui"),
    path("book_appointment_ui", chat_bot.API.AppointmentAPI.book_appointment_ui, name="book_appointment_ui"),
    path('emergency_view', views.emergency_view, name='emergency_view'),

    path("upload_card_api", views.upload_card_api, name="upload_card_api"),
    path("get_handoff_location_api", chat_bot.API.AppointmentAPI.get_handoff_location_api, name="get_handoff_location_api"),
    
    path("update_appointment_status", views.update_appointment_status, name="update_appointment_status"),
    path("get_patient_appointment_status", views.get_patient_appointment_status, name="get_patient_appointment_status"),

    path("generate_transcript", chat_bot.transcribe.transcribe.generate_transcript , name="generate_transcript"),
    path("reset_chat_session", views.reset_chat_session, name="reset_chat_session"),
    path("save_user_ratings", views.save_user_ratings, name="save_user_ratings"),
    path("save_bot_chats", views.save_bot_chats, name="save_bot_chats"),
    path("save_user_chats", views.save_user_chats, name="save_user_chats"),
    path("getAItags", views.get_tags_cs, name="get_tags_cs"),
    path("get_customer_id_from_details", views.get_customer_id_from_details, name="get_customer_id_from_details"),
    path("get_customer_id_from_details_for_evaas", views.get_customer_id_from_details_for_evaas, name="get_customer_id_from_details_for_evaas"),
    
    path("<str:env>/<str:base>/<str:id>", views.home_practice, name="home_practice"),  
    path("<str:base>/<str:id>", views.home_practice_redirect, name="home_practice_redirect"),
    
    path("get_optical_order_status_ui", views.get_optical_order_status_ui, name="get_optical_order_status_ui"),
    # path("test", views.test, name="test"),
    # path("get_tags_cs", views.get_tags_cs, name="get_tags_cs"),
    path("send_email_transcription", views.send_email_transcription, name="send_email_transcription"),
    path("contact_link_message", views.contact_link_message, name="contact_link_message"),
    path("handoff_to_staff", views.handoff_to_staff, name="handoff_to_staff"),
    path("delete_insurance_ui", chat_bot.API.AppointmentAPI.delete_insurance_UI, name="delete_insurance_ui"),
    path("save_insurance_maximeyes_ui", chat_bot.API.AppointmentAPI.save_insurance_maximeyes_UI, name="save_insurance_maximeyes_ui"),
    path("get_user_chat_history", views.get_user_chat_history, name="get_user_chat_history"),
    path("mark-session-complete", views.mark_session_complete_endpoint, name="mark_session_complete"),
    path("get-business-details", views.get_business_details, name='get_business_details'),
    
]
if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)