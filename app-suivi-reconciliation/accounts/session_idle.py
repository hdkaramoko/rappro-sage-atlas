"""Classify real navigation and expose server-controlled session status to tabs."""

from django.conf import settings
from django.contrib.auth import logout
from django.http import JsonResponse
from django.urls import Resolver404, resolve, reverse
from django.utils import timezone
from django.utils.crypto import salted_hmac


def session_scope(request):
    """Public correlation identifier, never the session cookie or a credential."""
    return salted_hmac("atlas-session-tabs", request.session.session_key or "").hexdigest()


def user_navigation(request):
    try:
        name = resolve(request.path_info).view_name
    except Resolver404:
        return False
    if name.startswith("session-") or name in {"login", "logout", "maintenance-liveness"}:
        return False
    if request.GET.get("_session_poll") == "1" or request.headers.get("X-Session-Automatic") == "1":
        return False
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return False
    # Fetches, preload and other automatic requests aren't document navigation.
    destination = request.headers.get("Sec-Fetch-Dest")
    if request.method in {"GET", "HEAD"}:
        return request.method == "GET" and destination in (None, "document")
    return request.method in {"POST", "PUT", "PATCH", "DELETE"}


class IdleSessionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(request, "maintenance_stateless", False):
            return self.get_response(request)
        authenticated = request.user.is_authenticated
        initial_key = request.session.session_key
        response = self.get_response(request)
        if (authenticated and request.user.is_authenticated and initial_key == request.session.session_key
                and response.status_code < 400 and user_navigation(request)):
            if not request.session.touch():
                logout(request)
                # The request finished after a concurrent logout/expiry. No revival.
        return response


def session_context(request):
    if not request.user.is_authenticated:
        return {}
    return {"idle_session_config": {
        "statusUrl": reverse("session-status"), "renewUrl": reverse("session-renew"),
        "logoutUrl": reverse("session-logout"), "loginUrl": reverse("login"),
        "scope": session_scope(request),
        "warningSeconds": min(settings.SESSION_IDLE_WARNING_SECONDS, settings.SESSION_IDLE_TIMEOUT_SECONDS),
        "channel": "atlas-idle:" + settings.SESSION_COOKIE_NAME + ":" + settings.SESSION_COOKIE_PATH,
    }}


def session_payload(request):
    if not request.user.is_authenticated:
        return JsonResponse({"authenticated": False}, status=401)
    expected = request.headers.get("X-Session-Scope")
    if expected and expected != session_scope(request):
        return JsonResponse({"authenticated": True, "changed": True}, status=409)
    deadline = request.session.idle_expires_at
    if deadline is None:
        return JsonResponse({"authenticated": False}, status=401)
    from django.middleware.csrf import get_token
    return JsonResponse({"authenticated": True, "scope": session_scope(request),
        "expiresAt": deadline.timestamp(), "serverTime": timezone.now().timestamp(),
        "csrfToken": get_token(request)})
