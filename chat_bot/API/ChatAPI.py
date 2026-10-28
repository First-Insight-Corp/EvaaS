# from django.http import JsonResponse
# import requests
# import json
# from django.views.decorators.csrf import csrf_exempt
# import json
# from chat_bot.Helper.delay_config import log_event
# from chat_bot.views import get_welcomeform_token, get_Customer_id, get_practice_token, chat_history_api, chat_sent, update_chat_history, api_logger
# from chat_bot.config import base_url
# import copy

# from chat_bot.Helper.logging_config import error_logger


# from asgiref.sync import sync_to_async
# import threading

# api_event = threading.Event()

# l = []

# def update_chat_history_api(request, session_id, path, usermessage, customer_id, chat_source):
    
#     try:
#         print(f'Got our session id here in chatapi 22========================================= {session_id}')
#         update_chat_history(request, session_id, "assistant", usermessage)
#         chat_sent(usermessage, session_id, customer_id, chat_source)
#         practice_token = get_practice_token(path.split('/')[-2], request)
        
#         history_thread = threading.Thread(target=chat_history_api, args=(path, practice_token))
#         history_thread.start()  # Start the thread for the chat history API call
#         api_event.clear()

#         # chat_history_api(path, practice_token)
#     except Exception as e:
#         error_logger.error(f"Error while updating chat in chat API file: {e}", exc_info=True)
#         print(f"An error occurred while updating chat history 1: {e}")


#=============================================================================================================
from django.http import JsonResponse
import requests
import json
from django.views.decorators.csrf import csrf_exempt
import json
from chat_bot.Helper.delay_config import log_event
from chat_bot.views import get_welcomeform_token, get_Customer_id, get_practice_token, chat_history_api, chat_sent, update_chat_history, api_logger
from chat_bot.config import base_url
import copy

from chat_bot.Helper.logging_config import error_logger


from asgiref.sync import sync_to_async
import threading

api_event = threading.Event()

l = []

def update_chat_history_api(request, session_id, path, usermessage, customer_id, chat_source,phone_number='',locationName = 'Main Clinic'):
    
    try:
        print(f'Got our session id here in chatapi 22========================================= {session_id}')
        update_chat_history(request, session_id, "assistant", usermessage)
        chat_sent(usermessage, session_id, customer_id, chat_source,phone_number,0,0,locationName)
        practice_token = get_practice_token(path.split('/')[-2], request)
        
        history_thread = threading.Thread(target=chat_history_api, args=(path, practice_token, request))
        history_thread.start()  # Start the thread for the chat history API call
        api_event.clear()

        # chat_history_api(path, practice_token)
    except Exception as e:
        error_logger.error(f"Error while updating chat in chat API file: {e}", exc_info=True)
        print(f"An error occurred while updating chat history 1: {e}")

