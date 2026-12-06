"""Correction et validation : garanties de l'opération complète."""

import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from threading import Barrier, Event
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import connection, connections, transaction
from django.test import TestCase, TransactionTestCase

from accounts.models import User

from . import business
from . import test_group_review as fixtures
from .group_review import prepare_group
from .models import AtlasAdjustment, CampaignAction, ControlContribution, LineReview, ReviewEvent
from .review import signature
from .review_operation import confirm_group_corrections, confirm_individual
from .revision import reopen_review


class ReviewOperationTests(TestCase):
    setUp = fixtures.GroupReviewTests.setUp
    bundle = fixtures.GroupReviewTests.bundle
    load = fixtures.GroupReviewTests.load

    def request(self, line, amounts):
        proposal = prepare_group(line, self.user)
        pending = [row for row in proposal["rows"] if not row["fixed"]]
        entries = proposal["entries"]
        return dict(
            token=proposal["token"],
            request_id=uuid4(),
            assignments={
                str(row["line"].pk): [entry["ref"]]
                for row, entry in zip(pending, entries, strict=True)
            },
            proposed_amounts={
                str(row["line"].pk): amount for row, amount in zip(pending, amounts, strict=True)
            },
            justification="Pièces vérifiées",
        )

    def individual_request(self, line, target):
        from .multiple_review import candidates_for

        entry = next(iter(candidates_for(line)))
        inventory = line.campaign.inventory.get(business_key=line.transaction.business_key)
        return dict(
            proposed_amount=target,
            justification="Pièce vérifiée",
            request_id=uuid4(),
            inventory_version=inventory.business_version,
            expected_version=line.version,
            expected_group_version=line.group.version,
            expected_source=signature(line),
            state="VALIDATED",
            acknowledge=True,
            manual_confirm=True,
            manual_refs=[entry],
            comment="",
            values={
                key: {"mode": "SET", "value": value}
                for key, value in dict(
                    status="Comptabilisé", amount=target, document="D", date="2026-01-01"
                ).items()
            },
        )

    def test_individual_persistence_replay_and_revision_source(self):
        line = self.load(amounts=("2200",), proof_amounts=("2000",), lot2=True)
        request = self.individual_request(line, "2000")
        result = confirm_individual(line.pk, self.user, **request)
        self.assertEqual(AtlasAdjustment.objects.get().amount, Decimal("2000"))
        self.assertEqual(ControlContribution.objects.get().amount, Decimal("2000"))
        self.assertEqual(
            Decimal(line.campaign.inventory.get().data["total_project_charges"]), Decimal("2200")
        )
        control = line.campaign.global_controls.get()
        self.assertEqual(Decimal(control.current_data["confirmed_sent_total"]), Decimal("2000"))
        self.assertEqual(Decimal(control.current_data["gap"]), Decimal(0))
        project = line.campaign.accounting_projects.get(project_code="P")
        self.assertEqual(
            (project.atlas, project.sage, project.gap),
            (Decimal("2000"), Decimal("2000"), Decimal(0)),
        )
        counts = CampaignAction.objects.count(), ReviewEvent.objects.count()
        confirm_individual(line.pk, self.user, **request)
        self.assertEqual(counts, (CampaignAction.objects.count(), ReviewEvent.objects.count()))
        with self.assertRaises(ValidationError):
            confirm_individual(line.pk, self.user, **{**request, "justification": "Autre motif"})
        reopened = reopen_review(
            result.pk,
            self.user,
            version=result.version,
            group_version=result.group.version,
            source=signature(result),
            comment="Reprise",
            correction_action="SOURCE",
        )
        self.assertEqual(reopened.state, "DRAFT")
        self.assertFalse(AtlasAdjustment.objects.get().active)
        self.assertFalse(ControlContribution.objects.exists())
        project.refresh_from_db()
        self.assertEqual(Decimal(project.data["totals"]["confirmed"]), Decimal(0))
        with self.assertRaises(ValidationError):
            confirm_individual(line.pk, self.user, **request)

    def test_group_compensated_corrections_one_recalculation_and_replay(self):
        line = self.load(amounts=("26161", "140"), proof_amounts=("25461", "840"), lot2=True)
        request = self.request(line, ["25461", "840"])
        with patch.object(business, "recalculate", wraps=business.recalculate) as recalculate:
            self.assertEqual(
                confirm_group_corrections(line.pk, self.user, **request), (2, Decimal("26301"))
            )
        self.assertEqual(recalculate.call_count, 1)
        self.assertEqual(
            set(AtlasAdjustment.objects.values_list("amount", flat=True)),
            {Decimal("25461"), Decimal("840")},
        )
        self.assertEqual(LineReview.objects.filter(state="VALIDATED").count(), 2)
        counts = CampaignAction.objects.count(), ReviewEvent.objects.count()
        confirm_group_corrections(line.pk, self.user, **request)
        self.assertEqual(counts, (CampaignAction.objects.count(), ReviewEvent.objects.count()))
        first = LineReview.objects.select_related("group", "transaction__project", "campaign").get(
            pk=line.pk
        )
        other = LineReview.objects.exclude(pk=first.pk).values().get()
        reopen_review(
            first.pk,
            self.user,
            version=first.version,
            group_version=first.group.version,
            source=signature(first),
            comment="Revoir cette ligne",
        )
        self.assertEqual(LineReview.objects.exclude(pk=first.pk).values().get(), other)
        self.assertTrue(
            AtlasAdjustment.objects.get(
                inventory__business_key=first.transaction.business_key
            ).active
        )
        with self.assertRaises(ValidationError):
            confirm_group_corrections(line.pk, self.user, **request)

        first.refresh_from_db()
        first.group.refresh_from_db()
        remaining = self.request(first, ["25461"])
        with self.assertRaises(ValidationError):
            confirm_group_corrections(
                first.pk,
                self.user,
                **{
                    **remaining,
                    "proposed_amounts": {**remaining["proposed_amounts"], str(other["id"]): "999"},
                },
            )
        remaining["justification"] = ""
        self.assertEqual(confirm_group_corrections(first.pk, self.user, **remaining)[0], 1)
        self.assertEqual(LineReview.objects.exclude(pk=first.pk).values().get(), other)

    def test_group_http_error_preserves_input_then_persists_changed_total(self):
        from django.urls import reverse

        line = self.load(amounts=("5200", "5000"), proof_amounts=("5000", "5000"), lot2=True)
        request = self.request(line, ["5000", "5000"])
        data = dict(
            action="COLLECTIVE",
            collective_token=request["token"],
            group_request_id=request["request_id"],
            group_justification="   ",
        )
        data.update({"group_refs_" + key: refs for key, refs in request["assignments"].items()})
        data.update(
            {"group_atlas_" + key: amount for key, amount in request["proposed_amounts"].items()}
        )
        url = reverse("reconciliation:review-detail", args=[line.pk])
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "justification")
        self.assertEqual(response.context["collective"]["rows"][0]["proposed"], "5000")
        self.assertFalse(AtlasAdjustment.objects.exists())
        data["group_justification"] = "Pièces vérifiées"
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(AtlasAdjustment.objects.count(), 1)
        self.assertEqual(
            sum(ControlContribution.objects.values_list("amount", flat=True)), Decimal("10000")
        )
        count = ReviewEvent.objects.count()
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(ReviewEvent.objects.count(), count)

    def test_individual_http_contract_persists_correction_and_replays(self):
        from django.urls import reverse

        line = self.load(amounts=("2200",), proof_amounts=("2000",), lot2=True)
        url = reverse("reconciliation:review-detail", args=[line.pk])
        form = self.client.get(url).context["form"]
        request = self.individual_request(line, "2000")
        data = {
            **form.initial,
            "action": "VALIDATED",
            "atlas_proposed": "2000",
            "correction_justification": "Pièce vérifiée",
            "manual_refs": request["manual_refs"],
        }
        for field, decision in request["values"].items():
            data[field + "_mode"] = decision["mode"]
            data[field] = decision["value"]
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(AtlasAdjustment.objects.get().amount, Decimal("2000"))
        counts = CampaignAction.objects.count(), ReviewEvent.objects.count()
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(counts, (CampaignAction.objects.count(), ReviewEvent.objects.count()))

    def test_failures_roll_back_corrections_decisions_contributions_and_audit(self):
        line = self.load(amounts=("5200", "5000"), proof_amounts=("5000", "4900"), lot2=True)
        request = self.request(line, ["5000", "4900"])
        before_lines = list(LineReview.objects.order_by("pk").values())
        before_inventory = list(line.campaign.inventory.order_by("pk").values())
        before_actions = CampaignAction.objects.count()
        from . import group_review, review_operation

        for owner, name, fail_at in (
            (review_operation, "correct_inventory", 2),
            (group_review, "decide", 2),
            (business, "recalculate", 1),
        ):
            with self.subTest(stage=name):
                original, calls = getattr(owner, name), []

                def failing(*args, calls=calls, fail_at=fail_at, original=original, **kwargs):
                    calls.append(True)
                    if len(calls) == fail_at:
                        raise ValidationError("Échec injecté")
                    return original(*args, **kwargs)

                with (
                    patch.object(owner, name, side_effect=failing),
                    self.assertRaises(ValidationError),
                ):
                    confirm_group_corrections(line.pk, self.user, **request)
                self.assertEqual(list(LineReview.objects.order_by("pk").values()), before_lines)
                self.assertEqual(
                    list(line.campaign.inventory.order_by("pk").values()), before_inventory
                )
                self.assertEqual(CampaignAction.objects.count(), before_actions)
                self.assertFalse(AtlasAdjustment.objects.exists())
                self.assertFalse(ReviewEvent.objects.exists())
                self.assertFalse(ControlContribution.objects.exists())

    def test_justification_precision_sign_and_stale_request_rejected_without_writes(self):
        line = self.load(amounts=("2200",), proof_amounts=("2000",), lot2=True)
        original = self.individual_request(line, "2000")
        for changed in (
            {"justification": "  "},
            {"proposed_amount": "2000.001"},
            {"proposed_amount": "-2000"},
            {"expected_version": 99},
        ):
            with self.subTest(changed=changed), self.assertRaises(ValidationError):
                confirm_individual(line.pk, self.user, **{**original, **changed})
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertFalse(ReviewEvent.objects.exists())

    def test_unchanged_existing_correction_is_preserved(self):
        line = self.load(amounts=("2200",), proof_amounts=("2000",), lot2=True)
        inventory = line.campaign.inventory.get()
        business.correct_inventory(
            inventory.pk,
            self.user,
            reason="AMOUNT",
            amount="2000",
            comment="Motif initial",
            expected_version=inventory.business_version,
        )
        line.refresh_from_db()
        line.group.refresh_from_db()
        request = self.individual_request(line, "2000")
        request.update(justification="", comment="Validation")
        before = AtlasAdjustment.objects.values().get()
        confirm_individual(line.pk, self.user, **request)
        self.assertEqual(AtlasAdjustment.objects.values().get(), before)
        self.assertEqual(CampaignAction.objects.filter(kind="CORRECTION").count(), 1)

    def test_sage_subcent_cannot_be_silently_rounded(self):
        line = self.load(amounts=("2200",), proof_amounts=("2000.001",), lot2=True)
        request = self.individual_request(line, "2000")
        request["values"]["amount"]["value"] = "2000.001"
        with self.assertRaisesMessage(ValidationError, "exactement"):
            confirm_individual(line.pk, self.user, **request)
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertFalse(ControlContribution.objects.exists())

    def test_revision_source_failure_restores_validated_correction(self):
        line = self.load(amounts=("2200",), proof_amounts=("2000",), lot2=True)
        result = confirm_individual(line.pk, self.user, **self.individual_request(line, "2000"))
        before = LineReview.objects.values().get(), AtlasAdjustment.objects.values().get()
        with patch.object(business, "recalculate", side_effect=ValidationError("Échec")):
            with self.assertRaises(ValidationError):
                reopen_review(
                    result.pk,
                    self.user,
                    version=result.version,
                    group_version=result.group.version,
                    source=signature(result),
                    comment="Reprise",
                    correction_action="SOURCE",
                )
        self.assertEqual(
            (LineReview.objects.values().get(), AtlasAdjustment.objects.values().get()), before
        )
        self.assertEqual(ControlContribution.objects.count(), 1)


@skipUnless(connection.vendor == "postgresql", "Verrous réels PostgreSQL requis")
class ConcurrentReviewOperationTests(TransactionTestCase):
    setUp = fixtures.GroupReviewTests.setUp
    bundle = fixtures.GroupReviewTests.bundle
    load = fixtures.GroupReviewTests.load
    request = ReviewOperationTests.request

    def test_concurrent_replay_and_conflicting_payload(self):
        line = self.load(amounts=("60", "60"), proof_amounts=("50", "50"), lot2=True)
        request = self.request(line, ["50", "50"])
        barrier = Barrier(2)

        def attempt(payload):
            connections.close_all()
            try:
                actor = User.objects.get(pk=self.user.pk)
                barrier.wait(timeout=10)
                try:
                    confirm_group_corrections(line.pk, actor, **payload)
                    return "OK"
                except ValidationError:
                    return "CONFLICT"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(list(executor.map(attempt, [request, request])), ["OK", "OK"])
        self.assertEqual(AtlasAdjustment.objects.count(), 2)
        self.assertEqual(ReviewEvent.objects.count(), 2)
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(
                executor.map(attempt, [request, {**request, "justification": "Autre motif"}])
            )
        self.assertCountEqual(results, ["OK", "CONFLICT"])
        self.assertEqual(ReviewEvent.objects.count(), 2)

    def test_publication_concurrent_with_correction_refuses_stale_operation(self):
        from imports_app.resumable import publication_lock

        from .review_import import import_bundle

        line = self.load(amounts=("60", "60"), proof_amounts=("50", "50"), lot2=True)
        request = self.request(line, ["50", "50"])
        path = Path(self.folder.name) / "campaign.jsonl"
        records = [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()]
        records[0]["name"] = "Nouvelle publication"
        from .test_sage_inventory import sign_records

        sign_records(records)
        path.write_text("\n".join(json.dumps(row) for row in records), encoding="utf-8")
        publishing, requesting = Event(), Event()

        def publish():
            connections.close_all()
            try:
                with transaction.atomic(), publication_lock():
                    publishing.set()
                    self.assertTrue(requesting.wait(timeout=10))
                    import_bundle(path)
            finally:
                connections.close_all()

        def correct():
            connections.close_all()
            try:
                actor = User.objects.get(pk=self.user.pk)
                self.assertTrue(publishing.wait(timeout=10))
                requesting.set()
                with self.assertRaises(ValidationError):
                    confirm_group_corrections(line.pk, actor, **request)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(publish), executor.submit(correct)]
            for future in futures:
                future.result(timeout=30)
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertFalse(CampaignAction.objects.filter(kind="REVIEW_OPERATION").exists())
