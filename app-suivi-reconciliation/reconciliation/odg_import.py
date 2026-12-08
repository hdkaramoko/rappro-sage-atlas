"""Lecture et contrôle des plans initiaux ; aucune décision métier ici."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from reconciliation_contract import digest
from reconciliation_contract.odg import identifier
from reconciliation_contract.odg_plan import validate_plan

from .models import CampaignOdgPlan


def insert_plan(campaign, data, *, prepared=False):
    try:
        if (not isinstance(data, dict) or not isinstance(data.get("project_code"), str)
                or not data["project_code"] or len(data["project_code"]) > 100
                or data.get("signature") != digest({k: v for k, v in data.items() if k != "signature"})):
            raise ValueError("Structure ou signature du plan ODG invalide")
        if prepared:
            if campaign.odg_plans.get(project_code=data["project_code"]).data != data:
                raise ValueError("Plan ODG différent du staging")
        else:
            with transaction.atomic():
                CampaignOdgPlan.objects.create(campaign=campaign, project_code=data["project_code"], data=data)
    except (ValueError, IntegrityError, CampaignOdgPlan.DoesNotExist) as exc:
        raise ValidationError(f"Plan ODG invalide ou répété : {exc}") from exc


def validate_campaign_plans(campaign, *, progress=None):
    population = campaign.inventory.filter(present=True, data__bap_status="Comptabilisé",
                                           data__sage_document_number__startswith="ODG")
    projects = set(population.values_list("project_code", flat=True).distinct())
    if projects != set(campaign.odg_plans.values_list("project_code", flat=True)):
        raise ValidationError("Plans ODG manquants ou projets supplémentaires")
    codes = sorted({identifier(p) for p in population.values_list("data__sage_third_party_code", flat=True) if identifier(p)})
    if progress:
        progress("Validation des plans ODG", 0)
    for number, plan in enumerate(campaign.odg_plans.order_by("project_code").iterator(chunk_size=25), 1):
        atlas = list(campaign.inventory.filter(present=True, project_code=plan.project_code).values_list("data", flat=True))
        sage = list(campaign.sage_inventory.filter(project_code=plan.project_code).values_list("data", flat=True))
        try:
            validate_plan(plan.data, atlas, sage, codes, enabled=campaign.metadata["amount_field"] == "total_sage_charges")
        except (ValueError, KeyError, TypeError) as exc:
            raise ValidationError(f"Plan ODG du projet {plan.project_code} : {exc}") from exc
        if progress and (number % 25 == 0 or number == len(projects)):
            progress("Plans ODG contrôlés", number)
