import requests
import traceback
from datetime import datetime

from django.conf import settings

from .config import base_url
from .Helper.audit_redact import redact_audit_body


class FrameAncestorsMiddleware:
    """Emit CSP frame-ancestors so only allowlisted sites may embed the chatbot."""

    def __init__(self, get_response):
        self.get_response = get_response
        ancestors = getattr(settings, "CHATBOT_FRAME_ANCESTORS", None) or ["'self'"]
        self._embed_csp = "frame-ancestors " + " ".join(ancestors)
        # Admin must never inherit the clinic embed allowlist (clickjacking).
        self._admin_csp = "frame-ancestors 'none'"

    def __call__(self, request):
        response = self.get_response(request)
        path = (getattr(request, "path", None) or "").lstrip("/")
        # /admin/ keeps DENY framing — clinic CHATBOT_FRAME_ANCESTORS must not override.
        if path == "admin" or path.startswith("admin/"):
            csp = self._admin_csp
            response["X-Frame-Options"] = "DENY"
        else:
            csp = self._embed_csp
        existing = response.get("Content-Security-Policy", "")
        if "frame-ancestors" not in existing:
            response["Content-Security-Policy"] = (
                f"{existing}; {csp}".strip("; ") if existing else csp
            )
        elif path == "admin" or path.startswith("admin/"):
            # Replace a looser frame-ancestors (e.g. from an earlier layer).
            response["Content-Security-Policy"] = self._rewrite_frame_ancestors(
                existing, self._admin_csp
            )
        return response

    @staticmethod
    def _rewrite_frame_ancestors(existing: str, replacement: str) -> str:
        parts = [p.strip() for p in existing.split(";") if p.strip()]
        kept = [p for p in parts if not p.lower().startswith("frame-ancestors")]
        kept.append(replacement)
        return "; ".join(kept)


class RequestAuditMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):

        if "CB_InsertLogRequestAudit" in request.path:
            return self.get_response(request)

        request_time = datetime.utcnow()
        error = None
        response_body = None
        status_code = None

        try:
            response = self.get_response(request)
            status_code = response.status_code

            try:
                # Never forward raw bodies — may hold JWTs, OTPs, PHI, admin passwords.
                response_body = redact_audit_body(response.content.decode("utf-8"))
            except Exception:
                response_body = None

        except Exception as ex:
            status_code = 500
            error = redact_audit_body(str(ex)) or type(ex).__name__
            response_body = redact_audit_body(traceback.format_exc())
            raise

        finally:
            self.send_audit_log(
                request,
                request_time,
                response_body,
                status_code,
                error
            )

        return response

    def send_audit_log(self, request, request_time, response_body, status_code, error):
        try:
            from chat_bot.Helper.chat_limits import client_ip_exact_from_request

            # Exact peer for audit — not the IPv6 /64 rate-limit bucket.
            client_ip = client_ip_exact_from_request(request)

            try:
                raw_request = request.body.decode("utf-8") if request.body else None
            except Exception:
                raw_request = None

            # redact_audit_body must not raise; still isolate so one bad body
            # cannot skip the entire audit insert.
            try:
                request_parameters = redact_audit_body(raw_request)
            except Exception:
                request_parameters = "[omitted: redact failed]"

            payload = {
                "IP": request.META.get("REMOTE_ADDR"),
                "clientIP": client_ip,
                "RequestDateTime": request_time.isoformat(),
                "Request": request.path,
                "RequestParameters": request_parameters,
                "ResponseDateTime": datetime.utcnow().isoformat(),
                "Response": response_body,
                "ResponseCode": str(status_code),
                "AccountID": request.META.get("HTTP_ACCOUNT_ID"),
                "Error": error,
            }

            headers = {
                "Content-Type": "application/json"
            }

            audit_log_url = f"{base_url}api/Evaa/CB_InsertLogRequestAudit"

            response = requests.post(
                audit_log_url,
                json=payload,
                headers=headers,
                timeout=30
            )

            print("Audit Log API called | Status:", response.status_code)

        except Exception as e:
            print("Audit log API failed:", type(e).__name__)
