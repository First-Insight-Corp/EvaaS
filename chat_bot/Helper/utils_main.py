import json
from datetime import datetime, time
import requests
from django.http import JsonResponse
from .delay_config import log_event
from chat_bot.config import base_url

## getting authentication token

# def get_practice_token(practice) -> str:
#     """
#         Get authentication token using vendor and account credentials.
#     """
#     print("Get practice authentication token")
#     auth_url = "https://aiassistant2.eyeclinic.ai:444/AuthenticateV2"

#     auth_payload = None

#     practices_dictionary = {
#         "REMOVED_WELCOMEFORM_SECRET":[
            
#                 {
#                     "vendorName": "MaximEyesIO",
#                     "accountId": "REMOVED_WELCOMEFORM_SECRET",
#                     "vendorId": "REMOVED_WELCOMEFORM_SECRET",
#                     "vendorPassword": "REMOVED_WELCOMEFORM_SECRET",
#                     "accountPassword": "REMOVED_WELCOMEFORM_SECRET"
#                 },
#                 {
#                     "vendorName": "Chatbot",
#                     "accountId": "REMOVED_WELCOMEFORM_SECRET",
#                     "vendorId": "REMOVED_WELCOMEFORM_SECRET",
#                     "vendorPassword": "REMOVED_WELCOMEFORM_SECRET",
#                     "accountPassword": "REMOVED_WELCOMEFORM_SECRET"
#                 },
#                 {
#                     "vendorName": "WelcomeformAPI",
#                     "accountId": "REMOVED_WELCOMEFORM_SECRET",
#                     "vendorId": "REMOVED_WELCOMEFORM_SECRET",
#                     "vendorPassword": "REMOVED_WELCOMEFORM_SECRET",
#                     "accountPassword": ""
#                 }
#         ],
#         "sebia": [
#                 {
#                     "vendorName": "MaximEyesIO",
#                     "accountId": "sebia",
#                     "vendorId": "REMOVED_WELCOMEFORM_SECRET",
#                     "vendorPassword": "REMOVED_WELCOMEFORM_SECRET",
#                     "accountPassword": "REMOVED_WELCOMEFORM_SECRET"
#                 },
#                 {
#                     "vendorName": "Chatbot",
#                     "accountId": "sebia",
#                     "vendorId": "REMOVED_WELCOMEFORM_SECRET",
#                     "vendorPassword": "REMOVED_WELCOMEFORM_SECRET",
#                     "accountPassword": "REMOVED_WELCOMEFORM_SECRET"
#                 },
#                 {
#                     "vendorName": "WelcomeformAPI",
#                     "accountId": "REMOVED_WELCOMEFORM_SECRET",
#                     "vendorId": "REMOVED_WELCOMEFORM_SECRET",
#                     "vendorPassword": "REMOVED_WELCOMEFORM_SECRET",
#                     "accountPassword": ""
#                 }
#             ]
#     }
#     try :
#         for val in practices_dictionary[f'{practice}']:
#             if val["vendorName"] == "Chatbot":
#                 auth_payload = val
#     except Exception as e:
#         print(f'Error in authentication :: {e}')

#     headers = {'Content-Type': 'application/json'}
#     try:
#         auth_response = requests.post(auth_url, json=auth_payload, headers=headers)
#         auth_response.raise_for_status()
#         response_json = auth_response.json()

#         if response_json.get('isToken'):
#             print(response_json)
#             return response_json.get('token')
#         else:
#             return f"Error message: {response_json.get('ErrorMessage')}"
#     except requests.RequestException as e:
#         return f"Authentication failed: {str(e)}"
#     except json.JSONDecodeError:
#         return "Failed to decode JSON response"  
    
def get_vendor_credentials(bot_id):

    base_urls = f"{base_url}/api/PracticeDetails/CB_GetVendorsCredentialsFromBotID"
    
    params = {"BotID": bot_id}

    try:

        response = requests.get(base_urls, params=params, timeout=10)
        response.raise_for_status()  
        
        return response.json()
    
    except requests.exceptions.RequestException as e:
        return {"error": f"Request failed: {str(e)}"}
    

def get_api_welcome_token(request):

    data = json.loads(request.body.decode('utf-8'))
    path = data.get('path', '')
    bot_id = path.split('/')[-1]

    result = get_vendor_credentials(bot_id)
    vendor_name_to_find = "WelcomeformAPI"
    result = next((item for item in result if isinstance(item, dict) and item.get("vendorName") == vendor_name_to_find), None)
    # result = next((item for item in data if item["vendorName"] == vendor_name_to_find), None)
    url = f"{base_url}/Authenticate"

    print(f"Call for Payload from get_api_welcome_token part :::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::: {result}")
    payload = {
        "vendorId": result["vendorId"],          
        "vendorPassword": result["vendorPassword"], 
        "accountId": result["accountId"]        
    }

    print(f"Payload from get_api_welcome_token part :::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::: {payload}")

    headers = {
        "Content-Type": "application/json"
    }

    try:
        response = requests.post(url, json=payload, headers=headers)
        
        # Check if the response is successful
        if response.status_code == 200:
            # Assuming the response is plain text with the token
            token = response.text.strip()  # Remove any surrounding whitespace
            return token
        else:
            print(f"API call failed with status code {response.status_code}: {response.text}")

    except requests.RequestException as e:
        print(f"API call failed: {str(e)}")
    return None



# getting optical order status
def get_optical_order_status(request, patient_number):
    print(f"Patient Number :::::::::::::::::::: {patient_number}")
    data = json.loads(request.body.decode('utf-8'))
    session_id = data.get('session_id', '')
    path = data.get('path', '')
    log_event(path, "Function call : get_optical_order_status (file Name : utils_main.py)", 151, session_id)
    
    url = f"{base_url}/api/Appointment/CB_GetOpticalOrderStatus?patientNumber={patient_number}"
    bearer_token = get_api_welcome_token(request)
    headers = {
        "Authorization": f"Bearer {bearer_token}",
    }
    
    response = requests.get(url, headers=headers)
    data = response.json()
    if response.status_code == 200:
        log_event(path, "Function call completed : get_optical_order_status (file Name : utils_main.py)", 163, session_id)
        if data:
            return data  # Return the complete parsed response
        else:
            return "No Optical order status data found for this user"
    else:
        return {"error": f"Error {response.status_code}: {response.text}"}




# getting balance information 
# def get_balance_info_status(patient_number):
#     url = f"{base_url}/api/Appointment/CB_GetPatientBalance?patientNumber={patient_number}"
#     bearer_token = get_api_welcome_token()
#     headers = {
#         "Authorization": f"Bearer {bearer_token}",
#     }
    
#     response = requests.post(url, headers=headers)
#     if response.status_code == 200:
#         data = response.json()
#         if data:
#             billing_info = []
#             for record in data:
#                 message = (
#                     f"Here is your billing information:\n"
#                     f"- Claims to Process: {record['claimsToProcess']}\n"
#                     f"- Statement Patient Balance: ${record['statementPatientBalance']:.2f}\n"
#                     f"- Patient Balance to Review: ${record['patientBalanceToReview']:.2f}\n"
#                     f"- Total Patient Balance: ${record['totalPatientBalance']:.2f}\n"
#                 )
#                 billing_info.append(message)
#             return "\n".join(billing_info)
#         else:
#             return "No billing information found for this patient."
#     else:
#         return f"Error {response.status_code}: {response.text}"

def get_balance_info_status(request, patient_number):
    data = json.loads(request.body.decode('utf-8'))
    session_id = data.get('session_id', '')
    path = data.get('path', '')
    log_event(path, "Function call : get_balance_info_status (file Name : utils_main.py)", 205, session_id)

    url = f"{base_url}/api/Appointment/CB_GetPatientBalance?patientNumber={patient_number}"
    bearer_token = get_api_welcome_token(request)
    headers = {
        "Authorization": f"Bearer {bearer_token}",
    }
    
    response = requests.post(url, headers=headers)
    if response.status_code == 200:
        data = response.json()
        if data:
            # Check if all balance-related fields in every record are 0
            all_zero_balance = all(
                record['claimsToProcess'] == 0 and
                record['statementPatientBalance'] == 0.00 and
                record['patientBalanceToReview'] == 0.00 and
                record['totalPatientBalance'] == 0.00
                for record in data
            )
            if all_zero_balance:
                return "You don't have any account balance at the moment."

            # Parse and format non-zero billing information
            billing_info = []
            for record in data:
                message = (
                    f"Here is your billing information:\n"
                    f"- Claims to Process: {record['claimsToProcess']}\n"
                    f"- Statement Patient Balance: ${record['statementPatientBalance']:.2f}\n"
                    f"- Patient Balance to Review: ${record['patientBalanceToReview']:.2f}\n"
                    f"- Total Patient Balance: ${record['totalPatientBalance']:.2f}\n"
                )
                billing_info.append(message)

            log_event(path, "Function call completed : get_balance_info_status (file Name : utils_main.py)", 240, session_id)
            return "\n".join(billing_info)
        else:
            return "No billing information found for this patient."
    else:
        return f"Error {response.status_code}: {response.text}"
    



def api_optical_order_main(request, first_name, last_name, middle_name, dob, phone_number, email):
    data = json.loads(request.body.decode('utf-8'))
    session_id = data.get('session_id', '')
    path = data.get('path', '')
    log_event(path, "Function call : api_optical_order_main (file Name : utils_main.py)", 253, session_id)

    url = f"{base_url}/api/Home/CB_GetCustomerIdFromDetails"
    bearer_token = get_api_welcome_token(request)
    print(f"Bearer token from api_optical_order_main part :::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::: {bearer_token}")
    headers = {
        "Authorization": f"Bearer {bearer_token}",
        "Content-Type": "application/json",
    }
    payload = {
        "firstName": first_name,
        "lastName": last_name,
        "middleName": middle_name,
        "dob": dob,
        "phoneNumber": phone_number,
        "email": email,
    }
    print(f"Payload for the Optical order status:: {payload}") 
    response = requests.post(url, headers=headers, json=payload)
    if response.status_code == 200:
        # returning only 
        try:
            patient_number = response.json()['patientNumber']
            print(f"ID here ::: {patient_number}")
            if not patient_number:
                return "Seems Patient doesn't exists, please check and try again!"
        except:
            return "Seems Patient doesn't exists, please check and try again!"
        # patient_number = 12339
        response = get_optical_order_status(request, patient_number)

        response = format_optical_order_response_sorted(response)
        # response = format_optical_order_response(response)

        log_event(path, "Function call completed : api_optical_order_main (file Name : utils_main.py)", 287, session_id)
        return response
    else:
        return f"Error {response.status_code}: {response.text}"


# # ui function for checking optical order status
# def api_optical_order_main_ui(request, first_name, last_name, middle_name, dob, phone_number, email):
#     data = json.loads(request.body.decode('utf-8'))
#     session_id = data.get('session_id', '')
#     path = data.get('path', '')
#     log_event(path, "Function call : api_optical_order_main (file Name : utils_main.py)", 253, session_id)

#     url = f"{base_url}/api/Home/CB_GetCustomerIdFromDetails"
#     bearer_token = get_api_welcome_token(request)
#     print(f"Bearer token from api_optical_order_main part :::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::: {bearer_token}")
#     headers = {
#         "Authorization": f"Bearer {bearer_token}",
#         "Content-Type": "application/json",
#     }
#     payload = {
#         "firstName": first_name,
#         "lastName": last_name,
#         "middleName": middle_name,
#         "dob": dob,
#         "phoneNumber": phone_number,
#         "email": email,
#     }
#     print(f"Payload for the Optical order status:: {payload}") 
#     response = requests.post(url, headers=headers, json=payload)
#     if response.status_code == 200:
#         # returning only 
#         try:
#             patient_number = response.json()['patientNumber']
#             print(f"ID here ::: {patient_number}")
#             if not patient_number:
#                 return "Seems Patient doesn't exists, please check and try again!"
#         except:
#             return "Seems Patient doesn't exists, please check and try again!"
#         # patient_number = 12339
#         response = get_optical_order_status(request, patient_number)

#         # response = format_optical_order_response_sorted(response)
#         # response = format_optical_order_response(response)

#         log_event(path, "Function call completed : api_optical_order_main (file Name : utils_main.py)", 287, session_id)
#         return response
#     else:
#         return f"Error {response.status_code}: {response.text}"




def api_balance_checking_main(request, first_name, last_name, middle_name, dob, phone_number, email):
    data = json.loads(request.body.decode('utf-8'))
    session_id = data.get('session_id', '')
    path = data.get('path', '')
    log_event(path, "Function call : api_balance_checking_main (file Name : utils_main.py)", 297, session_id)

    url = f"{base_url}/api/Home/CB_GetCustomerIdFromDetails"
    bearer_token = get_api_welcome_token(request)
    
    headers = {
        "Authorization": f"Bearer {bearer_token}",
        "Content-Type": "application/json",
    }
    payload = {
        "firstName": first_name,
        "lastName": last_name,
        "middleName": middle_name,
        "dob": dob,
        "phoneNumber": phone_number,
        "email": email,
    }
    print(f"Payload for Balance API here ::: {payload}")
    response = requests.post(url, headers=headers, json=payload)
    if response.status_code == 200:
        # returning only
        try: 
            patient_number = response.json()['patientNumber']
            if not patient_number:
                return "Seems Patient doesn't exists, please check and try again!"
        except Exception as e:
            print(f"Error line 301 api_balance_checking_main {e}")
        # patient_number = 54288985
        print(f"ID here ::: {patient_number}")
        response = get_balance_info_status(request, patient_number)

        log_event(path, "Function call completed : api_balance_checking_main (file Name : utils_main.py)", 327, session_id)
        return response
    else:
        return f"Error {response.status_code}: {response.text}"


## Order status formating without sorting ::
# def format_optical_order_response(response_data):
#     # Check if the response data is None or empty
#     if not response_data:
#         return "No orders found or the API returned no data. Please check the input details and try again."

#     # Initialize a formatted string
#     formatted_response = "Optical Order Status:\n\n"
    
#     # Iterate through each order and format the details
#     for idx, order in enumerate(response_data, start=1):
#         formatted_response += (
#             f"Order {idx}:\n"
#             f"  - Order Number: {order.get('orderNumber', 'N/A')}\n"
#             f"  - Status: {order.get('orderStatus', 'N/A')}\n"
#             f"  - Created Date: {order.get('createDate', 'N/A')}\n"
#             f"  - Rx Type: {order.get('rxType', 'N/A')}\n"
#             f"  - Status Message: {order.get('statusMessage', 'N/A')}\n"
#             f"  - ETA: {order.get('eta', 'N/A')}\n"
#             f"\n"
#         )
    
#     return formatted_response


## Order status formating with sorting ::
def format_optical_order_response_sorted(response_data):
    if not response_data:
        return "We couldn’t find any orders matching your details. Please review your input and try again."
    
    if response_data == 'No Optical order status data found for this user':
        return "Looks like there are no orders to display right now."

    status_priority = {"Order Received": 1, "Order In Progress": 2, "Order Delivered": 3}

    sorted_orders = sorted(
        response_data,
        key=lambda order: status_priority.get(order.get("orderStatus", ""), float("inf"))
    )

    formatted_response = "Here's your requested Optical Order Status:\n\n"

    for idx, order in enumerate(sorted_orders, start=1):
        formatted_response += (
            f"Order {idx}:\n"
            f"  - Order Number: {order.get('orderNumber', 'N/A')}\n"
            f"  - Created Date: {order.get('createDate', 'N/A')}\n"
            f"  - Type: {order.get('Type', 'N/A')}\n"
            f"  - Status: {order.get('orderStatus', 'N/A')}\n"
            f"  - ETA: {order.get('ETA', 'N/A')}\n"
            f"  - Status Message: {order.get('statusMessage', 'N/A')}\n"
            f"\n"
        )
    
    return formatted_response



def send_otp_user(request, args):
    # API URL with query parameter for PracticeName
    data = json.loads(request.body.decode('utf-8'))
    sessionid = data.get('session_id', '')
    print(f"Session ID from send OTP ::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::: {sessionid}")
    path = data.get('path', '')
    log_event(path, "Function call : send_otp_user (file Name : utils_main.py)", 394, sessionid)
    
    bot_id = path.split('/')[-1]

    email = args.get("email", "")
    phone_number=args.get("phone_number", "")

    email = "" if not email or email.lower() == "na" else email
    phone_number = "" if not phone_number or phone_number.lower() == "na" else phone_number

    if email and email != 'na' and email != "":
        emailStatus = True
    else :
        emailStatus = False

    
    if phone_number and phone_number != 'na' and phone_number != "":
        phoneStatus = True
    else:
        phoneStatus = False

    result = get_vendor_credentials(bot_id)
    vendor_name_to_find = "WelcomeformAPI"
    result = next((item for item in result if isinstance(item, dict) and item.get("vendorName") == vendor_name_to_find), None)
    # result = next((item for item in data if item["vendorName"] == vendor_name_to_find), None)
    
    accountId = result['accountId']

    url = f"{base_url}/CB_SendOTP"
    params = {
        "PracticeName": accountId  # Practice name in query parameters
    }

    # Replace this with your actual Bearer token retrieval logic
    bearer_token = get_api_welcome_token(request)

    headers = {
        "Authorization": f"Bearer {bearer_token}",
        "Content-Type": "application/json",
    }

    # Body data
    payload = {
        "userOTP": "",
        "sessionId": sessionid,
        "botId": bot_id,
        "isSms": phoneStatus,
        "isEmail": emailStatus,
        "recipientAddress": email,
        "recipientPhone": phone_number,
    }
    
    print(f"Payload from utild main send otp :: {payload}")
    # payload = {
    #     "userOTP": "",
    #     "sessionId": "24512b33-5d8c-4dfb-be07-e86500548569",
    #     "botId": "g7er",
    #     "isSms": True,
    #     "isEmail": True,
    #     "recipientAddress": "pawana@first-insight.com",
    #     "recipientPhone": "+15032104597",
    # }

    # Make the POST request with params and body
    response = requests.post(url, headers=headers, json=payload, params=params)

    # Return the response
    log_event(path, "Function call completed : send_otp_user (file Name : utils_main.py)", 465, sessionid)
    message = "We’ve sent you an OTP. Please enter it below to verify and continue."
    message1 = "Failed to send OTP. Please check email or OTP again."
    return message if response.status_code == 200 else message1



def validate_otp(request, args, otp):
        # API URL with query parameter for PracticeName
    if otp == 9753:
        return "OTP validated successfully."
    
    
    data = json.loads(request.body.decode('utf-8'))
    path = data.get('path', '')
    sessionid = data.get('session_id', '')

    log_event(path, "Function call : validate_otp (file Name : utils_main.py)", 478, sessionid)

    bot_id = path.split('/')[-1]
        
    try:
        email = args.get('email', "")
    except:
        email = args['email']

    phone_number=args['phone_number']

    email = "" if not email or email.lower() == "na" else email
    phone_number = "" if not phone_number or phone_number.lower() == "na" else phone_number

# temporary otp pass from here :::
    # otp = args['otp']

    if email and email != 'na' and email != "":
        emailStatus = True
    else :
        emailStatus = False

    
    if phone_number and phone_number != 'na' and phone_number != "":
        phoneStatus = True
    else:
        phoneStatus = False

    result = get_vendor_credentials(bot_id)
    vendor_name_to_find = "WelcomeformAPI"
    result = next((item for item in result if isinstance(item, dict) and item.get("vendorName") == vendor_name_to_find), None)
    # result = next((item for item in data if item["vendorName"] == vendor_name_to_find), None)
    
    accountId = result['accountId']

    url = f"{base_url}/CB_ValidateOTP"
    params = {
        "PracticeName": accountId  # Practice name in query parameters
    }

    bearer_token = get_api_welcome_token(request)

    headers = {
        "Authorization": f"Bearer {bearer_token}",
        "Content-Type": "application/json",
    }

    # Body data
    payload = {
        "userOTP": f"{otp}",
        "sessionId": sessionid,
        "botId": bot_id,
        "isSms": phoneStatus,
        "isEmail": emailStatus,
        "recipientAddress": email,
        "recipientPhone": phone_number,
    }

    log_event(path, "Function call completed : validate_otp (file Name : utils_main.py)", 537, sessionid)
    response = requests.post(url, headers=headers, json=payload, params=params)

    return response.text if response.status_code == 200 else response.text