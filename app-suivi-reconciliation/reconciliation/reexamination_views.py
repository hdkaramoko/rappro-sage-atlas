"""File de réexamen commune, incluant les lignes devenues Comptabilisé."""

from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render

from .campaign_views import inventory_for
from .models import Campaign, CampaignReview
from .organization_cascade import cascade_filters
from .reexamination import pending_inventory, unresolved_events


def reexamination_list(request):
    campaign = Campaign.objects.filter(is_current=True).first()
    rows = pending_inventory(inventory_for(request.user).filter(campaign=campaign, present=True))
    codes = list(rows.order_by("project_code").values_list("project_code", flat=True).distinct())
    rows, menus, context = cascade_filters(rows, campaign, request, codes)
    rules = [v for v in request.GET.getlist("rule") if v]
    origins = [v for v in request.GET.getlist("validation_source") if v in ("MANUAL", "AUTO")]
    if rules or origins:
        reviews = CampaignReview.objects.filter(campaign=campaign)
        if rules:
            reviews = reviews.filter(
                group__data__rule__in=["UNMATCHED" if r == "__NO_MATCH__" else r for r in rules]
            )
        if origins:
            reviews = reviews.filter(decision__validation_source__in=origins)
        rows = rows.filter(business_key__in=reviews.values("line__transaction__business_key"))
    query = request.GET.get("q", "").strip()
    if query:
        rows = rows.filter(
            Q(source_id__icontains=query)
            | Q(project_code__icontains=query)
            | Q(data__atlas_label__icontains=query)
            | Q(data__sage_third_party_code__icontains=query)
        )
    # Compatibilité avec les filtres courants ; le filtre s'applique avant pagination.
    if request.GET.get("source_status"):
        rows = rows.filter(data__bap_status=request.GET["source_status"])
    size = (
        int(request.GET.get("page_size", "50"))
        if request.GET.get("page_size", "50") in ("25", "50", "100")
        else 50
    )
    page = Paginator(rows.order_by("project_code", "source_id", "pk"), size).get_page(
        request.GET.get("page")
    )
    events = {
        e.inventory_id: e
        for e in unresolved_events()
        .filter(inventory_id__in=[row.pk for row in page])
        .order_by("pk")
    }
    review_ids = dict(
        CampaignReview.objects.filter(
            campaign=campaign,
            line__transaction__business_key__in=[row.business_key for row in page],
        ).values_list("line__transaction__business_key", "line_id")
    )
    for row in page:
        row.reexamination = events.get(row.pk)
        row.current_review_id = review_ids.get(row.business_key)
    return render(
        request,
        "reconciliation/reexaminations.html",
        {
            **context,
            "campaign": campaign,
            "page": page,
            "filter_menus": menus,
            "search": query,
            "page_range": page.paginator.get_elided_page_range(page.number),
        },
    )
