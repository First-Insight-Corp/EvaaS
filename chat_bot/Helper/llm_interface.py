from langtrace_python_sdk import langtrace
from langtrace_python_sdk.utils.with_root_span import with_langtrace_root_span
from langchain_core.documents import Document
from django.views.decorators.cache import never_cache
from chat_bot.agent.rag_agent import agent_executor
from chat_bot.tools import rag_tool as rag_tool_module
from chat_bot.redis_session import redis_get, redis_set

import re
import json
from chromadb import PersistentClient
# from chromadb.utils import Document

import os as _os

_langtrace_api_key = _os.environ.get("LANGTRACE_API_KEY", "")
try:
    langtrace.init(api_key=_langtrace_api_key)
except Exception as _langtrace_err:
    import logging as _logging

    _logging.getLogger(__name__).warning("Langtrace init skipped: %s", _langtrace_err)
import torch
import os 
import openai
import chromadb
import json
from sentence_transformers import SentenceTransformer
from langchain_huggingface import HuggingFaceEmbeddings
# from sklearn.metrics.pairwise import cosine_similarity

from pinecone import Pinecone, ServerlessSpec
# from langchain_community.retrievers import PineconeHybridSearchRetriever
# from pinecone_text.sparse import BM25Encoder

import logging
from .functions import functions
from .logging_config import error_logger
from .rag_config import rag_logger
from openai import AzureOpenAI, AsyncAzureOpenAI
from opik.integrations.openai import track_openai

from openai import OpenAI
from .delay_config import log_event
import time
from dotenv import load_dotenv
load_dotenv()
_hf_token = os.getenv("hugging_face_api_token")
if _hf_token and not _hf_token.startswith("hf_expired_") and _hf_token.strip() != "":
    os.environ['HF_TOKEN'] = _hf_token

# from chroma_test import load_from_local
# from .chroma_test import load_from_local

from chat_bot.config import (
    RAG_SOURCE,
    CHROMA_DB_PATH,
    PINECONE_API_KEY,
    PINECONE_INDEX_NAME,
    # BM25_VALUES_JSON,
    AZURE_OPENAI_API_KEY,
    AZURE_OPENAI_ENDPOINT,
    HELICONE_API_KEY,
    PINECONE_BOT,
    OPENAI_API_KEY,
    LLM_PREFERENCE
)

from langchain_core.messages import SystemMessage, HumanMessage, AIMessage


def _chat_history_to_langchain_messages(chat_history):
    """Convert Redis/OpenAI-style history dicts into LangChain message objects."""
    messages = []
    for entry in chat_history or []:
        if not isinstance(entry, dict):
            continue
        role = (entry.get("role") or "user").lower()
        content = entry.get("content", "")
        if isinstance(content, list):
            content = "\n".join(
                part.get("text", str(part)) if isinstance(part, dict) else str(part)
                for part in content
            )
        content = str(content).strip()
        if not content:
            continue
        if role == "assistant":
            messages.append(AIMessage(content=content))
        elif role == "system":
            messages.append(SystemMessage(content=content))
        else:
            messages.append(HumanMessage(content=content))
    return messages


os.environ["OPIK_API_KEY"] = os.getenv("OPIK_API_KEY", "")
os.environ["OPIK_WORKSPACE"] = os.getenv("OPIK_WORKSPACE", "")

chroma_db_path = CHROMA_DB_PATH

class LLMInterface:
    def __init__(self):
        try:
            self.rag_source = RAG_SOURCE
            self.pinecone_bot = PINECONE_BOT
            try:
                self.embeddings = HuggingFaceEmbeddings(model_name="all-MiniLM-L6-v2")
            except Exception as _hf_err:
                if "HF_TOKEN" in os.environ:
                    os.environ.pop("HF_TOKEN", None)
                    try:
                        self.embeddings = HuggingFaceEmbeddings(model_name="all-MiniLM-L6-v2")
                    except Exception:
                        self.embeddings = None
                else:
                    self.embeddings = None
            
            

# need to try this 
            self.response_format_for_evaa = {
                "type": "json_schema",
                "json_schema": {
                    "name": "structured_chatbot_response",
                    "description": "Extract user query response, intent, and user details.",
                    "schema": {
                        "type": "object",
                        "properties": {
                            "answer": {
                                "type": "string",
                                "description": "Detailed answer to the user's query."
                            },
                            "UserIntent": {
                                "oneOf": [
                                    {
                                        "type": "array",
                                        "items": {
                                            "type": "string"
                                        },
                                        "minItems": 1,
                                        "description": "List of user intents if any detected"
                                    },
                                    {
                                        "type": "array",
                                        "items": {
                                            "type": "string"
                                        },
                                        "default": ["none"],
                                        "minItems": 0,
                                        "description": "Default to ['none'] if no intent detected"
                                    }
                                ]
                            },
                            "UserInfo": {
                                "type": "object",
                                "description": "User details extracted from the query as per instructions.",
                                "additionalProperties": True
                            }
                        },
                        "required": ["answer", "intent", "UserInfo"]
                    }
                }
            }

            self.response_format_for_nonevaa = {
                "type": "json_schema",
                "json_schema": {
                    "name": "structured_chatbot_response",
                    "description": "Extract user query response",
                    "schema": {
                        "type": "object",
                        "properties": {
                            "answer": {
                                "type": "string",
                                "description": "Detailed answer to the user's query."
                            },
                        },
                        "required": ["answer"]
                    }
                }
            }


            
            self.flag_for_llm = LLM_PREFERENCE
            
            self.pc = self._initialize_pinecone()
                    
            self.AZURE_OPENAI_ENDPOINT = AZURE_OPENAI_ENDPOINT
            self.AZURE_OPENAI_API_KEY = AZURE_OPENAI_API_KEY
            self.HELICONE_API_KEY = HELICONE_API_KEY

            device = "cuda" if torch.cuda.is_available() else "cpu"
            try:
                self.model = SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2').to(device)
            except Exception as _st_err:
                if "HF_TOKEN" in os.environ:
                    os.environ.pop("HF_TOKEN", None)
                    try:
                        self.model = SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2').to(device)
                    except Exception:
                        self.model = None
                else:
                    self.model = None

         
            self.similarity_threshold = 0.4 
            
            

            from chat_bot.Helper.chat_limits import (
                MAX_EVAA_LLM_MAX_RETRIES,
                MAX_EVAA_LLM_TIMEOUT_SECONDS,
            )

            # Default SDK timeout is 600s with 2 retries — guests can pin workers for minutes.
            self.openaiclient = OpenAI(
            api_key=OPENAI_API_KEY,
            base_url="https://oai.helicone.ai/v1",
            timeout=MAX_EVAA_LLM_TIMEOUT_SECONDS,
            max_retries=MAX_EVAA_LLM_MAX_RETRIES,
            default_headers= {  
                "Helicone-Auth": f"Bearer {HELICONE_API_KEY}",
            }
            )   
            
            
            self.azureclient = AzureOpenAI(
                # azure_endpoint = self.AZURE_OPENAI_ENDPOINT,
                api_key=self.AZURE_OPENAI_API_KEY,
                api_version="2024-12-01-preview",
                # api_version="2024-08-01-preview",
                timeout=MAX_EVAA_LLM_TIMEOUT_SECONDS,
                max_retries=MAX_EVAA_LLM_MAX_RETRIES,

                base_url="https://oai.helicone.ai/openai/deployments/gpt-4o",
                default_headers={
                    # "Helicone-OpenAI-Api-Base": "https://akash-m4s75z2z-eastus.openai.azure.com",
                    "Helicone-OpenAI-Api-Base": "https://akash-m4sc17vt-canadaeast.openai.azure.com/",
                    "Helicone-Auth": f"Bearer {self.HELICONE_API_KEY}",
                    "api-key": f"{self.AZURE_OPENAI_API_KEY}",
                },
                default_query={
                    "api-version": "2024-12-01-preview"
                }
                )

        except Exception as e:
            print(f"LLM Interface error during initialization: {e}")
            error_logger.error(f"An error occurred: {e}", exc_info=True)

    
    def get_contextual_query(self, query , context , request):

        data = json.loads(request.body.decode('utf-8'))
        path = data.get('path', '')
        session_id = data.get('session_id', '')
        product = path.split('/')[-2]
        print(f"Product name in interface here :::::::::::::::::::::::::::::::::: ::::::::: :::: {product}")
        request.session[f'product_{session_id}'] = product
        # system_prompt = """
        #             Given a chat history and the latest user question which might reference context in the chat history,
        #             formulate a standalone question which can be understood without the chat history.
        #             Do NOT answer the question, just reformulate it if needed and otherwise return it as is.
                    
        #             Please follow these steps to process the question:

        #              1. Analyze the chat history and the latest question.
        #              2. Determine if the latest question references or requires context from the chat history.
        #              3. If context is needed, reformulate the question to include the necessary information.
        #              4. If no context is needed, return the original question as is.

        #              Important guidelines:
        #              - Give more weight to recent messages in the chat history when considering context and while formulating the question.
        #              - Only reformulate the question if it's necessary to maintain contextual accuracy.
        #              - The output should be a single, standalone question and nothing else.
                    
        #             """ 

        # system_prompt =f"""
        #             You are an AI assistant tasked with maintaining context in a conversation. Your job is to take the latest user question and, if necessary, reformulate it into a standalone question that incorporates relevant context from the chat history.

        #             First, review the chat history:

        #             <chat_history>
        #             {context}
        #             </chat_history>

        #             Now, consider the latest user question:

        #             <latest_question>
        #             {query}
        #             </latest_question>

        #             Please follow these steps to process the question:

        #             1. Analyze the chat history and the latest question.
        #             2. Determine if the latest question references or requires context from the chat history.
        #             3. If context is needed, reformulate the question to include the necessary information.
        #             4. If no context is needed, return the original question as is.

        #             Important guidelines:
        #             - Give more weight to recent messages in the chat history when considering context.
        #             - Only reformulate the question if it's necessary to maintain contextual accuracy.
        #             - The output should be a single, standalone question and nothing else.

        #             Wrap your thought process in <context_analysis> tags inside your thinking block. Follow these steps:

        #             1. Analyze the chat history:
        #             - Briefly summarize key points from the chat history, focusing on recent messages.
        #             - List out any topics or themes that might be relevant to the latest question.

        #             2. Examine the latest question:
        #             - Write down the question verbatim.
        #             - List out any explicit references to previous context (e.g., pronouns, "as we discussed earlier").
        #             - Identify any potentially ambiguous terms or phrases that might require clarification from the chat history.

        #             3. Determine if reformulation is necessary:
        #             - Explain whether the question needs context from the chat history and why.
        #             - If context is needed, specify which parts of the chat history are relevant.

        #             4. If reformulation is needed:
        #             - Write down the key pieces of context that need to be incorporated.
        #             - Draft a reformulated version of the question that includes this context.

        #             5. If no reformulation is needed:
        #             - Explain why the original question is sufficient on its own.

        #             Then, outside of the thinking block, provide the final reformulated (or original) question in <reformulated_question> tags.

        #             Your final output should consist only of the reformulated question and should not duplicate or rehash any of the work you did in the context analysis.

        #             <reformulated_question>
        #             [Provide the reformulated question or the original question here]
        #             </reformulated_question>
        #             """

#         system_prompt = f"""
#                         You are an assistant that rewrites follow-up questions to be self-contained.
#                         Given a chat history and the latest user question, rewrite the latest question so that it makes sense on its own. Replace any pronouns like "he", "she", "it", or "they" with the correct noun from the history. it might be for any person or anything. your task is to think what user wants to say in place of that pronoun.
#                         Preserve the user's intent. Do not answer the question — just rewrite it.

#                         ### Examples:

#                         Chat History:
#                         User: Who is Elon Musk?
#                         Bot: Elon Musk is a technology entrepreneur and CEO of Tesla.
#                         User: Where does he live?

#                         Rewrite: Where does Elon Musk live?

#                         ---

#                         Chat History:
#                         User: Tell me about Java.
#                         Bot: Java is a high-level programming language used for building cross-platform applications.
#                         User: What is its main use?

#                         Rewrite: What is the main use of Java?

#                         ---

#                         Chat History:
#                         User: Who is Amit?
#                         Bot: Amit is an IT engineer at Google.
#                         User: What’s his age?

#                         Rewrite: What is the age of Amit?

#                         ---

#                         ### Now rewrite the following:

#                         Chat History:{context}
#                         User: {query}

#                         Rewrite:
# """

#         system_prompt =f"""
#                         You are an AI assistant tasked with maintaining context in a conversation. Your job is to take the latest user question and, if necessary, reformulate it into a standalone question that incorporates relevant context from the chat history.

# First, review the chat history:

# <chat_history>
# {context}
# </chat_history>

# Now, consider the latest user question:

# <latest_question>
# {query}
# </latest_question>

# Please follow these steps to process the question:

# 1. Analyze the chat history and the latest question.
# 2. Determine if the latest question references or requires context from the chat history.
# 3. If context is needed, reformulate the question to include the necessary information.
# 4. If no context is needed, return the original question as is.

# Important guidelines:
# - Give more weight to recent messages in the chat history when considering context.
# - Only reformulate the question if it's necessary to maintain contextual accuracy.
# - The output should be a single, standalone question and nothing else.

# Wrap your thought process in <context_analysis> tags inside your thinking block. Follow these steps:

# 1. Analyze the chat history:
#    - Briefly summarize key points from the chat history, focusing on recent messages.
#    - List out any topics or themes that might be relevant to the latest question.

# 2. Examine the latest question:
#    - Write down the question verbatim.
#    - List out any explicit references to previous context (e.g., pronouns, "as we discussed earlier").
#    - Identify any potentially ambiguous terms or phrases that might require clarification from the chat history.

# 3. Determine if reformulation is necessary:
#    - Explain whether the question needs context from the chat history and why.
#    - If context is needed, specify which parts of the chat history are relevant.

# 4. If reformulation is needed:
#    - Write down the key pieces of context that need to be incorporated.
#    - Draft a reformulated version of the question that includes this context.

# 5. If no reformulation is needed:
#    - Explain why the original question is sufficient on its own.

# Then, outside of the thinking block, provide the final reformulated (or original) question in <reformulated_question> tags.

# Your final output should consist only of the reformulated question and should not duplicate or rehash any of the work you did in the context analysis.

# <reformulated_question>
# [Provide the reformulated question or the original question here]
# </reformulated_question>
# """
        
        system_prompt =f"""You are an assistant that selectively rewrites follow-up questions to be self-contained, but only when necessary.

                        # CORE TASK
                        - Given a chat history and the latest user question, determine if the question contains references to previous conversation.
                        - If references exist (pronouns, implied context, etc.), rewrite the question to be self-contained.
                        - If no references exist, return the original question unchanged.

                        # DECISION CRITERIA - WHEN TO REWRITE
                        - Rewrite ONLY when the question contains:
                        * Pronouns (he, she, it, they, their, etc.) referring to entities in previous messages
                        * Implicit references like "the book", "that company", "the issue" when specific items were previously mentioned
                        * Questions that would be unclear without context (e.g., "Why?", "How much?", "When was that?")
                        - Do NOT rewrite:
                        * Brand new questions unrelated to previous conversation
                        * Questions that are already self-contained
                        * Simple follow-ups that don't require context (e.g., "Thanks", "Can you tell me more?")

                        # REWRITING GUIDELINES
                        - Replace pronouns with their specific referents from the history
                        - Add necessary context while keeping the question concise
                        - Preserve the user's original intent and tone
                        - Maintain the question format (don't turn it into a statement)
                        - Never answer the question - only rewrite it

                        # EXAMPLES

                        ## Example 1 - Needs Rewriting
                        Chat History:
                        User: Who is Elon Musk?
                        Bot: Elon Musk is a technology entrepreneur and CEO of Tesla.
                        User: Where does he live?

                        Rewrite: Where does Elon Musk live?

                        ## Example 2 - Needs Rewriting
                        Chat History:
                        User: Tell me about Java.
                        Bot: Java is a high-level programming language used for building cross-platform applications.
                        User: What is its main use?

                        Rewrite: What is the main use of Java?

                        ## Example 3 - NO Rewriting Needed
                        Chat History:
                        User: Who is Elon Musk?
                        Bot: Elon Musk is a technology entrepreneur and CEO of Tesla.
                        User: Tell me about climate change.

                        Rewrite: Tell me about climate change.

                        ## Example 4 - Needs Rewriting
                        Chat History:
                        User: What happened in the 2020 US election?
                        Bot: In the 2020 US election, Joe Biden defeated incumbent president Donald Trump.
                        User: When did he take office?

                        Rewrite: When did Joe Biden take office?

                        ## Example 5 - NO Rewriting Needed
                        Chat History:
                        User: Hi there.
                        Bot: Hello! How can I help you today?
                        User: What's the weather like in Paris?

                        Rewrite: What's the weather like in Paris?

                        # NOW PROCESS THIS QUERY
                        Given the chat history: {context}

                        Latest user question: {query}

                        Determine if the question needs rewriting based on references to the chat history.
                        If it needs rewriting, provide a self-contained version.
                        If it doesn't need rewriting, return the original question unchanged.

                        Rewrite: """
                            

        # messages = [{"role": "system", "content": system_prompt}] + [context]
        messages = [{"role": "system", "content": system_prompt}]

        from chat_bot.Helper.chat_limits import MAX_EVAA_CONTEXTUAL_QUERY_TOKENS

        if self.flag_for_llm == "AZURE-OPENAI":
            print(f"Azure OpenAI at Work !!!!!!!")
            response = self.azureclient.chat.completions.create(
                    # model="gpt-35-turbo",
                    model="gpt-4o",
                    messages=messages,
                    # functions=functions,
                    temperature=0,
                    max_tokens=MAX_EVAA_CONTEXTUAL_QUERY_TOKENS,
                    # function_call="auto",
                    # response_format = response_format,
                    extra_headers={
                        "Helicone-Auth": f"Bearer {self.HELICONE_API_KEY}",
                        "Helicone-Property-Session_id": session_id, # Example 1
                        "Helicone-Property-Practice": product, # Example 2
                        "Helicone-Request-Id": f"prompt_{session_id}_{product}",  # Example 2
                        "Helicone-Prompt-Id": f"prompt_1_{product}",  
                        "Helicone-Session-Id": session_id, # Example 2
                        "Helicone-Session-Name": product, # Example 2
                        "Helicone-User-Id": product, # Example 2
                        "Helicone-Property-Environment": "Evaa-server-1",
                        "Helicone-Property-Feature": "chatbot",
                        # "Helicone-RateLimit-Policy": "1;w=120;u=request;s=Environment",
                        "Helicone-Property-Prompt-Type": "conversation", 
                        "Helicone-Cache-Enabled": "true", # make sure cache is enabled
                        "Cache-Control": "max-age = 2592000", # change cache limit (optional)
                        "Helicone-Cache-Bucket-Max-Size": "1", # configure cache bucket size (optional)
                        "Helicone-Cache-Seed": f"{product}_seed" 
                    }
                )
            
        elif self.flag_for_llm=='OPENAI':
            print(f"OpenAI at Work !!!!!!!")
            response = self.openaiclient.chat.completions.create(
                messages=messages,
                model="gpt-4o",
                # model="gpt-4o-mini",
                temperature=0,
                max_tokens=MAX_EVAA_CONTEXTUAL_QUERY_TOKENS,
                extra_headers={
                            "Helicone-Auth": f"Bearer {self.HELICONE_API_KEY}",
                            "Helicone-Property-Session_id": session_id, # Example 1
                            "Helicone-Property-Practice": product, # Example 2
                            "Helicone-Request-Id": f"prompt_{session_id}_{product}",  # Example 2
                            "Helicone-Prompt-Id": f"prompt_1_{product}",  
                            "Helicone-Session-Id": session_id, # Example 2
                            "Helicone-Session-Name": product, # Example 2
                            "Helicone-User-Id": product, # Example 2
                            "Helicone-Property-Environment": "Evaa-server-1",
                            "Helicone-Property-Feature": "chatbot",
                            # "Helicone-RateLimit-Policy": "1;w=120;u=request;s=Environment",
                            "Helicone-Property-Prompt-Type": "conversation", 
                            "Helicone-Cache-Enabled": "true", # make sure cache is enabled
                            "Cache-Control": "max-age = 2592000", # change cache limit (optional)
                            "Helicone-Cache-Bucket-Max-Size": "1", # configure cache bucket size (optional)
                            "Helicone-Cache-Seed": f"{product}_seed" 
                        }
            )
            
        
        answer = response.choices[0].message.content

        # text = answer

        # match = re.search(r"<reformulated_question>\s*(.*?)\s*</reformulated_question>", text, re.DOTALL)
        # if match:
        #     result = match.group(1)

        # answer = result
        return answer
    
    def _initialize_pinecone(self):
        try:
            pc = Pinecone(api_key=PINECONE_API_KEY)
        except Exception as e:
            print(f"Error initializing Pinecone: {e}")
        return pc

    def clear_context(self, text: str):
        text = text.replace("{", " ")
        text = text.replace("}", " ")
        text = text.replace("  ", " ")
        
        return text


    def format_answer_pinecone_using_llm(self, request, query, answer, metadatas, result ,product = None , vid_src: int = 1, pdf_src: int = 1, web_src: int = 1):
        data = json.loads(request.body.decode('utf-8'))
        path = data.get('path', '')
        session_id = data.get('session_id', '')
        product = path.split('/')[-2]
        video_sources = []
        pdf_sources = []
        web_url_sources = []
        qna_source = None

        try:
            try:
                rag_logger.info(f":::::::::::::: Formatting answer using LLM for pinecone ::::::::::::")
                rag_logger.info(f"Metadata content if content at 402 ::::::::::::::::::: {metadatas}")

                docs_str = "\n\n".join(f"{i+1}. {d.page_content}…" for i, d in enumerate(result))

                decision_prompt = """
                    You are given a question and n candidate document excerpts.  
                    Which excerpt best answers the question? If you think none of the excerpts are relevant, return -1.
                    NOTE:
                    1. Just stick to the question and look for best excerpt with respect to question only . If something is related to question then only go for looking best excerpts otherwise directly return -1 for general questions which are not related to excerpts.
                    2. Return only the 1-based index of the best excerpt.Always return the index value (a singel digit response) and nothing else . Be careful always return the index value of the best excerpt. 

                    Question: {question}

                    Excerpts:
                    {docs}
                    """

                decision_prompt = decision_prompt.format(
                    question=query,
                    docs=docs_str
                )

                messages = [{"role": "system", "content": decision_prompt}]
                from chat_bot.Helper.chat_limits import MAX_EVAA_FORMAT_ANSWER_TOKENS

                if self.flag_for_llm == "AZURE-OPENAI":
                    print(f"Azure OpenAI at Work !!!!!!!")
                    response = self.azureclient.chat.completions.create(
                                    # model="gpt-35-turbo",
                                    model="gpt-4o",
                                    messages=messages,
                                    max_tokens=MAX_EVAA_FORMAT_ANSWER_TOKENS,
                                    # functions=functions,
                                    # temperature=0.5,  
                                    # function_call="auto",
                                    # response_format = response_format,
                                    extra_headers={
                                    "Helicone-Auth": f"Bearer {self.HELICONE_API_KEY}",
                                    "Helicone-Property-Session_id": session_id, # Example 1
                                    "Helicone-Property-Practice": product, # Example 2
                                    "Helicone-Request-Id": f"prompt_{session_id}_{product}",  # Example 2
                                    "Helicone-Prompt-Id": f"prompt_1_{product}",  
                                    "Helicone-Session-Id": session_id, # Example 2
                                    "Helicone-Session-Name": product, # Example 2
                                    "Helicone-User-Id": product, # Example 2
                                    "Helicone-Property-Environment": "Evaa-server-1",
                                    "Helicone-Property-Feature": "chatbot",
                                    # "Helicone-RateLimit-Policy": "1;w=120;u=request;s=Environment",
                                    "Helicone-Property-Prompt-Type": "conversation", 
                                    "Helicone-Cache-Enabled": "true", # make sure cache is enabled
                                    "Cache-Control": "max-age = 2592000", # change cache limit (optional)
                                    "Helicone-Cache-Bucket-Max-Size": "1", # configure cache bucket size (optional)
                                    "Helicone-Cache-Seed": f"{product}_seed" 
                                }
                                )
                    
            
                elif self.flag_for_llm=="OPENAI":
                    print(f"OpenAI at Work !!!!!!!")
                    response = self.openaiclient.chat.completions.create(
                        messages=messages,
                        model="gpt-4o",
                        # model="gpt-4o-mini",
                        temperature=0.8,
                        max_tokens=MAX_EVAA_FORMAT_ANSWER_TOKENS,
                        extra_headers={
                        "Helicone-Auth": f"Bearer {self.HELICONE_API_KEY}",
                        "Helicone-Property-Session_id": session_id, # Example 1
                        "Helicone-Property-Practice": product, # Example 2
                        "Helicone-Request-Id": f"prompt_{session_id}_{product}",  # Example 2
                        "Helicone-Prompt-Id": f"prompt_1_{product}",  
                        "Helicone-Session-Id": session_id, # Example 2
                        "Helicone-Session-Name": product, # Example 2
                        "Helicone-User-Id": product, # Example 2
                        "Helicone-Property-Environment": "Evaa-server-1",
                        "Helicone-Property-Feature": "chatbot",
                        # "Helicone-RateLimit-Policy": "1;w=120;u=request;s=Environment",
                        "Helicone-Property-Prompt-Type": "conversation", 
                        "Helicone-Cache-Enabled": "true", # make sure cache is enabled
                        "Cache-Control": "max-age = 2592000", # change cache limit (optional)
                        "Helicone-Cache-Bucket-Max-Size": "1", # configure cache bucket size (optional)
                        "Helicone-Cache-Seed": f"{product}_seed" 
                    }
                    )
          
          
          
                choice = response.choices[0].message.content
                # print(choice)

                if choice == "-1":
                    print("No relevant document found.")
                    return {
                        "Answer": answer,
                        "Video_Source": None,
                        "PDF_Sources": None,
                        "Web_Sources": None,
                        "QnA_Source": None
                    }
                else:
                    best_idx = int(choice) - 1

                    best_doc = result[best_idx]
                    # print("🔍 Reranked top source:", best_doc.metadata)

                video_sources = []
                pdf_sources = []
                web_url_sources = []
                qna_source = None

                if best_doc.metadata["source_type"] == 'pdf':
                    if product == "maximeye":
                        file_link = best_doc.metadata.get('file_link').replace(
                                "https://prodaichatbotstorage.blob.core.windows.net",
                                "https://training-material2.maximeyes.com"
                            )
                    else:
                        file_link = best_doc.metadata.get('file_link')

                    pdf_source = {
                        "source": best_doc.metadata.get('source'),
                        # "file_link": metadata.get('file_link'),
                        "file_link": file_link,
                        "page": best_doc.metadata.get('page'),
                        "images": []
                    }
                    pdf_sources.append(pdf_source)

                elif best_doc.metadata["source_type"] == 'video':
                    rag_logger.info(f"Metadata content if content is from video ::::::::::::::::::: {best_doc.metadata}")

                    if product == "maximeye":
                        file_link = best_doc.metadata.get('file_link').replace(
                                "https://prodaichatbotstorage.blob.core.windows.net",
                                "https://training-material2.maximeyes.com"
                            )
                    else:
                        file_link = best_doc.metadata.get('file_link')

                    video_sources.append({
                        # "file_link": metadata.get('file_link'),
                        "file_link": file_link,
                        "file_name": best_doc.metadata.get('file_name'),
                        "source": best_doc.metadata.get('source'),
                        "start_time": best_doc.metadata.get('start_time'),
                        "stop_time": best_doc.metadata.get('stop_time'),
                        "score": best_doc.metadata.get('score'),
                    })
                
                elif best_doc.metadata["source_type"] in ('scraping', 'html', 'web'):
                    web_source = {
                        "file_link": best_doc.metadata.get('file_link') or best_doc.metadata.get('url'),
                    }
                    web_url_sources.append(web_source)

            except Exception as e:
                error_logger.error(f"An error occurred at 468: {e}", exc_info=True)
                        
                    
            if qna_source:
                return {
                    "Answer": answer,
                    "Video_Source": None,
                    "PDF_Sources": None,
                    "Web_Sources": None,
                    "QnA_Source": qna_source
                }
            else:
                if pdf_sources:
                    if pdf_sources[0]["source"] in ["Billing-Benefits-Calculator-VSP.pdf"]:
                        val = None
                    else:
                        val = pdf_sources
                else:
                    val = None
                return {
                    "Answer": answer,
                    "Video_Source": video_sources if video_sources else None,
                    # "PDF_Sources": pdf_sources if pdf_sources else None,
                    "PDF_Sources": val,
                    "Web_Sources": web_url_sources if web_url_sources else None,
                    "QnA_Source": qna_source
                    }
            
        except Exception as e:
            error_logger.error(f"An error occurred in format_answer: {e}", exc_info=True)
            return {
                "Answer": answer,
                "Video_Source": None,
                "PDF_Sources": None,
                "Web_Sources": None,
                "QnA_Source": None
            }

# working 1 part :::
    @with_langtrace_root_span()
    def get_response(self, messages, request , chat_history, session_id):
        data = json.loads(request.body.decode('utf-8'))
        path = data.get('path', '')
        # session_id = data.get('session_id', '')
        product = path.split('/')[-2]
        print(f"Product name in interface here :::::::::::::::::::::::::::::::::: ::::::::: :::: {product} and sesion : {session_id}")
        
        
        # request.session[f'product_{session_id}'] = product
        redis_set(session_id, f'product_{session_id}', product)


        log_event(path, "Function call : get_response (file Name : llm_interface.py)", 108, session_id)

        # Get relevant context based on similarity search
        # context, metadata = self._get_relevant_context(messages[-1]["content"], request)
        # print(f"Messages from LLM interface here :::::::::::::::::::::::::::::::::: ::::::::: :::: {messages}")
        # m = messages[-1]["content"]
        
        # user_message = request.session[f'user_message_{session_id}']
        user_message = redis_get(session_id, f'user_message_{session_id}')

        
        # Do not print/log user_message — may contain patient name/DOB/phone/email.
        # content = self._get_relevant_context(messages[-1]["content"], request)

        # Generating contextual query using llm
        # user_message = self.get_contextual_query(user_message , messages[-1] , request)
        user_message = self.get_contextual_query(user_message ,chat_history, request)

        chat_history.append({"role": "user", "content": user_message}) 
        messages = messages + [{"role": "user", "content": f"<chat_history> {chat_history} </chat_history>"}]

        content = self._get_relevant_context(user_message , request)
        # try:
        #     print(f"Content from vector db here :::::: {content}")
        # except Exception as e:
        #     print(f"Got error in content :: {e}")
        try:
            seen_content = set()
            combined_results = []
            
            # Add context results if relevant
            for doc in content:
                if doc.page_content not in seen_content:
                    seen_content.add(doc.page_content)
                    combined_results.append(doc)
            # print(f"Combined results from LLM interface here :::::::::::::::::::::::::::::::::: ::::::::: :::: {combined_results}")

            relevant_docs = combined_results
            metadata = [doc.metadata for doc in relevant_docs]

            scores, context = [], []
            for i in relevant_docs:
                scores.append(i.metadata["score"])
                context.append(i.page_content)

            query = messages[-1]["content"]
            # print(f"Metadata from LLM interface here :::::::::::::::::::::::::::::::::: ::::::::: :::: {metadata}")

            # print("Context from LLM interface here :::::::::::::::::::::::::::::::::: ::::::::: ::::", context)
            if context:
                system_message = messages[0]["content"]     # this is system prompt
                # error_logger.error(f"An error occurred: {e}", exc_info=True)
                system_message += f"\n\nRelevant information from knowledge base for user query, only answer from this knowledge base and if answer not available then don't answer:\n{context}"
                messages[0]["content"] = system_message
        except Exception as e:
            error_logger.error(f"An error occurred at 178: {e}", exc_info=True)
        
        print(f"LLM call now ====================================================")
        try:    
            start_time = time.perf_counter() 
            # print(f"Message going to OPENAI 115 ::::: {messages}")


            # if request.session.get(f"is_evaa_{session_id}"):
            is_evaa = redis_get(session_id, f'is_evaa_{session_id}')
            if is_evaa:
                response_format = self.response_format_for_evaa

            else:
                response_format = self.response_format_for_nonevaa

            from chat_bot.Helper.chat_limits import MAX_EVAA_OUTPUT_TOKENS

            if self.flag_for_llm == 'AZURE-OPENAI':
                print(f"Azure OpenAI at Work !!!!!!!")
                response = self.azureclient.chat.completions.create(
                    # model="gpt-35-turbo",
                    model="gpt-4o",
                    # model="gpt-4o",
                    messages=messages,
                    response_format = response_format,
                    max_tokens=MAX_EVAA_OUTPUT_TOKENS,
                    extra_headers={
                        "Helicone-Auth": f"Bearer {self.HELICONE_API_KEY}",
                        "Helicone-Property-Session_id": session_id, # Example 1
                        "Helicone-Property-Practice": product, # Example 2
                        "Helicone-Request-Id": f"prompt_{session_id}_{product}",  # Example 2
                        "Helicone-Prompt-Id": f"prompt_1_{product}",  
                        "Helicone-Session-Id": session_id, # Example 2
                        "Helicone-Session-Name": product, # Example 2
                        "Helicone-User-Id": product, # Example 2
                        "Helicone-Property-Environment": "Evaa-server-1",
                        "Helicone-Property-Feature": "chatbot",
                        # "Helicone-RateLimit-Policy": "1;w=120;u=request;s=Environment",
                        "Helicone-Property-Prompt-Type": "conversation", 
                        "Helicone-Cache-Enabled": "true", # make sure cache is enabled
                        "Cache-Control": "max-age = 2592000", # change cache limit (optional)
                        "Helicone-Cache-Bucket-Max-Size": "1", # configure cache bucket size (optional)
                        "Helicone-Cache-Seed": f"{product}_seed" 
                    }
                )
                
            elif self.flag_for_llm == "OPENAI":
                print(f"OpenAI at Work !!!!!!!")
                response = self.openaiclient.chat.completions.create(
                    messages=messages,
                    # model="gpt-4o-mini",
                    model="gpt-4o",
                    response_format= response_format,
                    temperature=0.8,
                    max_tokens=MAX_EVAA_OUTPUT_TOKENS,
                    extra_headers={
                        "Helicone-Auth": f"Bearer {self.HELICONE_API_KEY}",
                        "Helicone-Property-Session_id": session_id, # Example 1
                        "Helicone-Property-Practice": product, # Example 2
                        "Helicone-Request-Id": f"prompt_{session_id}_{product}",  # Example 2
                        "Helicone-Prompt-Id": f"prompt_1_{product}",  
                        "Helicone-Session-Id": session_id, # Example 2
                        "Helicone-Session-Name": product, # Example 2
                        "Helicone-User-Id": product, # Example 2
                        "Helicone-Property-Environment": "Evaa-server-1",
                        "Helicone-Property-Feature": "chatbot",
                        # "Helicone-RateLimit-Policy": "1;w=120;u=request;s=Environment",
                        "Helicone-Property-Prompt-Type": "conversation", 
                        "Helicone-Cache-Enabled": "true", # make sure cache is enabled
                        "Cache-Control": "max-age = 2592000", # change cache limit (optional)
                        "Helicone-Cache-Bucket-Max-Size": "1", # configure cache bucket size (optional)
                        "Helicone-Cache-Seed": f"{product}_seed" 
                    }
                )
                
        
            # Never log raw model output (UserInfo / answer text are PHI).
            answer = response.choices[0].message
            end_time = time.perf_counter() 

            try:
                input_tokens = response.usage.prompt_tokens
                output_tokens = response.usage.completion_tokens
                total_tokens_used = response.usage.total_tokens
                
                
                # print(f"Answer from openai here need IP and OP tokens used prompt token ::::::::::::::::::::::::::::::: {token} ")
                token_values ={
                    "input_tokens":input_tokens,
                    "output_tokens":output_tokens
                }
                
                error_logger.info(
                    "LLM tokens session=%s in=%s out=%s",
                    session_id,
                    input_tokens,
                    output_tokens,
                )
            except Exception as e :
                error_logger.error(
                    "Error in getting tokens in llm interface: %s",
                    type(e).__name__,
                    exc_info=True,
                )


            total_time = end_time-start_time
            print(f'Total TIme taken by LLM call :::: {total_time}')

            if self.rag_source.lower() == "pinecone" or product in self.pinecone_bot:
                # response1 = format_answer_pinecone(query, answer.content, metadata , self.pinecone_bot)
                response1 = self.format_answer_pinecone_using_llm(request , user_message, answer.content, metadata , content, self.pinecone_bot)
            elif self.rag_source.lower() == "chroma":
                response1 = format_answer_chroma(user_message, answer.content, metadata , self.pinecone_bot)

            error_logger.info(
                "LLM get_response completed session=%s product=%s",
                session_id,
                product,
            )
            log_event(path, "Function call completed : get_response (file Name : llm_interface.py)", 129, session_id)
            # print(f"LLM Main response here  :::::::::::::::::::::::::::::::::::::::::::::::: {response}")
            # print(f"LLM interface formated response :::::::::::::::::::::::::::::::::::::::::::::::: {response1}")
            return answer, response1, token_values
            # return answer
        
        except Exception as e:
            print(f'Exceptions from OpenAI :::: {e}')
            error_logger.error(f"An error occurred: {e}", exc_info=True)


    def temp_get_response_for_now_for_evaas(self, request ,chat_history, session_id):
        data = json.loads(request.body.decode('utf-8'))
        path = data.get('path', '')
        product = path.split('/')[-2] if path else ""
        bot_id = path.split('/')[-1] if path else ""
        if bot_id:
            rag_tool_module.set_active_namespace(bot_id)
        print(f"Product name in interface here :::::::::::::::::::::::::::::::::: ::::::::: :::: {product}, bot_id: {bot_id}")
        # request.session[f'product_{session_id}'] = product
        redis_set(session_id, f'product_{session_id}', product)
        
        log_event(path, "Function call : get_response (file Name : llm_interface.py)", 108, session_id)

        # Get relevant context based on similarity search
        # context, metadata = self._get_relevant_context(messages[-1]["content"], request)
        # print(f"Messages from LLM interface here :::::::::::::::::::::::::::::::::: ::::::::: :::: {messages}")
        # m = messages[-1]["content"]
        # user_message = request.session[f'user_message_{session_id}']
        # print(f"Messages to LLM interface here :::::::::::::::::::::::::::::::::: ::::::::: :::: {user_message }")
        # content = self._get_relevant_context(messages[-1]["content"], request)

        # Generating contextual query using llm
        # user_message = self.get_contextual_query(user_message , messages[-1] , request)
        # user_message = self.get_contextual_query(user_message ,chat_history, request)

        # chat_history.append({"role": "user", "content": user_message}) 
        # messages = messages + [{"role": "user", "content": f"<chat_history> {chat_history} </chat_history>"}]

        # content = self._get_relevant_context(user_message , request)
        # try:
        #     print(f"Content from vector db here :::::: {content}")
        # except Exception as e:
        #     print(f"Got error in content :: {e}")

        # -------------------------------------------------------------------------------------------------------------

        _fallback = (
            "I'm sorry, I'm having trouble processing your request right now. "
            "Please try again in a moment."
        )
        _token_values = {"input_tokens": 0, "output_tokens": 0}

        from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
        from chat_bot.Helper.chat_limits import (
            MAX_AGENT_RECURSION_LIMIT,
            MAX_AGENT_WALL_SECONDS,
            MAX_RAG_TOOL_CALLS_PER_TURN,
        )

        # Clear before invoke — never return another request's retrieval sources.
        rag_tool_module.clear_last_rag_metadata()

        # React Agent — pass each history turn as its own message (not a list as content)
        result = None
        agent_messages = _chat_history_to_langchain_messages(chat_history)
        if not agent_messages:
            agent_messages = [HumanMessage(content="Hello")]

        def _invoke_bounded():
            # Budgets must be set in this worker so ContextVars apply to tool calls.
            rag_tool_module.begin_agent_turn(
                wall_seconds=MAX_AGENT_WALL_SECONDS,
                max_rag_calls=MAX_RAG_TOOL_CALLS_PER_TURN,
            )
            try:
                return agent_executor.invoke(
                    {"messages": agent_messages},
                    {"recursion_limit": MAX_AGENT_RECURSION_LIMIT},
                )
            finally:
                rag_tool_module.end_agent_turn()

        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(_invoke_bounded)
                result = future.result(timeout=MAX_AGENT_WALL_SECONDS)
        except FuturesTimeout:
            error_logger.error(
                "Agent invoke exceeded wall-clock budget (%.1ss)",
                MAX_AGENT_WALL_SECONDS,
            )
            rag_tool_module.clear_last_rag_metadata()
            return _fallback, None, _token_values
        except Exception as e:
            # Includes langgraph GraphRecursionError when step budget is hit.
            print(f"Got error at agent call ::: {type(e).__name__}")
            error_logger.error(
                "Agent invoke failed: %s", type(e).__name__, exc_info=True
            )
            rag_tool_module.clear_last_rag_metadata()
            return _fallback, None, _token_values

        try:
            ai_responses = [msg.content for msg in result["messages"] if isinstance(msg, AIMessage)][-1]
            # Do not print ai_responses — may include patient demographics / chat PHI.

            token_values = {
                "input_tokens": 3000,
                "output_tokens": 500,
            }

            # take() returns None when the retrieval tool did not run this turn.
            response1 = rag_tool_module.take_last_rag_metadata()
            return ai_responses, response1, token_values
        except Exception as e:
            error_logger.error(
                "Agent response parse failed: %s", type(e).__name__, exc_info=True
            )
            rag_tool_module.clear_last_rag_metadata()
            return _fallback, None, _token_values

        # -------------------------------------------------------------------------------------------------------------

        # try:
        #     response = agent_executor.run(chat_history)

        #     token_values ={
        #             "input_tokens":3000,
        #             "output_tokens":500
        #         }
            
        #     print(f"Response from LLM interface here :::::::::::::::::::::::::::::::::: ::::::::: :::: {response}")
        #     response1 = None
        #     return response, response1, token_values
            
        # except Exception as e:
        #     error_logger.error(f"An error occurred at 178: {e}", exc_info=True)

        # -------------------------------------------------------------------------------------------------------------

        
        # print(f"LLM call now ====================================================")
        # try:    
        #     start_time = time.perf_counter() 
        #     # print(f"Message going to OPENAI 115 ::::: {messages}")


        #     if request.session.get(f"is_evaa_{session_id}"):
        #         response_format = self.response_format_for_evaa

        #     else:
        #         response_format = self.response_format_for_nonevaa

        #     if self.flag_for_llm == 'AZURE-OPENAI':
        #         print(f"Azure OpenAI at Work !!!!!!!")
        #         response = self.azureclient.chat.completions.create(
        #             # model="gpt-35-turbo",
        #             model="gpt-4o",
        #             # model="gpt-4o",
        #             messages=messages,
        #             response_format = response_format,
        #             extra_headers={
        #                 "Helicone-Auth": f"Bearer {self.HELICONE_API_KEY}",
        #                 "Helicone-Property-Session_id": session_id, # Example 1
        #                 "Helicone-Property-Practice": product, # Example 2
        #                 "Helicone-Request-Id": f"prompt_{session_id}_{product}",  # Example 2
        #                 "Helicone-Prompt-Id": f"prompt_1_{product}",  
        #                 "Helicone-Session-Id": session_id, # Example 2
        #                 "Helicone-Session-Name": product, # Example 2
        #                 "Helicone-User-Id": product, # Example 2
        #                 "Helicone-Property-Environment": "Evaa-server-1",
        #                 "Helicone-Property-Feature": "chatbot",
        #                 # "Helicone-RateLimit-Policy": "1;w=120;u=request;s=Environment",
        #                 "Helicone-Property-Prompt-Type": "conversation", 
        #                 "Helicone-Cache-Enabled": "true", # make sure cache is enabled
        #                 "Cache-Control": "max-age = 2592000", # change cache limit (optional)
        #                 "Helicone-Cache-Bucket-Max-Size": "1", # configure cache bucket size (optional)
        #                 "Helicone-Cache-Seed": f"{product}_seed" 
        #             }
        #         )
                
        #     elif self.flag_for_llm == "OPENAI":
        #         print(f"OpenAI at Work !!!!!!!")
        #         response = self.openaiclient.chat.completions.create(
        #             messages=messages,
        #             # model="gpt-4o-mini",
        #             model="gpt-4o",
        #             response_format= response_format,
        #             temperature=0.8,
        #             extra_headers={
        #                 "Helicone-Auth": f"Bearer {self.HELICONE_API_KEY}",
        #                 "Helicone-Property-Session_id": session_id, # Example 1
        #                 "Helicone-Property-Practice": product, # Example 2
        #                 "Helicone-Request-Id": f"prompt_{session_id}_{product}",  # Example 2
        #                 "Helicone-Prompt-Id": f"prompt_1_{product}",  
        #                 "Helicone-Session-Id": session_id, # Example 2
        #                 "Helicone-Session-Name": product, # Example 2
        #                 "Helicone-User-Id": product, # Example 2
        #                 "Helicone-Property-Environment": "Evaa-server-1",
        #                 "Helicone-Property-Feature": "chatbot",
        #                 # "Helicone-RateLimit-Policy": "1;w=120;u=request;s=Environment",
        #                 "Helicone-Property-Prompt-Type": "conversation", 
        #                 "Helicone-Cache-Enabled": "true", # make sure cache is enabled
        #                 "Cache-Control": "max-age = 2592000", # change cache limit (optional)
        #                 "Helicone-Cache-Bucket-Max-Size": "1", # configure cache bucket size (optional)
        #                 "Helicone-Cache-Seed": f"{product}_seed" 
        #             }
        #         )
                
        
        #     # print(f"Openai AI response here :: {response}")
        #     answer = response.choices[0].message
        #     error_logger.error(f"OpenaAI Response: {answer}", exc_info=True)
        #     end_time = time.perf_counter() 

            # try:
            #     input_tokens = response.usage.prompt_tokens
            #     output_tokens = response.usage.completion_tokens
            #     total_tokens_used = response.usage.total_tokens
                
                
            #     # print(f"Answer from openai here need IP and OP tokens used prompt token ::::::::::::::::::::::::::::::: {token} ")
            #     token_values ={
            #         "input_tokens":input_tokens,
            #         "output_tokens":output_tokens
            #     }
                
            #     print(f"Tokens Json is here :::::: {token_values}")
            #     error_logger.error(f"OpenaAI Tokens Here : {token_values}", exc_info=True)
            # except Exception as e :
            #     error_logger.error(f"Error in getting tokens in llm interface : {e}", exc_info=True)


            # total_time = end_time-start_time
            # print(f'Total TIme taken by LLM call :::: {total_time}')

            # if self.rag_source.lower() == "pinecone" or product in self.pinecone_bot:
            #     # response1 = format_answer_pinecone(query, answer.content, metadata , self.pinecone_bot)
            #     response1 = self.format_answer_pinecone_using_llm(request , user_message, answer.content, metadata , content, self.pinecone_bot)
            # elif self.rag_source.lower() == "chroma":
            #     response1 = format_answer_chroma(user_message, answer.content, metadata , self.pinecone_bot)

            # error_logger.error(f"OpenAI response ::: {response1}", exc_info=True)
            # log_event(path, "Function call completed : get_response (file Name : llm_interface.py)", 129, session_id)
            # # print(f"LLM Main response here  :::::::::::::::::::::::::::::::::::::::::::::::: {response}")
            # # print(f"LLM interface formated response :::::::::::::::::::::::::::::::::::::::::::::::: {response1}")
            # return answer, response1, token_values
            # return answer
        
        # except Exception as e:
        #     print(f'Exceptions from OpenAI :::: {e}')
        #     error_logger.error(f"An error occurred: {e}", exc_info=True)

# working 2nd with list and json --- >>>
    @with_langtrace_root_span()
    def _get_relevant_context(self, query, request):
        data = json.loads(request.body.decode('utf-8'))
        session_id = data.get('session_id', '')
        product = request.session[f'product_{session_id}']
        print(f"Product name in interface here 1:::::::::::::::::::::::::::::::::: ::::::::: :::: {product}")
        if self.rag_source.lower() == "pinecone" or product in self.pinecone_bot:
            print(f"Pinecone Pinecone Pinecone Pinecone Pinecone Pinecone Pinecone Pinecone Pinecone Pinecone Pinecone Pinecone Pinecone Pinecone Pinecone Pinecone Pinecone {self.pinecone_bot} and original {product} ")
            return self._get_context_from_pinecone(query, request)
        elif self.rag_source.lower() == "chroma":
            print(f"Inside Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma Chroma ")
            return self._get_context_from_chroma(query, request)
        else:
            return "Invalid RAG source configured."




# DATA RETRIVER FROM PINE CONE ::: 
    def _get_context_from_pinecone(self, query, request, path='REMOVED_WELCOMEFORM_SECRET'):
        data = json.loads(request.body.decode('utf-8'))
        session_id = data.get('session_id', '')
        path = data.get('path', path)
        path1 = path.split('/')
        namespace = path1[-1]    
        print(f"Namespace for pinecone here ::: {namespace}")                                       # Need to replace with the actual namespace
        # namespace = "trial_v1"  
        index = self.pc.Index(PINECONE_INDEX_NAME)
        
        try:
            ranked_results = index.search_records(
            namespace=namespace, 
            query={
                "inputs": {"text": query}, 
                "top_k": 7
            },
            # rerank={
            #     "model": "bge-reranker-v2-m3",
            #     "top_n": 5,
            #     "rank_fields": ["text"]
            # },
            # fields=["category", "text"]                   # Parameter is for the fields to be returned
            )

            results = ranked_results.result.hits
            # print(f"Ranked results from Pinecone ::: {results}")
        except Exception as e:
            return f"Error retrieving context from Pinecone: {e}"

        processed_results = []
        try:
            for i in range(len(results)):  # Iterate over all returned results
                log_event(path, f"In llm interface > get context from pinecone > ", 338, session_id)
                m = results[i]["fields"]["text"]
                # print(f"Results from Pinecone ::: {m}")
                
                if results[i]["_score"] > 0.07:
                    try:
                        data = Document(
                            page_content=self.clear_context(results[i]["fields"]["text"]),
                            metadata={key: value for key, value in results[i]["fields"].items() if key != "text"} | {"score": results[i]["_score"]}
                        )
                        processed_results.append(data)
                        # print(processed_results)
                    except Exception as e:
                        error_logger.error(f"Error while entering metadata and result : ---------------------->>>> {e}", exc_info=True)

                
            # print(f"Processed results from Pinecone ::: {processed_results}")
            log_event(path, f"Function call Completed: _get_relevant_context_from_chroma (llm_interface)", 274, session_id)
        except Exception as e:
            print(f"Error while processing results: {e}")
        # print(" Relevant document ############################################################################################>>>>>>>>>>>>>>>>>>>>", processed_results)
        # return related_documents, metadata
        return processed_results

    

    # @never_cache
    def _get_context_from_chroma(self, query, request, path='REMOVED_WELCOMEFORM_SECRET'):
        data = json.loads(request.body.decode('utf-8'))
        session_id = data.get('session_id', '')
        path = data.get('path', path)  # Default to the hardcoded path if not provided in the request
        log_event(path, "Function call : _get_relevant_context_from_chroma (file name : llm_interface.py)", 228, session_id)
        
        try:
            rag_logger.info(f"RAG query logged: {query}")
            print(f"Path from llm_Interface :::--------------------------------->>>> {path}")
            
            # Database setup
            db_path = chroma_db_path  # Ensure this variable is defined correctly


            # chroma_db = PersistentClient(path=db_path)
            chroma_db = load_from_local()

            # Extract collection name from the path
            path1 = path.split('/')
            if len(path1) < 2:
                raise ValueError("Path must include at least two levels (e.g., /parent/child)")
            
            collection_name = path1[-1]
            # collection_name = 'practice1'
            log_event(path, f"Inside : _get_relevant_context_from_chroma - accessing collection '{collection_name}'", 244, session_id)
            # Fetch collection
            # if collection_name == "recipes":
            #     collection_name = "Recipes"
            collection = chroma_db.get_collection(collection_name)
            if not collection:
                raise ValueError(f"Collection '{collection_name}' not found in the database")
            rag_logger.info(f"Querying collection : {collection}")
            # Perform the query
            log_event(path, f"Inside : _get_relevant_context_from_chroma - querying collection '{collection_name}'", 244, session_id)
            results = collection.query(query_texts=[query], n_results=7)  # Fetch only top 10 results
            # print("result at 563 ::::::::::::::::: ",results["documents"][0])
            # rag_logger.info(f"result at 305 ::::::::::::::::::: {results}")
            
            # chroma_db.persist()
            
            # print(query, "--------------------------------------------------------------------->>>>>>>>>>>>", results)
            # rag_logger.info(f"Top 7 Fetched Relevant RAG data : {results["documents"]}")
        
        except Exception as e:
            print(f"Error while querying ChromaDB: {e}")
            error_logger.error(f"Error while querying ChromaDB: --------------------------------------->>>> {e}", exc_info=True)
            return []  # Return an empty list if an error occurs

        related_documents = []
        metadata = []
        processed_results = []

        log_event(path, f"Inside: _get_relevant_context_from_chroma - loop for related data fetching", 262, session_id)

        try:
            for i in range(len(results['ids'][0])):  # Iterate over all returned results
                # Check if the similarity score is below the threshold
                # if results['distances'][0][i] < 1.2:
                #     # Add only the page content to the related_documents list
                #     related_documents.append(results["documents"][0][i])
                #     print(f"relevant doc update ------ {i}")

                #     data = {}
                #     # data = Document(page_content=results["documents"][0][i], metadata=results["metadatas"][0][i])
                #     metadata.append(results["metadatas"][0][i])
                #     metadata[i].update({'score':results['distances'][0][i]})
                #     # metadata['score'].append(metadata['distances'][0][i])
                #     # metadata.append(data)
                #     print(f"Metadata update ------ {i}")
                log_event(path, f"In llm interface > get context from chroma > ", 338, session_id)

                count = 0
                for val in results["metadatas"][0]:
                    # print(val["source_type"])
                    if val["source_type"] == "scraping":
                        count += 1

                print("count at 601 ::::::::::::::", count)

                # if count >= len(results["documents"][0])//2:
                
                if count >= 2:

                    if results['distances'][0][i] < 1.6:
                        try:
                    # clear_context(results["documents"][0][i])
                            data = Document(page_content=self.clear_context(results["documents"][0][i]), metadata=results["metadatas"][0][i])
                            data.metadata['score'] = results["distances"][0][i]
                            processed_results.append(data)
                            # print(processed_results)
                        except Exception as e:
                            error_logger.error(f"Error while entering metadata and result : ---------------------->>>> {e}", exc_info=True)
                else:
                    if results['distances'][0][i] < 1.6:
                        try:
                    # clear_context(results["documents"][0][i])
                            data = Document(page_content=self.clear_context(results["documents"][0][i]), metadata=results["metadatas"][0][i])
                            data.metadata['score'] = results["distances"][0][i]
                            processed_results.append(data)
                            # print(processed_results)
                        except Exception as e:
                            error_logger.error(f"Error while entering metadata and result : ---------------------->>>> {e}", exc_info=True)

                
            
            log_event(path, f"Function call Completed: _get_relevant_context_from_chroma (llm_interface)", 274, session_id)
            # rag_logger.info(f"Metadata content ::::::::::::::::::: {processed_results}")
        except Exception as e:
            print(f"Error while processing results: {e}")
        # print(f"Metadata :::::::::::::::::::::::::::::: ------------------------->>>>>>>>>>>>>>>>>>>>>>>>  {metadata}")
        # rag_logger.info(f"Relevant RAG data : {processed_results}")
        # print(" Relevant document ############################################################################################>>>>>>>>>>>>>>>>>>>>", processed_results)
        # return related_documents, metadata
        return processed_results

 

    # @with_langtrace_root_span()
    def get_intent(self, messages):
        try:
            

            # response = self.azureclient.chat.completions.create(
            #     model="gpt-4o",
            #     messages=messages,
                
            # )

            response = self.openaiclient.chat.completions.create(
                    messages=messages,
                    model="gpt-4.1-nano",
                    # model="gpt-4o-mini",
                    # model="gpt-4o",
                    temperature=0.8,
                )
            
            # print(f"Intent respone here ::: {response}")
            # print(f"Intent here from openai :::{response.choices[0].message}")
            return response.choices[0].message
        
        except Exception as e:
            error_logger.error(f"An error occurred: {e}", exc_info=True)
            print(f'Error in intent retrieval: {e}')
            
"""

[{'location': 'all', 'source': 'MaximEyes.com', 'source_type': 'qna', 'unique_id': '44a3a770-3341-4ebd-8c0f-dfca32e52fde'},
 {'location': 'all', 'source': 'MaximEyes.com', 'source_type': 'qna', 'unique_id': '34bd9e42-1903-470f-ae41-e5f0b32cc1a8'},
   {'location': 'All', 'source': 'MaximEyes.com', 'source_type': 'qna', 'unique_id': 'f4110a19-4c53-42a4-bd3a-b50365915cf0'}, 
   {'location': 'All', 'source': 'MaximEyes.com', 'source_type': 'qna', 'unique_id': 'b15189a7-f827-4b95-8635-941421e7855b'}, 
   {'location': 'All', 'source': 'MaximEyes.com', 'source_type': 'qna', 'unique_id': '0473948e-b688-4891-98df-28ee3aa1b8fd'}, 
   {'location': 'All', 'source': 'MaximEyes.com', 'source_type': 'qna', 'unique_id': 'e086c497-4ca6-45d2-b676-8da67f20443a'}, 
   {'location': 'All', 'source': 'MaximEyes.com', 'source_type': 'qna', 'unique_id': 'f43501b8-f15c-4099-aaa8-3b8386008b0a'}]

"""



def format_answer_chroma(query, answer, metadatas, product = None , vid_src: int = 1, pdf_src: int = 1, web_src: int = 1):
    video_sources = []
    pdf_sources = []
    web_url_sources = []
    qna_source = None

    try:
        rag_logger.info(f"Metadata content if content at 402 ::::::::::::::::::: {metadatas}")
        if metadatas :
            for metadata in metadatas:
                rag_logger.info(f"Metadata content if content at 405 ::::::::::::::::::: {metadata}")
                try:
                    # if metadata[0]["source_type"] == 'qna' and metadata["score"] < 0.8 and qna_source is None:
                    if metadata["source_type"] == 'qna' and metadata["score"] < 0.8 and qna_source is None:
                        # qna_source = metadata.get('source', 'QnA Database')# enable this to get source of PDF's
                        pass

                    # elif metadata[0]["source_type"] == 'video' and len(video_sources) < vid_src and metadata["score"] < 1.5:
                    elif metadata["source_type"] == 'video' and len(video_sources) < vid_src and metadata["score"] < 1.4:
                        rag_logger.info(f"Metadata content if content is from video ::::::::::::::::::: {metadata}")
                        if product == "maximeye":
                            file_link = metadata.get('file_link').replace(
                                    "https://prodaichatbotstorage.blob.core.windows.net",
                                    "https://training-material2.maximeyes.com"
                                )
                        else:
                            file_link = metadata.get('file_link')
    
                        video_sources.append({
                            # "file_link": metadata.get('file_link'),
                            "file_link": file_link,
                            "file_name": metadata.get('file_name'),
                            "source": metadata.get('source'),
                            "start_time": metadata.get('start_time'),
                            "stop_time": metadata.get('stop_time'),
                            "score": metadata.get('score'),
                        })
                    # elif metadata[0]["source_type"] == 'pdf' and len(pdf_sources) < pdf_src and metadata["score"] < 1:
                    elif metadata["source_type"] == 'pdf' and len(pdf_sources) < pdf_src and metadata["score"] < 1.4:
                        if product == "maximeye":
                            file_link = metadata.get('file_link').replace(
                                    "https://prodaichatbotstorage.blob.core.windows.net",
                                    "https://training-material2.maximeyes.com"
                                )
                        else:
                            file_link = metadata.get('file_link')

                        pdf_source = {
                            "source": metadata.get('source'),
                            # "file_link": metadata.get('file_link'),
                            "file_link": file_link,
                            "page": metadata.get('page'),
                            "images": []
                        }
                        pdf_sources.append(pdf_source)

                    elif metadata["source_type"] == 'scraping' and len(web_url_sources) < web_src and metadata["score"] < 2:
                        web_source = {
                            "file_link": metadata.get('url'),
                        }
                        web_url_sources.append(web_source)
                except Exception as e:
                    error_logger.error(f"An error occurred at 468: {e}", exc_info=True)
                    
                
        if qna_source:
            return {
                "Answer": answer,
                "Video_Source": None,
                "PDF_Sources": None,
                "Web_Sources": None,
                "QnA_Source": qna_source
            }
        else:
            return {
                "Answer": answer,
                "Video_Source": video_sources if video_sources else None,
                "PDF_Sources": pdf_sources if pdf_sources else None,
                "Web_Sources": web_url_sources if web_url_sources else None,
                "QnA_Source": qna_source
                }
    except Exception as e:
        error_logger.error(f"An error occurred in format_answer: {e}", exc_info=True)
        return {
            "Answer": answer,
            "Video_Source": None,
            "PDF_Sources": None,
            "Web_Sources": None,
            "QnA_Source": None
        }


def format_answer_pinecone(query, answer, metadatas, product = None , vid_src: int = 1, pdf_src: int = 1, web_src: int = 1 ):
    video_sources = []
    pdf_sources = []
    web_url_sources = []
    guide_sources = []
    qna_source = None

    try:
        rag_logger.info(f"Metadata content if content at 402 ::::::::::::::::::: {metadatas}")
        if metadatas :
            for metadata in metadatas:
                # print(f"Metadata content Here at 405 ::::::::::::::::::: {metadata}")
                rag_logger.info(f"Metadata content if content at 405 ::::::::::::::::::: {metadata}")
                try:
                    # if metadata[0]["source_type"] == 'qna' and metadata["score"] < 0.8 and qna_source is None:
                    if metadata["source_type"] == 'qna' and metadata["score"] < 0.8 and qna_source is None:
                        # qna_source = metadata.get('source', 'QnA Database')# enable this to get source of PDF's
                        pass

                    # elif metadata[0]["source_type"] == 'video' and len(video_sources) < vid_src and metadata["score"] < 1.5:
                    elif metadata["source_type"] == 'video' and len(video_sources) < vid_src and metadata["score"] > 0.81:
                        rag_logger.info(f"Metadata content if content is from video ::::::::::::::::::: {metadata}")

                        if product == "maximeye":
                            file_link = metadata.get('file_link').replace(
                                    "https://prodaichatbotstorage.blob.core.windows.net",
                                    "https://training-material2.maximeyes.com"
                                )
                        else:
                            file_link = metadata.get('file_link')
                        video_sources.append({
                            # "file_link": metadata.get('file_link'),
                            "file_link": file_link,
                            "file_name": metadata.get('file_name'),
                            "source": metadata.get('source'),
                            "start_time": metadata.get('start_time'),
                            "stop_time": metadata.get('stop_time'),
                            "score": metadata.get('score'),
                        })
                    # elif metadata[0]["source_type"] == 'pdf' and len(pdf_sources) < pdf_src and metadata["score"] < 1:
                    elif metadata["source_type"] == 'pdf' and len(pdf_sources) < pdf_src and metadata["score"] > 0.8:
                        if product == "maximeye":
                            file_link = metadata.get('file_link').replace(
                                    "https://prodaichatbotstorage.blob.core.windows.net",
                                    "https://training-material2.maximeyes.com"
                                )
                        else:
                            file_link = metadata.get('file_link')

                        pdf_source = {
                            "source": metadata.get('source'),
                            # "file_link": metadata.get('file_link'),
                            "file_link": file_link,
                            "page": metadata.get('page'),
                            "images": []
                        }
                        pdf_sources.append(pdf_source)

                    elif metadata["source_type"] in ('scraping', 'html', 'web') and len(web_url_sources) < web_src and metadata["score"] > 0.8:
                        web_source = {
                            "file_link": metadata.get('file_link') or metadata.get('url'),
                        }
                        web_url_sources.append(web_source)

                    elif metadata["source_type"] == "guide":
                        guide_sources.append({
                            "guide_id": metadata.get("guide_id") or "",
                            "guide_name": metadata.get("guide_name") or metadata.get("source") or "Interactive Guide",
                            "guide_link": metadata.get("guide_link") or metadata.get("file_link") or "",
                            "description": metadata.get("description") or "",
                            "source": metadata.get("guide_name") or metadata.get("source") or "Interactive Guide",
                            "uid": metadata.get("uid"),
                        })
                except Exception as e:
                    error_logger.error(f"An error occurred at 468: {e}", exc_info=True)
                    
        top_guide = guide_sources[0] if guide_sources else None

        if qna_source:
            return {
                "Answer": answer,
                "Top_Guide": top_guide,
                "Guide_Sources": guide_sources if guide_sources else None,
                "Video_Source": None,
                "PDF_Sources": None,
                "Web_Sources": None,
                "QnA_Source": qna_source
            }
        else:
            if pdf_sources:
                if pdf_sources[0]["source"] in ["Billing-Benefits-Calculator-VSP.pdf"]:
                    val = None
                else:
                    val = pdf_sources
            else:
                val = None
            return {
                "Answer": answer,
                "Top_Guide": top_guide,
                "Guide_Sources": guide_sources if guide_sources else None,
                "Video_Source": video_sources if video_sources else None,
                # "PDF_Sources": pdf_sources if pdf_sources else None,
                "PDF_Sources": val,
                "Web_Sources": web_url_sources if web_url_sources else None,
                "QnA_Source": qna_source
                }
        
    except Exception as e:
        error_logger.error(f"An error occurred in format_answer: {e}", exc_info=True)
        return {
            "Answer": answer,
            "Top_Guide": None,
            "Guide_Sources": None,
            "Video_Source": None,
            "PDF_Sources": None,
            "Web_Sources": None,
            "QnA_Source": None
        }







# def format_answer_pinecone(query, answer, metadatas, vid_src: int = 1, pdf_src: int = 1):
#     video_sources = []
#     pdf_sources = []
#     qna_source = None
#     best_source = None  # Store the best matching source across video and PDF

#     try:
#         rag_logger.info(f"Metadata content at 402 ::::::::::::::::::: {metadatas}")
#         if metadatas:
#             for metadata in metadatas:
#                 rag_logger.info(f"Metadata content at 405 ::::::::::::::::::: {metadata}")
#                 print(f"Metadata content Here at 405 ::::::::::::::::::: {metadata}")
#                 try:
#                     if metadata["source_type"] == "qna" and metadata["score"] < 0.8 and qna_source is None:
#                         pass  # Optionally enable storing QnA sources

#                     elif metadata["source_type"] in ["video", "pdf"] and metadata["score"] > 0.07:
#                         source_data = {
#                             "source_type": metadata["source_type"],
#                             "score": metadata["score"],
#                             "source": metadata.get("source"),
#                             "file_link": metadata.get("file_link"),
#                             "file_name": metadata.get("file_name"),
#                             "start_time": metadata.get("start_time"),
#                             "stop_time": metadata.get("stop_time"),
#                             "page": metadata.get("page"),
#                             "images": []
#                         }

#                         # Keep track of the highest-scoring source
#                         if best_source is None or metadata["score"] > best_source["score"]:
#                             best_source = source_data

#                 except Exception as e:
#                     error_logger.error(f"An error occurred at 468: {e}", exc_info=True)

#         # Store the best source in respective lists
#         if best_source:
#             if best_source["source_type"] == "video" and len(video_sources) < vid_src:
#                 video_sources.append(best_source)
#             elif best_source["source_type"] == "pdf" and len(pdf_sources) < pdf_src:
#                 pdf_sources.append({
#                     "source": best_source["source"],
#                     "file_link": best_source["file_link"],
#                     "page": best_source["page"],
#                     "images": best_source["images"]
#                 })

#         if qna_source:
#             return {
#                 "Answer": answer,
#                 "Video_Source": None,
#                 "PDF_Sources": None,
#                 "QnA_Source": qna_source
#             }
#         else:
#             return {
#                 "Answer": answer,
#                 "Video_Source": video_sources if video_sources else None,
#                 "PDF_Sources": pdf_sources if pdf_sources else None,
#                 "QnA_Source": qna_source
#             }

#     except Exception as e:
#         error_logger.error(f"An error occurred in format_answer: {e}", exc_info=True)
#         return {
#             "Answer": answer,
#             "Video_Source": None,
#             "PDF_Sources": None,
#             "QnA_Source": None
#         }
















