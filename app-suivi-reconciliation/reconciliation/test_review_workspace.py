"""Contrat de présentation : édition protégée et GET sans mutation."""

from decimal import Decimal
from html.parser import HTMLParser

from django.test import TestCase
from django.urls import reverse

from . import test_campaigns as fixtures
from . import test_group_review as group_fixtures
from .models import AtlasAdjustment, ControlContribution, LineReview, ReviewEvent


class SimulationInputs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inputs = []

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if tag == "input" and "data-atlas-proposed" in data:
            self.inputs.append(data)


class ReviewWorkspaceTests(TestCase):
    setUp = fixtures.CampaignTests.setUp
    bundle = fixtures.CampaignTests.bundle
    load = group_fixtures.GroupReviewTests.load
    proposal = group_fixtures.GroupReviewTests.proposal

    def detail(self, line):
        return self.client.get(reverse("reconciliation:review-detail", args=[line.pk]))

    def test_group_workspace_and_simulations_are_read_only(self):
        line = self.load()
        response = self.detail(line)
        self.assertEqual(response.context["workspace"]["default_mode"], "group")
        self.assertContains(response, 'role="tablist"')
        self.assertContains(response, 'data-decision-panel="individual" hidden')
        self.assertContains(response, "Synthèse du groupe")
        self.assertNotContains(response, 'id="group-search"')
        self.assertNotContains(response, "Ctrl/Cmd")
        self.assertNotContains(response, "data-group-clear")
        inputs = SimulationInputs()
        inputs.feed(response.content.decode())
        self.assertEqual(len(inputs.inputs), 3)
        self.assertTrue(all(field.get("name", "").startswith(("atlas_proposed", "group_atlas_")) for field in inputs.inputs))
        self.assertTrue(all("disabled" in field for field in inputs.inputs))
        self.assertFalse(ReviewEvent.objects.exists())
        self.assertFalse(ControlContribution.objects.exists())
        self.assertFalse(AtlasAdjustment.objects.exists())

    def test_isolated_line_has_only_individual_mode(self):
        response = self.detail(self.load(amounts=("50",)))
        self.assertEqual(response.context["workspace"]["default_mode"], "individual")
        self.assertNotContains(response, 'role="tablist"')
        self.assertNotContains(response, 'id="group-review-form"')
        self.assertContains(response, 'id="individual-atlas-proposed"')

    def test_ineligible_group_defaults_to_individual(self):
        line = self.load()
        line.group.match_status = "AMBIGUOUS"
        line.group.save()
        response = self.detail(line)
        self.assertEqual(response.context["workspace"]["default_mode"], "individual")
        self.assertContains(response, "Validation collective indisponible")
        self.assertNotContains(response, 'id="group-review-form"')

    def test_existing_retained_amount_initializes_both_simulations(self):
        from .business import correct_inventory

        line = self.load(amounts=("60", "50"), proof_amounts=("50", "50"), lot2=True)
        inventory = line.campaign.inventory.get(source_id="1")
        correct_inventory(
            inventory.pk,
            self.user,
            reason="AMOUNT",
            amount="50",
            comment="Correction existante",
            expected_version=inventory.business_version,
        )
        response = self.detail(line)
        individual = response.context["workspace"]["individual"]
        self.assertEqual(
            (individual["initial"], individual["current"]), (Decimal("60"), Decimal("50"))
        )
        self.assertEqual(response.context["collective"]["rows"][0]["display"], individual)
        self.assertEqual(response.context["workspace"]["initial_total"], Decimal("110"))
        self.assertEqual(response.context["workspace"]["current_total"], Decimal("100"))

    def test_validated_lines_cannot_simulate_new_corrections(self):
        from .group_review import confirm_group

        line = self.load()
        proposal, assignments = self.proposal(line)
        confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments)
        response = self.detail(line)
        self.assertFalse(response.context["workspace"]["individual"]["editable"])
        self.assertNotContains(response, "data-atlas-proposed")
        self.assertContains(response, "Réviser le rapprochement")

    def test_partial_group_keeps_validated_rows_protected(self):
        line = self.load()
        first = self.detail(line).context["collective"]["rows"][0]["line"]
        from .multiple_review import candidates_for
        from .review import decide, signature

        decide(
            first.pk,
            self.user,
            state="VALIDATED",
            values={
                key: {"mode": "SET", "value": value}
                for key, value in {
                    "status": "Comptabilisé",
                    "amount": "50",
                    "document": "D",
                    "date": "2026-01-01",
                }.items()
            },
            comment="Validation individuelle",
            expected_version=first.version,
            expected_group_version=first.group.version,
            expected_source=signature(first),
            manual_refs=[next(iter(candidates_for(first)))],
            manual_confirm=True,
            acknowledge=True,
        )
        response = self.detail(first)
        self.assertEqual(response.context["collective"]["pending"], 1)
        self.assertEqual(response.context["workspace"]["validated"], 1)
        parser = SimulationInputs()
        parser.feed(response.content.decode())
        self.assertEqual(len(parser.inputs), 1)

    def test_unrecognized_simulation_fields_do_not_change_real_amounts(self):
        line = self.load()
        proposal, assignments = self.proposal(line)
        data = {
            "action": "COLLECTIVE",
            "collective_token": proposal["token"],
            "atlas_proposed": "999999",
            "proposed_amount": "999999",
        }
        data.update({"group_refs_" + key: refs for key, refs in assignments.items()})
        response = self.client.post(reverse("reconciliation:review-detail", args=[line.pk]), data)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertEqual(
            sum(ControlContribution.objects.values_list("amount", flat=True)), Decimal("100")
        )
        self.assertEqual(
            set(LineReview.objects.values_list("transaction__total_project_charges", flat=True)),
            {Decimal("50")},
        )

    def test_individual_error_keeps_individual_mode(self):
        line = self.load()
        response = self.client.post(
            reverse("reconciliation:review-detail", args=[line.pk]),
            {"action": "VALIDATED", "comment": "Mon commentaire"},
        )
        self.assertEqual(response.context["workspace"]["default_mode"], "individual")
        self.assertContains(response, "Mon commentaire")
        self.assertFalse(ReviewEvent.objects.exists())
