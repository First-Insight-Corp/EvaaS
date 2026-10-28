import logging
from logging.handlers import RotatingFileHandler
import os
from datetime import datetime

# Define the log directory: C:\logs\rag_data_logs
BASE_LOG_DIR = r'C:\\logs'
LOG_DIR = os.path.join(BASE_LOG_DIR, 'rag_data_logs')
os.makedirs(LOG_DIR, exist_ok=True)  # Ensure the directory exists

# Create a function to generate a log file name with the current date
def get_log_file_name():
    current_date = datetime.now().strftime("%Y-%m-%d")  # Format: YYYY-MM-DD
    return os.path.join(LOG_DIR, f"rag_data_log_{current_date}.txt")

# Custom handler to dynamically name files based on the current date
class DateNamedRotatingFileHandler(RotatingFileHandler):
    def __init__(self, *args, maxBytes=20 * 1024 * 1024, **kwargs):
        super().__init__(*args, maxBytes=maxBytes, **kwargs)
        self.baseFilename = get_log_file_name()  # Set initial file name
    
    def shouldRollover(self, record):
        """
        Check if rollover should occur based on file size or if the date changes.
        """
        if self.stream is None:  # Stream is not open yet
            self.stream = self._open()
        
        # Check if the file exceeds the maximum size
        if os.path.getsize(self.baseFilename) >= self.maxBytes:
            return 1

        # Check if the date has changed (new day, new file)
        current_file_name = get_log_file_name()
        if self.baseFilename != current_file_name:
            self.baseFilename = current_file_name  # Update to the new file name
            return 1
        
        return 0

# Setup rag data-specific logging
rag_log_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
rag_log_handler = DateNamedRotatingFileHandler(get_log_file_name(), maxBytes=20 * 1024 * 1024, backupCount=0)
rag_log_handler.setFormatter(rag_log_formatter)
rag_log_handler.setLevel(logging.INFO)

# Create and configure the rag data logger
rag_logger = logging.getLogger('rag_logger')
rag_logger.setLevel(logging.INFO)
rag_logger.addHandler(rag_log_handler)