"""Recette bornée : vrais services, seules les lectures historiques sont interceptées."""

import copy
import io
import json
from contextlib import contextmanager
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from django.apps import apps
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connection, models, transaction
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from reconciliation.business import correct_inventory, retained_amount
from reconciliation.models import (
    Campaign,
    CampaignAction,
    CampaignInventory,
    ReviewEvent,
)
from reconciliation.review_import import import_bundle
from reconciliation.test_business import BusinessTests
from reconciliation.test_campaigns import CampaignTests, atlas, proposal
from reconciliation.test_collective_validation import CollectiveTests

from tools.lot2_cases import business_state, emit, no_old_inventory


def modern():
    return find_spec("reconciliation.history_duplicates") is not None


class DuplicateHistory(BusinessTests):
    @contextmanager
    def guarded_carry(self):
        from reconciliation import business_carry

        original = business_carry.carry_business_actions

        def guarded(campaign, **kwargs):
            previous = list(
                Campaign.objects.exclude(pk=campaign.pk).values_list("pk", flat=True)
            )
            if modern():
                with no_old_inventory(previous):
                    return original(campaign, **kwargs)
            return original(campaign, **kwargs)

        with patch.object(
            business_carry, "carry_business_actions", side_effect=guarded
        ):
            yield

    def duplicates(self):
        records = copy.deepcopy(self.records)
        clone = copy.deepcopy(
            next(
                r
                for r in records
                if r.get("type") == "inventory" and r["atlas"]["Id"] == "C"
            )
        )
        clone["atlas"]["Id"] = "C2"
        records.insert(2, clone)
        return records

    def test_witness_history_permissions_rollback_and_carry(self):
        records = self.duplicates()
        self.campaign = self.load(records)
        source = self.inventory("C")
        correct_inventory(
            source.pk,
            self.user,
            reason="DUPLICATE",
            comment="Doublon vérifié",
            expected_version=source.business_version,
        )
        event = CampaignAction.objects.filter(inventory=source, kind="CORRECTION").get()
        if find_spec("reconciliation.history") is not None:
            from reconciliation.models import HistoryEvidence, HistorySource

            from reconciliation.history import read_context

            frozen = copy.deepcopy(event.historical_context)
            if modern():
                self.assertTrue(read_context(event)["complete"])
            self.user.username = "auteur-modifie"
            self.user.save(update_fields=["username"])
            CampaignInventory.objects.filter(pk=source.pk).update(
                data={**source.data, "atlas_label": "Modifié"}
            )
            with no_old_inventory(all_reads=True):
                response = self.client.get(
                    reverse("reconciliation:history-event", args=["action", event.pk])
                )
            if modern():
                self.assertContains(response, "C2")
            self.assertContains(response, "Doublon vérifié")
            self.assertContains(response, frozen["actor"]["label"])
            CampaignInventory.objects.filter(pk=source.pk).update(data=source.data)
            self.assertEqual(
                CampaignAction.objects.get(pk=event.pk).historical_context, frozen
            )
            counts = (
                CampaignAction.objects.count(),
                HistoryEvidence.objects.count(),
                HistorySource.objects.count(),
            )
            with self.assertRaises(RuntimeError), transaction.atomic():
                correct_inventory(source.pk, self.user, cancel=True, expected_version=1)
                raise RuntimeError("rollback synthétique")
            self.assertEqual(
                counts,
                (
                    CampaignAction.objects.count(),
                    HistoryEvidence.objects.count(),
                    HistorySource.objects.count(),
                ),
            )
            from projects.models import ProjectPortfolio

            ProjectPortfolio.objects.filter(user=self.user).delete()
            self.assertEqual(
                self.client.get(
                    reverse("reconciliation:history-event", args=["action", event.pk])
                ).status_code,
                404,
            )
            ProjectPortfolio.objects.create(user=self.user, project=self.project)
        with self.guarded_carry():
            self.campaign = self.load(records)
        self.assertEqual(retained_amount(self.inventory("C")), 0)
        with self.guarded_carry():
            self.campaign = self.load()
        self.assertIsNone(getattr(self.inventory("C"), "adjustment", None))
        self.assertTrue(
            self.inventory("C").business_events.filter(kind="CARRY_PENDING").exists()
        )
        emit("duplicate-carry", business_state())

    def test_duplicate_absence_return_same_then_changed(self):
        records = self.duplicates()
        self.campaign = self.load(records)
        source = self.inventory("C")
        correct_inventory(source.pk, self.user, reason="DUPLICATE", expected_version=0)
        absent = [
            r
            for r in records
            if not (r.get("type") == "inventory" and r["atlas"]["Id"] in ("C", "C2"))
        ]
        with self.guarded_carry():
            self.campaign = self.load(absent)
        with self.guarded_carry():
            self.campaign = self.load(records)
        same = business_state()
        changed = copy.deepcopy(records)
        for r in changed:
            if r.get("type") == "inventory" and r["atlas"]["Id"] == "C":
                r["atlas"]["Total charges SAGE (€)"] = "6100"
        with self.guarded_carry():
            self.campaign = self.load(changed)
        emit("duplicate-return", {"same": same, "changed": business_state()})


class RetentionSafety(TransactionTestCase):
    def setUp(self):
        if not modern():
            self.skipTest("simulateur absent de la référence")
        from accounts.models import User
        from projects.models import Project, ProjectPortfolio

        self.user = User.objects.create_user("synthétique")
        self.project = Project.objects.create(code="P", label="Synthétique")
        ProjectPortfolio.objects.create(user=self.user, project=self.project)

    def invoke(self, **kwargs):
        output = io.StringIO()
        call_command(
            "simulate_campaign_retention", format="json", stdout=output, **kwargs
        )
        return json.loads(output.getvalue())

    def test_readonly_global_dependencies_and_damaged_coverage(self):
        from imports_app.models import MatchingJob
        from reconciliation.models import (
            HistoryCoverage,
            HistoryEvidence,
            HistorySource,
        )

        from reconciliation_contract import digest
        from tools.lot3a_cases import SyntheticFixture

        fixture = SyntheticFixture()
        try:
            autonomous = fixture.load(4, "individual", "autonome")
            old = fixture.load(4, "individual", "héritée")
            current = fixture.load(4, "individual", "courante")
            # Une trace héritée prouvée absente ; aucune reconstruction implicite.
            original = ReviewEvent.objects.filter(campaign=autonomous).first()
            # Trois traces synthétiques distinctes du même groupe : deux
            # partagent réellement leur preuve, une simule l'héritage incomplet.
            for _ in range(3):
                event = ReviewEvent.objects.create(
                    campaign=old,
                    line_id=original.line_id,
                    snapshot=copy.deepcopy(original.snapshot),
                    actor=self.user,
                )
            models.QuerySet(model=ReviewEvent).filter(pk=event.pk).update(
                historical_context={}
            )
            staging = Campaign.all_objects.create(
                name="Préparation synthétique",
                scope=current.scope,
                published=False,
                previous=current,
            )
            MatchingJob.objects.create(
                state="RETRYABLE",
                active=False,
                atlas_name="synthetic",
                sage_name="synthetic",
            )
            tables = list(apps.get_app_config("reconciliation").get_models())

            def state():
                return {
                    model._meta.label: list(
                        getattr(model, "all_objects", model._default_manager)
                        .order_by("pk")
                        .values()
                    )
                    for model in tables
                }

            before = state()
            statements = []

            def guard(execute, sql, params, many, context):
                statement = sql.lstrip().split()[0].upper()
                self.assertIn(
                    statement,
                    ("SELECT", "SET", "BEGIN", "COMMIT", "DECLARE", "FETCH", "CLOSE"),
                )
                statements.append(statement)
                return execute(sql, params, many, context)

            with connection.execute_wrapper(guard):
                one = self.invoke(campaign=old.pk)
                two = self.invoke(campaign=old.pk)
            self.assertEqual(before, state())
            self.assertTrue(statements)
            self.assertEqual(one, two)
            self.assertIn(current.pk, one["current_campaign_ids"])
            self.assertEqual(len(one["campaigns"]), 4)
            self.assertFalse(one["deletion_authorized"])
            self.assertEqual(
                one["global_physical_bytes_deduplicated"],
                sum(row["total_bytes"] for row in one["global_relations"].values()),
            )
            self.assertEqual(
                one["shared_evidence"]["rows"], HistoryEvidence.objects.count()
            )
            details = {row["campaign_id"]: row for row in one["campaigns"]}
            self.assertTrue(details[autonomous.pk]["events"]["complete"])
            self.assertTrue(details[autonomous.pk]["continuity"]["complete"])
            keys = [
                event.historical_context.get("evidence")
                for event in ReviewEvent.objects.all()
            ]
            self.assertLess(len(set(keys)), len(keys))
            self.assertFalse(details[old.pk]["events"]["complete"])
            self.assertEqual(details[staging.pk]["status"], "temporairement nécessaire")
            # Un marqueur complet et un contexte bien signé ne remplacent pas la preuve.
            source = HistorySource.objects.filter(campaign=current).first()
            source.payload["sage"] = {"999999": "0" * 64}
            source.payload.pop("sha256")
            source.payload["sha256"] = digest(source.payload)
            source.save()
            HistoryCoverage.objects.filter(campaign=current).update(complete=True)
            damaged = self.invoke()
            current_detail = next(
                row for row in damaged["campaigns"] if row["campaign_id"] == current.pk
            )
            self.assertFalse(current_detail["continuity"]["complete"])
            self.assertGreater(
                current_detail["continuity"]["missing_or_corrupt_proof"], 0
            )
            emit("simulation-example", damaged)
        finally:
            fixture.close()

    def test_interruption_and_ambiguous_publication_never_authorize(self):
        Campaign.all_objects.create(
            name="Ancienne", scope="synthétique", is_current=False
        )
        result = self.invoke()
        self.assertEqual(result["status"], "indéterminé")
        self.assertTrue(all(c["status"] == "indéterminé" for c in result["campaigns"]))
        with (
            patch(
                "reconciliation.management.commands.simulate_campaign_retention.simulate",
                side_effect=DatabaseError("timeout synthétique"),
            ),
            self.assertRaises(CommandError),
        ):
            self.invoke()

        # PostgreSQL interdit aussi une mutation accidentelle venant d'un futur lecteur.
        def attempted_write(**kwargs):
            Campaign.all_objects.update(name="Interdit")

        with (
            patch(
                "reconciliation.management.commands.simulate_campaign_retention.simulate",
                side_effect=attempted_write,
            ),
            self.assertRaises(CommandError),
        ):
            self.invoke()
        self.assertEqual(Campaign.all_objects.get().name, "Ancienne")


class SyntheticFixture:
    """Constructeurs existants ; fichiers synthétiques et imports applicatifs réels."""

    bundle = CampaignTests.bundle

    def __init__(self):
        from tempfile import TemporaryDirectory

        self.folder = TemporaryDirectory()

    def close(self):
        self.folder.cleanup()

    def load(self, count, kind, name):
        if kind == "collective":
            records = CollectiveTests.records(
                self, amounts=tuple(str(n + 11) for n in range(count))
            )
            from reconciliation.contract_fixtures import complete_sage_from_controls

            complete_sage_from_controls(records)
        else:
            rows, proposals = [], []
            for n in range(count):
                row = atlas(
                    f"I{n}",
                    **{
                        "Total charges projet (€)": str(n + 101),
                        "Code tiers SAGE": "T",
                    },
                )
                rows.append(row)
                proposals.append(
                    proposal(
                        [row],
                        key=f"individual-{n}",
                        sage_total=str(n + 101),
                        evidence=[
                            {
                                "id": f"S{n}",
                                "rows": [
                                    {
                                        "Numéro pièce": f"I{n}",
                                        "Date comptable": "2026-01-01",
                                        "Projet": "P",
                                        "Journal": "ACH",
                                        "N° de ligne comptable": str(n + 1),
                                        "N° de ligne Analytique": "1",
                                        "Code Tiers - Tiers doc Orig": "T",
                                        "Libellé pièce": "Mission",
                                        "Devise": "EUR",
                                        "Charges (Dépenses)": str(n + 101),
                                    }
                                ],
                            }
                        ],
                        auto_validation={
                            "source": "AUTO",
                            "rule": "MATCH_AMOUNT",
                            "state": "VALIDATED",
                        },
                    )
                )
            path = self.bundle(inventory=rows, proposals=proposals)
            records = [
                json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()
            ]
        records[0]["name"] = name
        from reconciliation.test_sage_inventory import sign_records

        sign_records(records)
        path = Path(self.folder.name) / "study.jsonl"
        path.write_text("\n".join(json.dumps(row) for row in records), encoding="utf-8")
        import_bundle(path)
        return Campaign.objects.get(is_current=True)


class StorageStudy(TestCase):
    def test_measure(self):
        from accounts.models import User
        from projects.models import Project, ProjectPortfolio
        from reconciliation.models import LineReview

        user = User.objects.create_user("mesure")
        project = Project.objects.create(code="P", label="Mesure")
        ProjectPortfolio.objects.create(user=user, project=project)
        fixture = SyntheticFixture()
        measurements = []

        def capture(phase):
            relations = {}
            with connection.cursor() as cursor:
                for model in apps.get_app_config("reconciliation").get_models():
                    table = model._meta.db_table
                    cursor.execute(
                        "SELECT pg_total_relation_size(%s::regclass), pg_table_size(%s::regclass), pg_indexes_size(%s::regclass), CASE WHEN c.reltoastrelid=0 THEN 0 ELSE pg_total_relation_size(c.reltoastrelid) END FROM pg_class c WHERE c.oid=%s::regclass",
                        [table] * 4,
                    )
                    total, heap, indexes, toast = cursor.fetchone()
                    relations[model._meta.label] = {
                        "total": total,
                        "table_with_toast": heap,
                        "indexes": indexes,
                        "toast_already_in_table": toast,
                        "rows": getattr(
                            model, "all_objects", model._default_manager
                        ).count(),
                    }
            measurements.append(
                {
                    "phase": phase,
                    "relations": relations,
                    "validated_auto": LineReview.objects.filter(
                        state="VALIDATED", validation_source="AUTO"
                    ).count(),
                    "events": ReviewEvent.objects.count(),
                    "actions": CampaignAction.objects.count(),
                    "atlas_distinct": CampaignInventory.objects.values("business_key")
                    .distinct()
                    .count(),
                }
            )
            emit("physical-storage", measurements)

        try:
            capture("empty")
            for n in range(1, 5):
                campaign = fixture.load(96, "individual", f"Automatique inchangé {n}")
                self.assertEqual(
                    LineReview.objects.filter(
                        state="VALIDATED", validation_source="AUTO"
                    ).count(),
                    96,
                )
                capture(f"automatic_{n}")
            inventory = campaign.inventory.order_by("pk").first()
            correct_inventory(
                inventory.pk,
                user,
                reason="AMOUNT",
                amount="90",
                comment="Intervention humaine synthétique",
                expected_version=inventory.business_version,
            )
            capture("human_action")
            fixture.load(96, "individual", "Reprise après intervention")
            capture("human_carry")
            fixture.load(16, "collective", "Collectif")
            self.assertGreater(
                LineReview.objects.filter(
                    state="VALIDATED", validation_source="AUTO"
                ).count(),
                0,
            )
            capture("collective")
        finally:
            fixture.close()
