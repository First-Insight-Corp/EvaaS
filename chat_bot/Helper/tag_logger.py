import logging
from logging.handlers import RotatingFileHandler
import os
from datetime import datetime

# Ensure the 'C:\logs' directory exists
log_directory = r'C:\\logs\\tagLogs'
os.makedirs(log_directory, exist_ok=True)

# Get the current date in YYYY-MM-DD format for the log file name
current_date = datetime.now().strftime('%Y-%m-%d')
tag_log_file = os.path.join(log_directory, f'EVA_tagLog_{current_date}.txt')  # File path in C:\logs

# Setup tag-specific logging
tag_log_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s\n')  # Line separator added
tag_log_handler = RotatingFileHandler(tag_log_file, maxBytes=1024 * 1024 * 10, backupCount=10)
tag_log_handler.setFormatter(tag_log_formatter)
tag_log_handler.setLevel(logging.INFO)  # Adjust level as needed

# Create and configure the tag logger
tag_logger = logging.getLogger('tag_logger')
tag_logger.setLevel(logging.INFO)  # Adjust level as needed
tag_logger.addHandler(tag_log_handler)

# Example usage
def log_to_tag_logger(message: str):
    tag_logger.info(message)