# import logging
# from logging.handlers import RotatingFileHandler
# from datetime import datetime
# import os
# import inspect

# # Function to get the log file name based on the current date
# def get_log_file_name():
#     current_date = datetime.now().strftime('%m%d%Y')  # Format: MMDDYYYY
#     log_directory = r'C:\\logs'  # Specify the directory for logs
#     # log_directory = r'logs' 
#     os.makedirs(log_directory, exist_ok=True)  # Ensure the directory exists
#     return os.path.join(log_directory, f'EVAA_TimeLog_{current_date}.txt')

# # Setup custom formatter for logging
# log_formatter = logging.Formatter('%(asctime)s.%(msecs)03d - path: %(path)s - %(message)s', datefmt='%Y-%m-%d %H:%M:%S')

# # Initialize log file name
# delay_log_file = get_log_file_name()

# # Setup rotating file handler
# log_handler = RotatingFileHandler(delay_log_file, maxBytes=1024 * 1024 * 10, backupCount=10)
# log_handler.setFormatter(log_formatter)

# # Create and configure the logger
# app_logger = logging.getLogger('app_logger')
# app_logger.setLevel(logging.INFO)
# app_logger.addHandler(log_handler)

# # Custom logging function
# def log_event(path, description, line_number):
#     """
#     Logs an event with path and description, automatically capturing the line number.
#     """
#     caller_frame = inspect.currentframe().f_back
#     line_number = caller_frame.f_lineno
#     log_message = f"{description} (line {line_number})"
#     app_logger.info(log_message, extra={'path': path})



import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime
import os
import inspect

# Function to get the log file name based on the current date
def get_log_file_name():
    current_date = datetime.now().strftime('%m%d%Y')  # Format: MMDDYYYY
    log_directory = r'C:\\logs'  # Specify the directory for logs
    # log_directory = r'logs' 
    os.makedirs(log_directory, exist_ok=True)  # Ensure the directory exists
    return os.path.join(log_directory, f'EVAA_TimeLog_{current_date}.txt')

# Setup custom formatter for logging
log_formatter = logging.Formatter('%(asctime)s.%(msecs)03d - path: %(path)s - session_id: %(session_id)s - %(message)s', datefmt='%Y-%m-%d %H:%M:%S')

# Initialize log file name
delay_log_file = get_log_file_name()

# Setup rotating file handler
log_handler = RotatingFileHandler(delay_log_file, maxBytes=1024 * 1024 * 10, backupCount=10)
log_handler.setFormatter(log_formatter)

# Create and configure the logger
app_logger = logging.getLogger('app_logger')
app_logger.setLevel(logging.INFO)
app_logger.addHandler(log_handler)

# Custom logging function
def log_event(path, description, line_number, session_id):
    """
    Logs an event with path, description, line number, and session ID.
    """
    caller_frame = inspect.currentframe().f_back
    line_number = caller_frame.f_lineno
    log_message = f"{description} (line {line_number})"
    
    # Pass the session_id as part of the extra context
    app_logger.info(log_message, extra={'path': path, 'session_id': session_id})
