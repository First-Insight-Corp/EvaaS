from django.utils.deprecation import MiddlewareMixin
from importlib import import_module
from django.conf import settings

# class HeaderOrParamSessionMiddleware(MiddlewareMixin):
#     def process_request(self, request):
#         engine = import_module(settings.SESSION_ENGINE)
#         session_key = (
#             request.headers.get("X-Session-ID") or
#             request.GET.get("session_id") or
#             request.COOKIES.get(settings.SESSION_COOKIE_NAME)
#         )
#         request.session = engine.SessionStore(session_key)

#     def process_response(self, request, response):
#         try:
#             if request.session.modified:
#                 request.session.save()
#             response["X-Session-ID"] = request.session.session_key
#         except Exception:
#             pass
#         return response


class HeaderOrParamSessionMiddleware(MiddlewareMixin):
    def process_request(self, request):
        engine = import_module(settings.SESSION_ENGINE)
        session_key = (
            request.headers.get("X-Session-ID") or
            request.GET.get("session_id") or
            request.COOKIES.get(settings.SESSION_COOKIE_NAME)
        )

        if session_key:
            request.session = engine.SessionStore(session_key)
        else:
            # Create a new empty session if not present
            request.session = engine.SessionStore()  # This avoids None assignment

    def process_response(self, request, response):
        try:
            if hasattr(request, 'session') and request.session.modified:
                request.session.save()
            if hasattr(request, 'session'):
                response["X-Session-ID"] = request.session.session_key
        except Exception:
            pass
        return response
