"""Réponses explicites aux demandes d'inventaire intégral devenu indisponible."""

from django.http import HttpResponse
from django.urls import reverse
from django.utils.html import format_html


def unavailable(campaign, *, status=410):
    return HttpResponse(
        format_html(
            "<p>Cette campagne est en réduction ou réduite. "
            "Son inventaire intégral est indisponible. "
            "Les données conservées ne constituent pas un inventaire complet.</p>"
            '<p><a href="{}">Consulter les décisions et historiques autorisés</a></p>',
            reverse("reconciliation:campaign", args=[campaign.pk]),
        ),
        status=status,
    )


def removed_inventory_response(user, pk):
    from .campaign_views import projects_for
    from .models import CampaignReduction

    rows = CampaignReduction.objects.filter(
        plan__exact_deletion_scope__contains=[
            {"table": "reconciliation_campaigninventory", "identities": [{"pk": pk}]}
        ]
    ).select_related("campaign")
    for operation in rows:
        for scope in operation.plan["exact_deletion_scope"]:
            if scope["table"] == "reconciliation_campaigninventory":
                for identity in scope["identities"]:
                    if (
                        identity["pk"] == pk
                        and projects_for(user).filter(code=identity["project_code"]).exists()
                    ):
                        return unavailable(operation.campaign)
    return None
