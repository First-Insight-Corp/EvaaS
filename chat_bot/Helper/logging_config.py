# # logging_config.py

# import logging
# from logging.handlers import RotatingFileHandler

# # Setup error-specific logging
# error_log_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
# error_log_file = 'error_log.txt'
# error_log_handler = RotatingFileHandler(error_log_file, maxBytes=1024 * 1024 * 10, backupCount=10)
# error_log_handler.setFormatter(error_log_formatter)
# error_log_handler.setLevel(logging.ERROR)

# # Create and configure the error logger
# error_logger = logging.getLogger('error_logger')
# error_logger.setLevel(logging.ERROR)
# error_logger.addHandler(error_log_handler)

import logging
from logging.handlers import RotatingFileHandler
import os
from datetime import datetime

# Ensure the 'C:\logs' directory exists
log_directory = r'C:\\logs'
os.makedirs(log_directory, exist_ok=True)

# Get the current date in YYYY-MM-DD format for the log file name
current_date = datetime.now().strftime('%Y-%m-%d')
error_log_file = os.path.join(log_directory, f'EVA_errorLog_{current_date}.txt')  # File path in C:\logs

# Setup error-specific logging
error_log_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
error_log_handler = RotatingFileHandler(error_log_file, maxBytes=1024 * 1024 * 10, backupCount=10)
error_log_handler.setFormatter(error_log_formatter)
error_log_handler.setLevel(logging.ERROR)

# Create and configure the error logger
error_logger = logging.getLogger('error_logger')
error_logger.setLevel(logging.ERROR)
error_logger.addHandler(error_log_handler)