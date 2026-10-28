# chatBot/utils/session_logger.py

import logging
import os

# Windows-friendly path
LOG_DIR = r"C:\logs\session Id Logger"
os.makedirs(LOG_DIR, exist_ok=True)  # Create the directory if it doesn't exist

LOG_FILE = os.path.join(LOG_DIR, 'session.log')

# Configure logger
logger = logging.getLogger('SimpleSessionLogger')
logger.setLevel(logging.INFO)

# Prevent duplicate handlers if this file is imported multiple times
if not logger.handlers:
    file_handler = logging.FileHandler(LOG_FILE, encoding='utf-8')
    formatter = logging.Formatter('[%(asctime)s] %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

def log_session(message: str):
    logger.info(message)
