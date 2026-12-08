"""Recette humaine d'un groupe v3 : réservations, rollback, droits et rejeu."""

import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from reconciliation_contract import control_identity, entry_from_sage, snapshot

from accounts.models import User

from . import test_campaigns as fixtures
from .group_review import confirm_group, prepare_group
from .models import ControlContribution, LineReview, ReviewEvent
from .review import decide, is_current, signature
from .review_import import import_bundle


class GroupReviewTests(TestCase):
    setUp = fixtures.CampaignTests.setUp
    bundle = fixtures.CampaignTests.bundle

    def load(self, amounts=("50", "50"), labels=None, lot2=False, proof_amounts=None):
        sources = [
            fixtures.atlas(
                str(i),
                **{"Total charges projet (€)": value, "Code tiers SAGE": "T", "Devise": "EUR"},
            )
            for i, value in enumerate(amounts, 1)
        ]
        proofs = [
            {
                "Projet": "P",
                "Numéro pièce": "D",
                "Date comptable": "2026-01-01",
                "Journal": "ACH",
                "N° de ligne comptable": "1",
                "N° de ligne Analytique": str(i),
                "Code Tiers - Tiers doc Orig": "T",
                "Référence": "B",
                "Devise": "EUR",
                "Libellé pièce": labels[i - 1] if labels else "Mission",
                "Charges (Dépenses)": value,
            }
            for i, value in enumerate(proof_amounts or amounts, 1)
        ]
        entries = [entry_from_sage(raw) for raw in proofs]
        for raw, entry in zip(proofs, entries, strict=True):
            raw["entry_ref"] = entry["ref"]
        total = str(sum(map(Decimal, proof_amounts or amounts)))
        path = self.bundle(
            inventory=sources,
            proposals=[
                fixtures.proposal(
                    sources,
                    schema_version=3,
                    sage_total=total,
                    evidence=[{"id": "S", "rows": proofs}],
                )
            ],
        )
        records = [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()]
        records = [r for r in records if r.get("type") not in ("sage_inventory", "control", "odg_plan")]
        records[0].update(
            schema_version=3,
            controls_available=True,
            amount_field="total_sage_charges",
            sage_amount_currency="EUR",
            tolerance="0.01",
        )
        control = snapshot(
            control_identity(entries[0], sage=True), [], entries, amount_field="total_sage_charges"
        )
        records.insert(-1, {"type": "control", "data": control})
        records[-1].update(control_count=1, control_statuses={control["status"]: 1})
        if lot2:
            from reconciliation_contract.sage_inventory import (
                CAPABILITY,
                exclusion_policy,
                inventory_record,
            )

            from .test_sage_inventory import sign_records

            policy = exclusion_policy([])
            records[0].update(capabilities=[CAPABILITY], sage_exclusions=policy)
            start = next(i for i, record in enumerate(records) if record.get("type") == "proposal")
            records[start:start] = [
                {"type": "sage_inventory", "data": inventory_record(entry, policy)}
                for entry in entries
            ]
            sign_records(records)
        from .contract_fixtures import complete_sage_from_controls
        complete_sage_from_controls(records)
        path.write_text("\n".join(json.dumps(row) for row in records), encoding="utf-8")
        import_bundle(path)
        return LineReview.objects.select_related(
            "transaction__project", "group", "campaign"
        ).first()

    def proposal(self, line):
        proposal = prepare_group(line, self.user)
        return proposal, {
            str(row["line"].pk): row["refs"] for row in proposal["rows"] if not row["fixed"]
        }

    def test_prepare_no_writes_determinism_and_confirmation_replay(self):
        line = self.load()
        proposal, assignments = self.proposal(line)
        self.assertEqual(assignments, self.proposal(line)[1])
        self.assertEqual(len({ref for refs in assignments.values() for ref in refs}), 2)
        self.assertFalse(ReviewEvent.objects.exists())
        self.assertFalse(ControlContribution.objects.exists())
        result = confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments)
        self.assertEqual(result, (2, Decimal("100")))
        self.assertTrue(
            all(
                is_current(item)
                for item in LineReview.objects.select_related("transaction__project", "group")
            )
        )
        self.assertEqual(
            confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments),
            result,
        )
        self.assertEqual(ReviewEvent.objects.count(), 2)
        self.assertEqual(ControlContribution.objects.count(), 2)

    def test_preparation_queries_are_bounded_for_large_group(self):
        line = self.load(amounts=("50",) * 120)
        with CaptureQueriesContext(connection) as queries:
            proposal, assignments = self.proposal(line)
        self.assertEqual(proposal["pending"], 120)
        self.assertEqual(len({ref for refs in assignments.values() for ref in refs}), 120)
        self.assertLessEqual(len(queries), 14)

    def test_mid_decision_failure_rolls_back_everything(self):
        line = self.load()
        proposal, assignments = self.proposal(line)
        calls = 0

        def fail_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ValidationError("Échec simulé")
            return decide(*args, **kwargs)

        with (
            patch("reconciliation.group_review.decide", side_effect=fail_second),
            self.assertRaises(ValidationError),
        ):
            confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments)
        self.assertFalse(LineReview.objects.exclude(version=0).exists())
        self.assertFalse(ControlContribution.objects.exists())
        self.assertFalse(ReviewEvent.objects.exists())

    def test_equal_amount_non_equivalent_is_not_assigned(self):
        line = self.load(labels=["Achat", "Voyage"])
        self.assertTrue(all(not row["refs"] for row in prepare_group(line, self.user)["rows"]))

    def test_stale_proposal_rejected_without_writes(self):
        line = self.load()
        proposal, assignments = self.proposal(line)
        line.transaction.atlas_label = "Modification"
        line.transaction.save()
        with self.assertRaisesMessage(ValidationError, "changé"):
            confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments)
        self.assertFalse(ReviewEvent.objects.exists())

    def test_duplicate_reference_and_foreign_user_rejected(self):
        line = self.load()
        proposal, assignments = self.proposal(line)
        refs = next(iter(assignments.values()))
        invalid = {key: refs for key in assignments}
        with self.assertRaises(ValidationError):
            confirm_group(line.pk, self.user, token=proposal["token"], assignments=invalid)
        outsider = User.objects.create_user("outsider")
        with self.assertRaises(PermissionDenied):
            confirm_group(line.pk, outsider, token=proposal["token"], assignments=assignments)
        self.assertFalse(ReviewEvent.objects.exists())

    def test_partial_group_keeps_first_decision_and_finishes_remaining(self):
        line = self.load()
        proposal, assignments = self.proposal(line)
        first = proposal["rows"][0]["line"]
        entry = proposal["entries"][0]
        values = {
            name: {"mode": "SET", "value": value}
            for name, value in {
                "amount": "50",
                "status": "Comptabilisé",
                "document": "D",
                "date": "2026-01-01",
            }.items()
        }
        decide(
            first.pk,
            self.user,
            state="VALIDATED",
            values=values,
            comment="Individuel",
            expected_version=first.version,
            expected_group_version=first.group.version,
            expected_source=signature(first),
            manual_refs=[entry["ref"]],
            manual_confirm=True,
            acknowledge=True,
        )
        line.refresh_from_db()
        proposal, assignments = self.proposal(line)
        self.assertEqual(proposal["pending"], 1)
        self.assertEqual(
            confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments)[0],
            1,
        )
        first.refresh_from_db()
        self.assertEqual((first.version, first.comment), (1, "Individuel"))

    def test_detail_and_error_preserve_selections(self):
        line = self.load()
        url = reverse("reconciliation:review-detail", args=[line.pk])
        response = self.client.get(url)
        self.assertContains(response, "Proposition d'affectation du groupe")
        proposal, assignments = self.proposal(line)
        data = {
            "action": "COLLECTIVE",
            "collective_token": proposal["token"],
            "collective_comment": "Mes choix",
        }
        for key, refs in assignments.items():
            data["group_refs_" + key] = refs
        data["collective_token"] = "invalid"
        response = self.client.post(url, data)
        self.assertContains(response, "Proposition invalide")
        self.assertContains(response, "Mes choix")
        self.assertEqual(
            response.context["collective"]["rows"][0]["refs"], next(iter(assignments.values()))
        )

    def test_http_success_updates_all_rows(self):
        line = self.load()
        proposal, assignments = self.proposal(line)
        data = {"action": "COLLECTIVE", "collective_token": proposal["token"]}
        data.update({"group_refs_" + key: refs for key, refs in assignments.items()})
        response = self.client.post(
            reverse("reconciliation:review-detail", args=[line.pk]), data, follow=True
        )
        self.assertContains(response, "Rapprochement collectif validé")
        self.assertEqual(LineReview.objects.filter(state="VALIDATED").count(), 2)

    def test_financial_controls_recalculated_once_and_individual_revision(self):
        from .business import recalculate
        from .revision import reopen_review

        line = self.load(lot2=True)
        proposal, assignments = self.proposal(line)
        with patch("reconciliation.business.recalculate", wraps=recalculate) as recalc:
            confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments)
        self.assertEqual(recalc.call_count, 1)
        control = line.campaign.global_controls.get()
        self.assertEqual(
            Decimal((control.current_data or control.data)["confirmed_sent_total"]), Decimal("100")
        )
        line.refresh_from_db()
        line.group.refresh_from_db()
        reopen_review(
            line.pk,
            self.user,
            version=line.version,
            group_version=line.group.version,
            source=signature(line),
            comment="Revoir cette ligne",
        )
        self.assertEqual(LineReview.objects.filter(state="VALIDATED").count(), 1)
        self.assertEqual(ControlContribution.objects.count(), 1)
        line.refresh_from_db()
        self.assertEqual(prepare_group(line, self.user)["pending"], 1)
        with self.assertRaises(ValidationError):
            confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments)

    def test_new_campaign_carries_individual_decisions(self):
        line = self.load()
        proposal, assignments = self.proposal(line)
        confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments)
        line = self.load()
        self.assertEqual(prepare_group(line, self.user)["pending"], 0)
        self.assertEqual(ReviewEvent.objects.count(), 4)  # Deux décisions et leurs deux reports audités.

    def test_signed_negative_amounts(self):
        line = self.load(amounts=("-50", "-50"))
        proposal, assignments = self.proposal(line)
        self.assertEqual(
            confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments),
            (2, Decimal("-100")),
        )

    def test_mixed_signs_do_not_bypass_financial_controls(self):
        line = self.load(amounts=("50", "-50"))
        proposal, assignments = self.proposal(line)
        with self.assertRaises(ValidationError):
            confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments)
        self.assertFalse(ReviewEvent.objects.exists())

    def test_multiple_sage_entries_per_atlas_line(self):
        line = self.load(amounts=("100", "50"), proof_amounts=("50", "50", "50"))
        proposal, _ = self.proposal(line)
        entries = [entry["ref"] for entry in proposal["entries"]]
        assignments = {
            str(proposal["rows"][0]["line"].pk): entries[:2],
            str(proposal["rows"][1]["line"].pk): entries[2:],
        }
        self.assertEqual(
            confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments),
            (2, Decimal("150")),
        )
        self.assertEqual(
            sorted(len(row.entries) for row in ControlContribution.objects.all()), [1, 2]
        )

    def test_retained_correction_and_final_recalculation_rollback(self):
        from .business import correct_inventory

        line = self.load(amounts=("60", "50"), proof_amounts=("50", "50"), lot2=True)
        inventory = line.campaign.inventory.get(source_id="1")
        proposal, _ = self.proposal(line)
        correct_inventory(
            inventory.pk,
            self.user,
            reason="AMOUNT",
            amount="50",
            comment="Montant corrigé",
            expected_version=inventory.business_version,
        )
        line.refresh_from_db()
        proposal, assignments = self.proposal(line)
        self.assertEqual(proposal["rows"][0]["amount"], Decimal("50"))
        before = ReviewEvent.objects.count()
        with patch(
            "reconciliation.business.recalculate",
            side_effect=ValidationError("Recalcul indisponible"),
        ):
            with self.assertRaises(ValidationError):
                confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments)
        self.assertFalse(ControlContribution.objects.exists())
        self.assertEqual(ReviewEvent.objects.count(), before)


@skipUnless(connection.vendor == "postgresql", "Verrous réels PostgreSQL requis")
class ConcurrentGroupReviewTests(TransactionTestCase):
    setUp = fixtures.CampaignTests.setUp
    bundle = fixtures.CampaignTests.bundle
    load = GroupReviewTests.load
    proposal = GroupReviewTests.proposal

    def race(self, *, same_request):
        line = self.load()
        proposal, assignments = self.proposal(line)
        reversed_assignments = dict(
            zip(assignments, reversed(list(assignments.values())), strict=True)
        )
        barrier = Barrier(2)

        def attempt(values):
            connections.close_all()
            try:
                actor = User.objects.get(pk=self.user.pk)
                barrier.wait(timeout=10)
                try:
                    confirm_group(line.pk, actor, token=proposal["token"], assignments=values)
                    return "OK"
                except ValidationError:
                    return "STALE"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(
                executor.map(
                    attempt, [assignments, assignments if same_request else reversed_assignments]
                )
            )
        self.assertCountEqual(results, ["OK", "OK"] if same_request else ["OK", "STALE"])
        self.assertEqual(ReviewEvent.objects.count(), 2)
        self.assertEqual(ControlContribution.objects.count(), 2)

    def test_double_submit_is_idempotent(self):
        self.race(same_request=True)

    def test_concurrent_different_allocations_cannot_overwrite(self):
        self.race(same_request=False)
