"""Conservation des filtres des décisions manuelles et automatiques antérieures."""

from django.db.models import Q
from django.test import TestCase

from projects.models import Project
from .intercampaign import _prior_review_candidates
from .models import Campaign, CampaignGroup, CampaignInventory, CampaignReview, LineReview, ReconciliationTransaction, ReviewGroup


class PriorReviewSelectionTests(TestCase):
    def test_manual_automatic_missing_null_absent_and_foreign_inventory(self):
        previous = Campaign.objects.create(name="Précédente", scope="test")
        current = Campaign.objects.create(name="Courante", scope="test", previous=previous)
        other = Campaign.objects.create(name="Autre", scope="test")
        project = Project.objects.create(code="P", label="P")
        group = ReviewGroup.objects.create(project=project, key="prior-group", rule="MATCH_AMOUNT", match_status="MATCHED")
        frozen_group = CampaignGroup.objects.create(campaign=previous, key="prior-group", data={})
        cases = [
            ("manual-missing", "VALIDATED", "MANUAL", None, True, current, True),
            ("manual-sent", "VALIDATED", "MANUAL", "Envoyé SAGE", True, current, True),
            ("auto-sent", "VALIDATED", "AUTO", "Envoyé SAGE", True, current, False),
            ("auto-accounted", "VALIDATED", "AUTO", "Comptabilisé", True, current, True),
            ("auto-other", "VALIDATED", "AUTO", "Autre", True, current, True),
            ("auto-absent", "VALIDATED", "AUTO", "Comptabilisé", False, current, False),
            ("auto-foreign", "VALIDATED", "AUTO", "Comptabilisé", True, other, False),
            ("manual-rejected", "REJECTED", "MANUAL", "Comptabilisé", True, current, False),
            ("auto-null", "VALIDATED", "AUTO", None, True, current, True),
        ]
        snapshots, expected = [], []
        for key, state, origin, status, present, campaign, selected in cases:
            row = ReconciliationTransaction.objects.create(project=project, business_key=key, reference=key, label=key)
            line = LineReview.objects.create(transaction=row, group=group, campaign=previous)
            snapshots.append(CampaignReview(campaign=previous, line=line, group=frozen_group,
                project=project, decision={"state": state, "validation_source": origin}, fingerprint=key))
            if key != "manual-missing":
                CampaignInventory.objects.create(campaign=campaign, business_key=key, source_id=key,
                    project_code="P", fiscal_year=2026, present=present, data={"bap_status": status})
            if selected:
                expected.append(key)
        CampaignReview.objects.bulk_create(snapshots)
        inventory = current.inventory.filter(present=True).exclude(data__bap_status="Envoyé SAGE")
        original = previous.reviews.filter(decision__state="VALIDATED").filter(
            Q(decision__validation_source="MANUAL") | Q(
                line__transaction__business_key__in=inventory.values("business_key")))
        result = sorted(_prior_review_candidates(current).values_list("line__transaction__business_key", flat=True))
        self.assertEqual(result, sorted(expected))
        self.assertEqual(result, sorted(original.values_list("line__transaction__business_key", flat=True)))
