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
        self._csp = "frame-ancestors " + " ".join(ancestors)

    def __call__(self, request):
        response = self.get_response(request)
        # Prefer CSP for framing control; do not overwrite a stricter policy if set.
        existing = response.get("Content-Security-Policy", "")
        if "frame-ancestors" not in existing:
            response["Content-Security-Policy"] = (
                f"{existing}; {self._csp}".strip("; ") if existing else self._csp
            )
        return response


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
            from chat_bot.Helper.chat_limits import client_ip_from_request

            # Same trusted-proxy rules as rate limits — never take raw XFF alone.
            client_ip = client_ip_from_request(request)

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
