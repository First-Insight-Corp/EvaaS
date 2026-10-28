# def get_appointment_details():
#     return {
#         "name": "book_appointment",
#         "description": "Book an appointment for a patient",
#         "parameters": {
#             "type": "object",
#             "properties": {
                
#             },
#             # "required": [
#             #     "first_name", "last_name", "email", "phone_number",
#             #     "date_of_birth", "appointment_date", "appointment_time", "purpose","location","provider"
#             # ]
#             "required":[]
#         }
#     }

# def verify_otp():
#     return {
#         "name": "verify_otp",
#         "description": "Verify OTP for appointment confirmation",
#         "parameters": {
#             "type": "object",
#             "properties": {
#                 "otp": {
#                     "type": "string",
#                     "description": "OTP entered by the user"
#                 }
#             },
#             "required": ["otp"]
#         }
#     }

# def get_optical_status():
#     return {
#         "name": "check_optical_status",
#         "description": "Check the optical order status",
#         # "description": "Check the status of an optical order with all require user information",
#         "parameters": {
#             "type": "object",
#             "properties": {
#                 "first_name":{
#                     "type":"string",
#                     "description":"First name of patient"
#                 },
#                 "last_name": {
#                     "type": "string",
#                     "description": "Last name of the patient"
#                 },
#                 "middle_name": {
#                     "type": "string",
#                     "description": "Middle name of the patient"
#                 },
#                 "email": {
#                     "type": "string",
#                     "description": "Email address associated with the order"
#                 },
#                 "date_of_birth": {
#                     "type": "string",
#                     "description": "Date of birth of the patient (YYYY-MM-DD)"
#                 },
#                 "phone_number": {
#                     "type": "string",
#                     "description": "Phone number of the patient"
#                 },
#             },
#             "required": ["first_name","last_name","date_of_birth","phone_number"]
#         }
#     }


def get_billing_info():
    return {
        "name": "balance_details",
        # "description": "Check the optical order status",
        "description": "Check the account dues or balance",
        "parameters": {
            "type": "object",
            "properties": {
                "first_name":{
                    "type":"string",
                    "description":"First name of patient"
                },
                "last_name": {
                    "type": "string",
                    "description": "Last name of the patient"
                },
                "middle_name": {
                    "type": "string",
                    "description": "Middle name of the patient"
                },
                "email": {
                    "type": "string",
                    "description": "Email address associated with the account"
                },
                "date_of_birth": {
                    "type": "string",
                    "description": "Date of birth of the patient (YYYY-MM-DD)"
                },
                "phone_number": {
                    "type": "string",
                    "description": "Phone number of the patient"
                },
            },
            "required": ["first_name","last_name","date_of_birth","phone_number"]
        }
    }




# functions = [get_optical_status(), get_billing_info()]
functions = [get_billing_info()]