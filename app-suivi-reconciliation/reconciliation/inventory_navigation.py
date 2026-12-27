"""Continue the original incomplete project queue after confirmation."""

from copy import copy
from urllib.parse import urlencode, urlsplit

from django.core import signing
from django.db.models import Q
from django.http import QueryDict
from django.shortcuts import redirect
from django.urls import resolve, reverse

from .journey import safe_return


def financial_navigation(return_url):
    """Expose les deux niveaux de retour existants sans perdre leurs paramètres."""
    result = {}
    current = safe_return(return_url)
    for _ in range(2):
        target = resolve(urlsplit(current).path)
        if target.url_name in ("accounting-list", "accounting-detail"):
            result["accounting_return_url"] = current
            break
        if target.url_name != "global-control-detail":
            break
        result["control_return_url"] = current
        nested = QueryDict(urlsplit(current).query).get("return", "")
        current = safe_return(nested)
    return result


def correction_redirect(request, *, cancelled=False):
    """PRG avec ancre explicite pour remplacer un ancien #correct ou #search."""
    query = request.GET.copy()
    query["outcome"] = "correction_cancelled" if cancelled else "corrected"
    query.pop("entries", None)
    return redirect(request.path + "?" + query.urlencode() + "#inventory-heading")


def confirmed_redirect(request, inventory):
    from .business import line_for
    from .review_views import validation_redirect
    return_url = safe_return(request.GET.get("return", ""))
    target = resolve(urlsplit(return_url).path)
    query = request.GET.copy()
    if target.url_name == "reviews":
        line = line_for(inventory)
        if line:
            continuation = validation_redirect(request, line)
            if inventory.data.get("bap_status") != "Envoyé SAGE":
                return continuation
            # Keep the existing signed list position while staying on Atlas detail.
            query["completed"] = QueryDict(urlsplit(continuation.url).query)["completed"]
    for name in ("workspace", "mode", "revise", "page", "entries"):
        query.pop(name, None)
    query["outcome"] = "validated"
    if target.url_name == "incomplete-project":
        query["completed_inventory"] = signing.dumps({
            "inventory": inventory.pk, "source": inventory.source_id, "return": return_url,
        }, salt="inventory-navigation")
    # An explicit fragment replaces #search inherited by browsers across a 302.
    fragment = "#inventory-heading" if inventory.data.get("bap_status") == "Envoyé SAGE" else ""
    return redirect(request.path + "?" + query.urlencode() + fragment)


def navigation_context(request, inventory, line):
    if not request.GET.get("return"):
        return {}
    return_url = safe_return(request.GET["return"])
    if line and request.GET.get("completed"):
        from .review_views import next_review_context
        return next_review_context(request, line, return_url)
    try:
        completed = signing.loads(request.GET.get("completed_inventory", ""), salt="inventory-navigation")
    except signing.BadSignature:
        return {}
    if completed["inventory"] != inventory.pk or completed["return"] != return_url:
        return {}
    target = resolve(urlsplit(return_url).path)
    if target.url_name != "incomplete-project" or target.kwargs["project_code"] != inventory.project_code:
        return {}
    origin = copy(request)
    origin.GET = QueryDict(urlsplit(return_url).query)
    from .incomplete_views import filtered_project_rows
    rows = filtered_project_rows(origin, inventory.campaign, inventory.project_code)[0]
    following = rows.filter(_incomplete_resolved=False).filter(
        Q(source_id__gt=completed["source"]) |
        Q(source_id=completed["source"], pk__gt=inventory.pk)
    ).order_by("source_id", "pk").first()
    return {"navigation_complete": True, "next_review_url":
        reverse("reconciliation:inventory-detail", args=[following.pk]) + "?" + urlencode({"return": return_url}) if following else ""}
