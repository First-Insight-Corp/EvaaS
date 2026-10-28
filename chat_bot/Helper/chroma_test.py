# from chat_bot.config import CHROMA_DB_HOST, CHROMA_DB_PORT
# from .logging_config import error_logger
# error_logger.error(f"Inside chroma test", exc_info=True)

# # CHROMA_DB_HOST= "40.77.63.225"
# # CHROMA_DB_PORT= 8090

# from functools import lru_cache
# import chromadb
# from chromadb.config import DEFAULT_TENANT, DEFAULT_DATABASE, Settings

# def get_chroma_client():
#     try:
#         client = chromadb.HttpClient(
#             host=CHROMA_DB_HOST,
#             port=CHROMA_DB_PORT,
#             ssl=False,
#             headers=None,
#             settings=Settings(),
#             tenant=DEFAULT_TENANT,
#             database=DEFAULT_DATABASE,)
#         error_logger.error(f"Get chroma client successfull", exc_info=True)
#         return client
#     except Exception as e:
#         print(e)
#         error_logger.error(f"get chroma client error: {e}", exc_info=True)

# @lru_cache(maxsize=1)
# def load_from_local_cached():
#     return get_chroma_client()


# def load_from_local():
#     """Load the Chroma database from local storage."""
#     try:
#         # Clear the cache and get a fresh instance
#         load_from_local_cached.cache_clear()
#         db = load_from_local_cached()
#         return db
#     except Exception as e:
#         error_logger.error(f"Load from local error: {e}", exc_info=True)
#         return None


# def clear_context(text: str):
#     text = text.replace("{", " ")
#     text = text.replace("}", " ")
#     text = text.replace("  ", " ")
    
#     return text

# def retriever(query: str, product_name: str, k: int = 5):
#     """Retrieve relevant documents based on the query and product name."""
#     try:
#         db = load_from_local()
#         if db is None:
#             raise Exception("Failed to load database")
#         collection = db.get_collection(product_name)
#     except Exception as e:
#         return []
    
#     results = collection.query(query_texts=[query], n_results=k)
    
#     processed_results = []
    
#     for i in range(min(k, len(results['ids'][0]))):
#         if results['distances'][0][i] < 1.5:
#             try:
#                 # clear_context(results["documents"][0][i])
#                 data = Document(page_content=clear_context(results["documents"][0][i]), metadata=results["metadatas"][0][i])
#                 data.metadata['score'] = results["distances"][0][i]
#                 processed_results.append(data)
#                 # print(processed_results)
#             except Exception as e:
#                 pass
#     return processed_results


# from chat_bot.config import CHROMA_DB_HOST, CHROMA_DB_PORT
# from .logging_config import error_logger
# error_logger.error(f"Inside chroma test", exc_info=True)

# # CHROMA_DB_HOST= "40.77.63.225"
# # CHROMA_DB_PORT= 8090

# from functools import lru_cache
# import chromadb
# from chromadb.config import DEFAULT_TENANT, DEFAULT_DATABASE, Settings

# def get_chroma_client():
#     try:
#         client = chromadb.HttpClient(
#             host=CHROMA_DB_HOST,
#             port=CHROMA_DB_PORT,
#             ssl=False,
#             headers=None,
#             settings=Settings(),
#             tenant=DEFAULT_TENANT,
#             database=DEFAULT_DATABASE,)
#         error_logger.error(f"Get chroma client successfull", exc_info=True)
#         return client
#     except Exception as e:
#         print(e)
#         error_logger.error(f"get chroma client error: {e}", exc_info=True)

# @lru_cache(maxsize=1)
# def load_from_local_cached():
#     return get_chroma_client()


# def load_from_local():
#     """Load the Chroma database from local storage."""
#     try:
#         # Clear the cache and get a fresh instance
#         load_from_local_cached.cache_clear()
#         db = load_from_local_cached()
#         return db
#     except Exception as e:
#         error_logger.error(f"Load from local error: {e}", exc_info=True)
#         return None


# from chat_bot.config import CHROMA_DB_HOST, CHROMA_DB_PORT
from .logging_config import error_logger
error_logger.error(f"Inside chroma test", exc_info=True)

CHROMA_DB_HOST= "40.77.63.225"
CHROMA_DB_PORT= 8091

from functools import lru_cache
import chromadb
from chromadb.config import DEFAULT_TENANT, DEFAULT_DATABASE, Settings

def get_chroma_client():
    try:
        client = chromadb.HttpClient(
            host=CHROMA_DB_HOST,
            port=CHROMA_DB_PORT,
            ssl=False,
            headers=None,
            settings=Settings(),
            tenant=DEFAULT_TENANT,
            database=DEFAULT_DATABASE,)
        # error_logger.error(f"Get chroma client successfull", exc_info=True)
        return client
    except Exception as e:
        print(e)
        error_logger.error(f"get chroma client error: {e}", exc_info=True)

@lru_cache(maxsize=1)
def load_from_local_cached():
    return get_chroma_client()


def load_from_local():
    """Load the Chroma database from local storage."""
    try:
        # Clear the cache and get a fresh instance
        load_from_local_cached.cache_clear()
        db = load_from_local_cached()
        return db
    except Exception as e:
        error_logger.error(f"Load from local error: {e}", exc_info=True)
        return None