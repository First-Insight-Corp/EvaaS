import os
import contextvars
import time
from pinecone import Pinecone
from langchain_core.tools import tool
from chat_bot.config import PINECONE_API_KEY, PINECONE_INDEX_NAME, base_url
import requests
from typing import Any, List, Optional

from chat_bot.Helper.chat_limits import MAX_RAG_TOOL_CALLS_PER_TURN

# Per-request retrieval metadata for UI — never a process-wide global (cross-tenant leak).
_last_rag_metadata: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar(
    "last_rag_metadata", default=None
)
# Per-turn budgets for ReAct → rag_retrieval_tool (guest-steerable cost).
_rag_calls_this_turn: contextvars.ContextVar[int] = contextvars.ContextVar(
    "rag_calls_this_turn", default=0
)
_agent_deadline_monotonic: contextvars.ContextVar[Optional[float]] = contextvars.ContextVar(
    "agent_deadline_monotonic", default=None
)
_hidden_resources_this_turn: contextvars.ContextVar[Optional[List]] = contextvars.ContextVar(
    "hidden_resources_this_turn", default=None
)


def clear_last_rag_metadata() -> None:
    _last_rag_metadata.set(None)


def set_last_rag_metadata(metadata: Optional[dict]) -> None:
    _last_rag_metadata.set(metadata)


def get_last_rag_metadata() -> Optional[dict]:
    return _last_rag_metadata.get()


def take_last_rag_metadata() -> Optional[dict]:
    """Return this request's metadata and clear so it cannot leak to another caller."""
    meta = _last_rag_metadata.get()
    _last_rag_metadata.set(None)
    return meta


def begin_agent_turn(*, wall_seconds: float, max_rag_calls: int = MAX_RAG_TOOL_CALLS_PER_TURN) -> None:
    """Reset per-HTTP-request budgets before agent_executor.invoke."""
    _rag_calls_this_turn.set(0)
    _hidden_resources_this_turn.set(None)
    try:
        seconds = float(wall_seconds)
    except (TypeError, ValueError):
        seconds = 45.0
    _agent_deadline_monotonic.set(time.monotonic() + max(1.0, seconds))
    # max_rag_calls kept as module default; value is read from chat_limits at check time.
    _ = max_rag_calls


def end_agent_turn() -> None:
    _rag_calls_this_turn.set(0)
    _agent_deadline_monotonic.set(None)
    _hidden_resources_this_turn.set(None)


def _agent_turn_exhausted() -> Optional[str]:
    deadline = _agent_deadline_monotonic.get()
    if deadline is not None and time.monotonic() >= deadline:
        return "Retrieval skipped: turn time budget exhausted."
    used = int(_rag_calls_this_turn.get() or 0)
    if used >= MAX_RAG_TOOL_CALLS_PER_TURN:
        return (
            "Retrieval limit reached for this turn. "
            "Answer from context already retrieved, or say you need a follow-up."
        )
    return None


pinecone = Pinecone(api_key=PINECONE_API_KEY)
index = pinecone.Index(PINECONE_INDEX_NAME)


def _api_url(path: str) -> str:
    return f"{base_url.rstrip('/')}/{path.lstrip('/')}"


def _welcomeform_auth_payload() -> Optional[dict]:
    """Build Authenticate payload from env or per-bot credential lookup — never hardcode secrets."""
    bot_id = os.getenv("WELCOMEFORM_BOT_ID", "").strip()
    if bot_id:
        try:
            resp = requests.get(
                _api_url("api/PracticeDetails/CB_GetVendorsCredentialsFromBotID"),
                params={"BotID": bot_id},
                timeout=15,
            )
            resp.raise_for_status()
            vendors = resp.json()
            if isinstance(vendors, list):
                match = next(
                    (
                        item
                        for item in vendors
                        if isinstance(item, dict) and item.get("vendorName") == "WelcomeformAPI"
                    ),
                    None,
                )
                if match and match.get("vendorId") and match.get("vendorPassword") and match.get("accountId"):
                    return {
                        "vendorId": match["vendorId"],
                        "vendorPassword": match["vendorPassword"],
                        "accountId": match["accountId"],
                    }
        except Exception as e:
            print(f"Per-bot credential lookup failed: {type(e).__name__}")

    vendor_id = os.getenv("WELCOMEFORM_VENDOR_ID", "").strip()
    vendor_password = os.getenv("WELCOMEFORM_VENDOR_PASSWORD", "").strip()
    account_id = os.getenv("WELCOMEFORM_ACCOUNT_ID", "").strip()
    if vendor_id and vendor_password and account_id:
        return {
            "vendorId": vendor_id,
            "vendorPassword": vendor_password,
            "accountId": account_id,
        }
    return None


def authenticate() -> str:
    """Authenticate with Welcomeform API; returns bearer token string."""
    payload = _welcomeform_auth_payload()
    if not payload:
        print(
            "Authentication skipped: set WELCOMEFORM_BOT_ID or "
            "WELCOMEFORM_VENDOR_ID / WELCOMEFORM_VENDOR_PASSWORD / WELCOMEFORM_ACCOUNT_ID"
        )
        return ""
    url = _api_url("Authenticate")
    headers = {"Content-Type": "application/json"}
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=30)
        response.raise_for_status()
        return response.text.strip().strip('"')
    except Exception as e:
        print(f"Authentication failed: {type(e).__name__}")
        return ""


def Get_Hidden_Resource_List() -> List:
    """Return list of resource UIDs that should hide reference links in the UI."""
    cached = _hidden_resources_this_turn.get()
    if cached is not None:
        return cached

    url = _api_url("api/Message/CBGetHiddenResourceList")
    authentication = authenticate()
    if not authentication:
        _hidden_resources_this_turn.set([])
        return []
    headers = {"Authorization": f"Bearer {authentication}"}
    try:
        response = requests.get(url, headers=headers, timeout=15)
        response.raise_for_status()
        data = response.json()
        if isinstance(data, list):
            result = data
        elif isinstance(data, dict):
            result = data.get("hiddenResources") or data.get("uids") or []
        else:
            result = []
    except Exception as e:
        print(f"API call failed (hidden resources): {type(e).__name__}")
        result = []
    _hidden_resources_this_turn.set(result)
    return result


def _hit_fields(hit: Any) -> dict:
    if hasattr(hit, "fields"):
        return dict(hit.fields)
    if isinstance(hit, dict):
        return dict(hit.get("fields") or hit)
    return {}


def _format_hits_for_agent(hits: list, hidden_uids: List) -> tuple[str, dict]:
    """Build agent context text and UI metadata from Pinecone hits."""
    text_chunks = []
    pdf_sources = []
    video_sources = []
    web_sources = []
    guide_sources = []

    for hit in hits:
        fields = _hit_fields(hit)
        text = (fields.get("text") or "").strip()
        uid = fields.get("uid")
        source_type = fields.get("source_type")
        hide_refs = uid and hidden_uids and uid in hidden_uids

        if text:
            chunk = text
            if not hide_refs:
                file_link = fields.get("file_link")
                if source_type == "pdf" and file_link:
                    page = fields.get("page")
                    page_note = f" (Page {int(page)})" if page else ""
                    chunk += f"\nSource: [{fields.get('source', 'PDF')}]({file_link}){page_note}"
                    pdf_sources.append(
                        {
                            "file_link": file_link,
                            "page": fields.get("page"),
                            "source": fields.get("source"),
                        }
                    )
                elif source_type == "video" and file_link:
                    chunk += f"\nVideo: [{fields.get('file_name', 'Video')}]({file_link})"
                    video_sources.append(
                        {
                            "file_link": file_link,
                            "file_name": fields.get("file_name"),
                        }
                    )
                elif source_type in ("html", "scraping", "web") and file_link:
                    main_heading = fields.get("heading_path", "").split(" > ")[0].strip() if fields.get("heading_path") else ""
                    source_name = (
                        main_heading
                        or fields.get("filename")
                        or fields.get("source")
                        or "Web Article"
                    )
                    chunk += f"\nSource: [{source_name}]({file_link})"
                    if not any(ws.get("file_link") == file_link for ws in web_sources):
                        web_sources.append(
                            {
                                "file_link": file_link,
                                "source": source_name,
                                "filename": fields.get("filename"),
                                "heading_path": fields.get("heading_path"),
                            }
                        )
                elif source_type == "guide":
                    guide_id = fields.get("guide_id") or ""
                    guide_name = fields.get("guide_name") or fields.get("source") or "Interactive Guide"
                    guide_link = fields.get("guide_link") or file_link or ""
                    description = fields.get("description") or ""

                    guide_info_lines = ["[Interactive Guide Information]"]
                    if guide_id:
                        guide_info_lines.append(f"- Guide Number / ID: {guide_id}")
                    if guide_name:
                        guide_info_lines.append(f"- Guide Name: {guide_name}")
                    if description:
                        guide_info_lines.append(f"- Description: {description}")
                    if guide_link:
                        guide_info_lines.append(f"- Link: {guide_link}")

                    guide_header = "\n".join(guide_info_lines)
                    chunk = f"{guide_header}\n\nGuide Content & Steps:\n{text}"

                    if not any(gs.get("guide_id") == guide_id and gs.get("guide_name") == guide_name for gs in guide_sources):
                        guide_sources.append(
                            {
                                "guide_id": guide_id,
                                "guide_name": guide_name,
                                "guide_link": guide_link,
                                "description": description,
                                "source": guide_name,
                                "uid": uid,
                            }
                        )
            text_chunks.append(chunk)

    # The primary guide is presented in the chat text by the LLM.
    # Bottom references will only contain secondary / other relatable guides (if any).
    other_guides = guide_sources[1:] if len(guide_sources) > 1 else None

    metadata = {
        "Answer": None,
        "Guide_Sources": other_guides,
        "Video_Source": video_sources or None,
        "PDF_Sources": pdf_sources or None,
        "Web_Sources": web_sources or None,
        "QnA_Source": None,
    }
    set_last_rag_metadata(metadata)

    if not text_chunks:
        return "", metadata

    return "\n\n---\n\n".join(text_chunks), metadata


DEFAULT_PINECONE_NAMESPACE: str = os.getenv("DEFAULT_PINECONE_NAMESPACE", "qa4s").strip()

_active_namespace: contextvars.ContextVar[str] = contextvars.ContextVar(
    "active_namespace", default=DEFAULT_PINECONE_NAMESPACE
)
current_namespace: str = DEFAULT_PINECONE_NAMESPACE


def set_active_namespace(ns: str):
    """Set the Pinecone namespace for retrieval."""
    global current_namespace
    if ns:
        cleaned = str(ns).strip()
        current_namespace = cleaned
        _active_namespace.set(cleaned)


def get_active_namespace() -> str:
    """Get the active Pinecone namespace."""
    try:
        val = _active_namespace.get()
        if val:
            return val
    except LookupError:
        pass
    return current_namespace or DEFAULT_PINECONE_NAMESPACE


@tool
def rag_retrieval_tool(query: str) -> str:
    """
    Retrieve relevant information from the vector store based on the user's query.

    Args:
        query: The search query string

    Returns:
        Retrieved information from the knowledge base
    """
    exhausted = _agent_turn_exhausted()
    if exhausted:
        return exhausted

    clear_last_rag_metadata()  # reset for this tool call only (request-scoped)
    _rag_calls_this_turn.set(int(_rag_calls_this_turn.get() or 0) + 1)

    ns = get_active_namespace()
    hidden_resources_list = Get_Hidden_Resource_List()

    try:
        ranked_results = index.search_records(
            namespace=ns,
            top_k=7,
            inputs={"text": query},
            rerank={
                "model": "bge-reranker-v2-m3",
                "top_n": 5,
                "rank_fields": ["text"],
            },
        )
        hits = ranked_results.result.hits if ranked_results and ranked_results.result else []

        # If primary namespace returned no hits, try fallback namespace
        fallback_ns = DEFAULT_PINECONE_NAMESPACE
        if not hits and fallback_ns and ns != fallback_ns:
            print(f"No hits in namespace '{ns}', trying fallback namespace '{fallback_ns}'...")
            fallback_results = index.search_records(
                namespace=fallback_ns,
                top_k=7,
                inputs={"text": query},
                rerank={
                    "model": "bge-reranker-v2-m3",
                    "top_n": 5,
                    "rank_fields": ["text"],
                },
            )
            hits = fallback_results.result.hits if fallback_results and fallback_results.result else []
        elif hits and fallback_ns and not any(_hit_fields(h).get("source_type") == "guide" for h in hits):
            # If top hits have documentation (PDFs/HTML) but no interactive guide, check fallback namespace for guides
            try:
                guide_kwargs = {
                    "namespace": fallback_ns,
                    "top_k": 5,
                    "inputs": {"text": query},
                    "rerank": {
                        "model": "bge-reranker-v2-m3",
                        "top_n": 3,
                        "rank_fields": ["text"],
                    },
                }
                try:
                    guide_results = index.search_records(**guide_kwargs, filter={"source_type": "guide"})
                except Exception:
                    guide_results = index.search_records(**guide_kwargs)

                guide_hits = guide_results.result.hits if guide_results and guide_results.result else []
                for gh in guide_hits:
                    if _hit_fields(gh).get("source_type") == "guide":
                        hits.append(gh)
            except Exception as _ge:
                print(f"Guide search fallback error: {_ge}")

        if not hits:
            set_last_rag_metadata(
                {
                    "Answer": None,
                    "Top_Guide": None,
                    "Guide_Sources": None,
                    "Video_Source": None,
                    "PDF_Sources": None,
                    "Web_Sources": None,
                    "QnA_Source": None,
                }
            )
            return "No relevant information was found in the knowledge base for this query."

        body, _meta = _format_hits_for_agent(hits, hidden_resources_list)
        print(f"Pinecone RAG hits: {len(hits)} chunks (ns: {ns}), metadata keys: {list((_meta or {}).keys())}")
        return f"Knowledge base results:\n\n{body}"

    except Exception as e:
        print(f"Pinecone RAG error: {e}")
        clear_last_rag_metadata()
        return f"Error retrieving context from Pinecone: {e}"

