"""Small same-origin session endpoints; renewal/logout retain Django CSRF checks."""

from django.contrib.auth import logout
from django.contrib.auth.forms import AuthenticationForm
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import render
from django.views.csrf import csrf_failure as django_csrf_failure
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from .session_idle import session_payload


@never_cache
@require_GET
def status(request):
    return session_payload(request)


@never_cache
@csrf_protect
@require_POST
def renew(request):
    response = session_payload(request)
    if response.status_code != 200:
        return response
    if not request.session.touch():
        logout(request)
        return JsonResponse({"authenticated": False}, status=401)
    return session_payload(request)


@never_cache
@csrf_protect
@require_POST
def sign_out(request):
    response = session_payload(request)
    if response.status_code == 409:
        return response
    logout(request)
    return JsonResponse({"authenticated": False})


@never_cache
@require_GET
def login_state(request):
    """Refresh a stale login form's token without submitting credentials again."""
    return JsonResponse({"authenticated": request.user.is_authenticated, "csrfToken": get_token(request)})


@never_cache
def csrf_failure(request, reason=""):
    match = getattr(request, "resolver_match", None)
    token_failure = reason.startswith("CSRF token") or reason == "CSRF cookie not set."
    if match and match.view_name == "login" and token_failure:
        # Reject the original request. Never replay a password or bypass CSRF.
        return render(request, "registration/login.html", {
            "form": AuthenticationForm(request), "csrf_stale": True,
            "next": request.POST.get("next", ""),
        }, status=403)
    return django_csrf_failure(request, reason=reason)
