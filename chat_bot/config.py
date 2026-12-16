import os
from dotenv import load_dotenv

load_dotenv()

### Master db path for chat
# CHROMA_DB_PATH = r"C:\inetpub\wwwroot\Gb-Chatbot-main\SAM27Sept\Gb-Chatbot\Data processing pipeline\Master_Database"
CHROMA_DB_PATH = "C:\\inetpub\\wwwroot\\Gb-Chatbot-main\\SAM27Sept\\Gb-Chatbot\\Data processing pipeline\\Master_Database"
# CHROMA_DB_PATH = r"C:\Users\Sohail_C\Desktop\First-insight\Anshu pandeys code\Anshu 13 sep\Gb-Chatbot\Data processing pipeline\Master_Database"
# CHROMA_DB_PATH ="C:\\inetpub\\wwwroot\\Gb-Chatbot-main\\SAM27Sept\\Gb-Chatbot\\Data processing pipeline\\Backup_Master_Database\\8_jan_25\\Master_Database"
### model name for groq
MODEL_NAME = "llama3-8b-8192"

### groq API key
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")

### list of products
# PRODUCTS = ["maximeye", "recipes"]
PRODUCTS = ["maximeye", "Recipes", "Practice1","Practice2"]

### embedding model
EMBEDDING = "all-MiniLM-L6-v2" 



### MYSQL database connection details
DB_HOST= "localhost"
DB_USER= "root"
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_NAME= "master_db"


AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT", "")
AZURE_OPENAI_API_KEY = os.getenv("AZURE_OPENAI_API_KEY", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
HELICONE_API_KEY = os.getenv("HELICONE_API_KEY", "")

# Provider keys must come from env only — never leave key literals in comments.

#base_url = 'https://welcomeformchatbotapi.maximeyes.com/'
base_url = 'https://qawelcomeformaskevaa.maximeyes.com/'
# base_url = 'https://evaa-demo-welcomeform.maximeyes.com/'


pinecone_api_key = os.getenv("PINECONE_API_KEY_ALT", "")


# flags for selecting the RAG source :

# config.py
# RAG_SOURCE = "chroma"  # Can be "chroma" or "pinecone"
RAG_SOURCE = "pinecone"

PINECONE_API_KEY = os.getenv("PINECONE_API_KEY", "")
PINECONE_INDEX_NAME = "REMOVED_WELCOMEFORM_SECRET"

# Welcomeform auth for RAG helpers (never hardcode in source)
WELCOMEFORM_BOT_ID = os.getenv("WELCOMEFORM_BOT_ID", "")
WELCOMEFORM_VENDOR_ID = os.getenv("WELCOMEFORM_VENDOR_ID", "")
WELCOMEFORM_VENDOR_PASSWORD = os.getenv("WELCOMEFORM_VENDOR_PASSWORD", "")
WELCOMEFORM_ACCOUNT_ID = os.getenv("WELCOMEFORM_ACCOUNT_ID", "")

# PINECONE_BOT = "burneteyecarepinecone"
PINECONE_BOT = ["maximeye","burneteyecarepinecone"]


# select prefered LLM :
# -->> from OPENAI :
# LLM_PREFERENCE = "AZURE-OPENAI"

# -->> FROM AZURE OPENAI :
LLM_PREFERENCE = "OPENAI"


CHROMA_DB_HOST= "40.77.63.225"
CHROMA_DB_PORT= 8091
# BM25_VALUES_JSON = "D:\\1 - First Insight\EVA\\eyecared\\chat_bot\\bm25_values.json"

