"""Recette 4B sur microcampagnes ; aucun accès à la base applicative."""

from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from openpyxl import load_workbook
from reconciliation_contract.corrected_jdd import HEADERS
from reconciliation_contract.jdd_source import read_source

from . import test_campaigns as fixtures
from . import test_group_review as group_fixtures
from . import test_jdd_source as source_fixtures
from . import test_odg as odg_fixtures
from . import test_salary_focus as salary_fixtures
from .business import cancel_inventory_link, confirm_inventory_link, correct_inventory
from .corrected_jdd import (
    DecisionBatch,
    Reconstruction,
    ReconstructionBlocked,
    apply_references,
    reconstruct_jdd,
)
from .corrected_jdd_excel import write_corrected_jdd
from .models import Campaign, LineReview, SalaryContribution
from .review import signature
from .review_import import import_bundle
from .revision import reopen_review


class ReconstitutionTests(TestCase):
    setUp = fixtures.CampaignTests.setUp
    bundle = fixtures.CampaignTests.bundle
    validate = fixtures.CampaignTests.validate
    load_description = source_fixtures.DescriptiveContinuityTests.load

    def load(self, **kwargs):
        policy = kwargs.pop("amount_field", None)
        if kwargs.get("proposals") == []:
            kwargs["proposals"] = [
                fixtures.proposal(
                    [row],
                    key=f"unmatched-{index}",
                    project=row["Code projet"],
                    evidence=[],
                    sage_total=None,
                    rule="UNMATCHED",
                    match_status="UNMATCHED",
                )
                for index, row in enumerate(kwargs.get("inventory", []))
                if row["Statut BAP"] == "Envoyé SAGE"
            ]
        path = self.bundle(**kwargs)
        if policy is not None:
            import json

            from .test_sage_inventory import sign_records

            records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            records[0]["amount_field"] = policy
            sign_records(records)
            path.write_text(
                "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in records),
                encoding="utf-8",
            )
        import_bundle(path)
        return Campaign.objects.get(is_current=True)

    def run_export(self, campaign, projects=("P",)):
        service = reconstruct_jdd(campaign, projects)
        return service, [row.as_source() for row in service]

    def test_enriched_exact_values_excel_and_missing_complement_fail_closed(self):
        root = Path(__file__).resolve().parents[2]
        import_bundle(root / "examples/lot4a/mini_jdd.jsonl")
        campaign = Campaign.objects.get(is_current=True)
        snapshots = list(campaign.inventory.order_by("source_id").values("data", "jdd_source"))
        service = reconstruct_jdd(campaign, ["P", "P"])
        with CaptureQueriesContext(connection) as queries:
            rows = list(service)
        self.assertFalse(
            any(
                q["sql"].lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE"))
                for q in queries
            )
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(service.summary.status, "complete")
        self.assertTrue(service.summary.finished)
        self.assertEqual(
            service.summary.comparisons["P"]["source_precision_differences"][HEADERS[16]],
            Decimal("0.006912"),
        )
        for row, snapshot in zip(rows, snapshots, strict=True):
            values, missing = read_source(
                snapshot["data"], snapshot["jdd_source"], campaign.metadata
            )
            self.assertFalse(missing)
            expected = {h: values[h] for h in HEADERS}
            if expected[HEADERS[12]] == "Envoyé SAGE":
                for index in (13, 14, 17, 18):
                    expected[HEADERS[index]] = None
            self.assertEqual(row.as_source(), expected)
        self.assertEqual(rows[0].as_source()["Id"], "001")
        self.assertEqual(rows[1].as_source()["Id"], Decimal(2))
        with write_corrected_jdd((row.as_source() for row in rows), row_count=2) as output:
            workbook = load_workbook(output)
            self.assertEqual(tuple(cell.value for cell in workbook.active[1]), HEADERS)
            self.assertEqual(workbook.active["AA2"].value, "=texte littéral")
            workbook.close()
        campaign.inventory.filter(source_id="2").update(jdd_source={})
        broken = reconstruct_jdd(campaign, ["P"], batch_size=1)
        stream = iter(broken)
        next(stream)
        with self.assertRaises(ReconstructionBlocked) as error:
            next(stream)
        self.assertEqual(error.exception.code, "invalid_source")
        self.assertEqual(broken.summary.status, "blocked")
        self.assertFalse(broken.summary.finished)

    def test_legacy_partial_zero_amount_policy_and_no_fake_reference(self):
        raw = fixtures.atlas(**{"Total charges projet (€)": "120", "Total charges SAGE (€)": "100"})
        campaign = self.load(inventory=[raw], proposals=[])
        observation = campaign.inventory.get()
        correct_inventory(
            observation.pk,
            self.user,
            reason="AMOUNT",
            amount="90",
            comment="Montant retenu",
            expected_version=observation.business_version,
        )
        service, rows = self.run_export(campaign)
        row = rows[0]
        self.assertEqual((row[HEADERS[16]], row[HEADERS[17]], row[HEADERS[18]]), (120, None, None))
        self.assertEqual(row[HEADERS[12]], "Envoyé SAGE")
        self.assertIsNone(row[HEADERS[13]])
        self.assertIn(row[HEADERS[14]], (None, ""))
        self.assertIsNone(row[HEADERS[19]])
        self.assertEqual(row[HEADERS[20]], "Montant retenu")
        self.assertEqual(service.summary.status, "partial")
        self.assertEqual(service.summary.corrected_rows, 1)
        self.assertEqual(service.summary.zeroed_rows, 0)
        observation.refresh_from_db()
        self.assertEqual(observation.adjustment.amount, Decimal(90))
        self.assertEqual(observation.data["total_sage_charges"], "100.00")
        correct_inventory(
            observation.pk,
            self.user,
            reason="AMOUNT",
            amount="0",
            comment="Mise à zéro",
            expected_version=observation.business_version,
        )
        service, rows = self.run_export(campaign)
        self.assertIsNone(rows[0][HEADERS[17]])
        self.assertEqual(service.summary.zeroed_rows, 1)
        observation.refresh_from_db()
        self.assertEqual(observation.adjustment.amount, Decimal(0))
        correct_inventory(
            observation.pk,
            self.user,
            cancel=True,
            comment="Annulation correction",
            expected_version=observation.business_version,
        )
        _, rows = self.run_export(campaign)
        self.assertIsNone(rows[0][HEADERS[17]])

    def test_sent_residual_accounting_is_cleared_only_in_export(self):
        from django.db import transaction

        for amount in ("100", "0"):
            with self.subTest(amount=amount), transaction.atomic():
                raw = fixtures.atlas(**{
                    "Total charges projet (€)": "120",
                    "Total charges SAGE (€)": amount,
                    "N° pièce SAGE": "SOURCE-DOC",
                    "Date comptable": "2026-01-01",
                })
                campaign = self.load(inventory=[raw], proposals=[])
                before = list(campaign.inventory.values("data", "jdd_source"))
                with CaptureQueriesContext(connection) as queries:
                    _, rows = self.run_export(campaign)
                row = rows[0]
                self.assertEqual(row[HEADERS[12]], "Envoyé SAGE")
                self.assertEqual(row[HEADERS[16]], Decimal(120))
                self.assertTrue(all(row[HEADERS[i]] is None for i in (13, 14, 17, 18)))
                self.assertEqual(list(campaign.inventory.values("data", "jdd_source")), before)
                self.assertFalse(any(
                    q["sql"].lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE"))
                    for q in queries
                ))
                transaction.set_rollback(True)

    def test_validation_carried_then_reopened_draft_and_rejected(self):
        campaign = self.load()
        self.validate()
        service, rows = self.run_export(campaign)
        self.assertEqual(rows[0][HEADERS[17]], 100)
        self.assertEqual(rows[0][HEADERS[12]], "Comptabilisé")
        self.assertEqual(service.summary.comparisons["P"]["status"], "matched")
        campaign = self.load()
        _, rows = self.run_export(campaign)
        self.assertEqual(rows[0][HEADERS[17]], 100)
        self.assertEqual(rows[0][HEADERS[12]], "Comptabilisé")
        line = LineReview.objects.select_related("group", "transaction__project", "campaign").get()
        reopen_review(
            line.pk,
            self.user,
            version=line.version,
            group_version=line.group.version,
            source=signature(line),
            comment="Reprise pour correction",
        )
        _, rows = self.run_export(campaign)
        self.assertIsNone(rows[0][HEADERS[17]])
        self.assertEqual(rows[0][HEADERS[12]], "Envoyé SAGE")
        self.validate(state="REJECTED")
        _, rows = self.run_export(campaign)
        self.assertIsNone(rows[0][HEADERS[17]])
        self.assertEqual(rows[0][HEADERS[12]], "Envoyé SAGE")

    def test_portfolio_union_absent_identities_empty_scope_and_campaign_states(self):
        rows = [fixtures.atlas("same", **{"Code projet": code}) for code in ("P", "Q")]
        campaign = self.load(inventory=rows, proposals=[])
        campaign.inventory.filter(project_code="Q").update(present=False)
        service, values = self.run_export(campaign, ("P", "Q", "Q"))
        self.assertEqual([r[HEADERS[0]] for r in values], ["P"])
        campaign.inventory.filter(project_code="Q").update(present=True)
        _, combined = self.run_export(campaign, ("Q", "P", "Q"))
        _, p = self.run_export(campaign, ("P",))
        _, q = self.run_export(campaign, ("Q",))
        self.assertEqual(combined, p + q)
        self.assertEqual(len(combined), 2)
        service, values = self.run_export(campaign, ())
        self.assertEqual(values, [])
        self.assertEqual(service.summary.atlas_rows, 0)
        for changes in (
            {"inventory_state": "REDUCED"},
            {"inventory_state": "REDUCING"},
            {"is_current": False},
            {"published": False},
            {"inventory_complete": False},
        ):
            with self.subTest(changes=changes):
                original = {key: getattr(campaign, key) for key in changes}
                Campaign.all_objects.filter(pk=campaign.pk).update(**changes)
                with self.assertRaises(ReconstructionBlocked):
                    reconstruct_jdd(campaign, ("P",))
                Campaign.all_objects.filter(pk=campaign.pk).update(**original)

    def test_batch_queries_and_cadrage_mismatch_below_tolerance(self):
        campaign = self.load(inventory=[fixtures.atlas(str(i)) for i in range(30)], proposals=[])
        counts = []
        for count in (3, 30):
            campaign.inventory.update(present=False)
            campaign.inventory.filter(source_id__in=[str(i) for i in range(count)]).update(
                present=True
            )
            with CaptureQueriesContext(connection) as captured:
                service = reconstruct_jdd(campaign, ["P"])
                self.assertEqual(len(list(service)), count)
            counts.append(len(captured))
        self.assertEqual(counts[0], counts[1])
        print(f"4B lectures pour 3 / 30 lignes : {counts}")
        original = DecisionBatch.effects

        def guarded(context, observation, review):
            with CaptureQueriesContext(connection) as captured:
                result = original(context, observation, review)
            self.assertEqual(len(captured), 0)
            return result

        with patch.object(DecisionBatch, "effects", guarded):
            self.run_export(campaign)
        accounting = campaign.accounting_projects.get(project_code="P")
        accounting.data["totals"]["atlas"] = "0.01"
        accounting.save(update_fields=["data"])
        with self.assertRaises(ReconstructionBlocked) as error:
            self.run_export(campaign)
        self.assertEqual(error.exception.code, "accounting_mismatch")

    def test_manifest_and_unknown_identity_conflict_block(self):
        campaign = self.load()
        campaign.metadata["load_quality"] = {"atlas": {"conflicting_ids": 1}}
        campaign.save(update_fields=["metadata"])
        with self.assertRaises(ReconstructionBlocked) as error:
            reconstruct_jdd(campaign, ["P"])
        self.assertEqual(error.exception.code, "identity_conflict")
        campaign.metadata.pop("load_quality")
        campaign.metadata["jdd_source"] = {"version": "unknown"}
        campaign.save(update_fields=["metadata"])
        with self.assertRaises(ReconstructionBlocked) as error:
            reconstruct_jdd(campaign, ["P"])
        self.assertEqual(error.exception.code, "invalid_source")

    def test_explicit_decision_preserves_status_and_independent_correction_after_revision(self):
        from .review import decide

        campaign = self.load()
        line = LineReview.objects.select_related("transaction__project", "group", "campaign").get()
        values = {
            name: {"mode": "SET", "value": value}
            for name, value in {"amount": "100", "document": "D", "date": "2026-01-01"}.items()
        }
        values["status"] = {"mode": "KEEP"}
        decide(
            line.pk,
            self.user,
            state="VALIDATED",
            values=values,
            comment="Justification\nJustification",
            expected_version=line.version,
            expected_group_version=line.group.version,
            expected_source=signature(line),
            acknowledge=True,
        )
        _, rows = self.run_export(campaign)
        self.assertEqual(rows[0][HEADERS[12]], "Comptabilisé")
        self.assertEqual(rows[0][HEADERS[20]], "Justification")
        observation = campaign.inventory.get()
        correct_inventory(
            observation.pk,
            self.user,
            reason="AMOUNT",
            amount="90",
            comment="Correction indépendante",
            expected_version=observation.business_version,
        )
        line.refresh_from_db()
        line.group.refresh_from_db()
        reopen_review(
            line.pk,
            self.user,
            version=line.version,
            group_version=line.group.version,
            source=signature(line),
            comment="Revue",
            correction_action="KEEP",
        )
        service, rows = self.run_export(campaign)
        self.assertIsNone(rows[0][HEADERS[17]])
        self.assertEqual(campaign.inventory.get().adjustment.amount, Decimal(90))
        self.assertEqual(service.summary.review_rows, 0)  # DRAFT explicite, pas validation reprise.
        self.assertEqual(rows[0][HEADERS[12]], "Envoyé SAGE")

    def test_independent_common_attributes_and_comment_deduplication(self):
        values = dict.fromkeys(HEADERS)
        values[HEADERS[20]] = "Commentaire initial"
        parts = [
            {"document": doc, "date": "2026-01-01", "amount": Decimal(amount)}
            for doc, amount in (("D30", 30), ("D70", 70))
        ]
        apply_references(values, parts)
        self.assertEqual(str(values[HEADERS[13]]), "2026-01-01")
        self.assertIsNone(values[HEADERS[14]])
        comment = values[HEADERS[20]]
        apply_references(values, parts)
        self.assertEqual(values[HEADERS[20]], comment)
        self.assertTrue(comment.startswith("Commentaire initial\n"))
        parts[0]["document"] = parts[1]["document"] = "D"
        parts[1]["date"] = "2026-01-02"
        apply_references(values, parts)
        self.assertIsNone(values[HEADERS[13]])
        self.assertEqual(values[HEADERS[14]], "D")
        repeated = dict.fromkeys(HEADERS)
        apply_references(
            repeated, [{"document": "D", "date": "2026-01-01", "amount": Decimal(30)}] * 2
        )
        self.assertIn("2 écritures", repeated[HEADERS[20]])

    def test_latest_source_with_carried_decision_and_campaign_change(self):
        campaign = self.load()
        self.validate()
        campaign = self.load_description("Commentaire Atlas courant")
        service, rows = self.run_export(campaign)
        self.assertEqual(rows[0][HEADERS[26]], "Commentaire Atlas courant")
        self.assertEqual(rows[0][HEADERS[17]], Decimal(100))
        self.assertEqual(service.summary.comparisons["P"]["status"], "matched")
        stream = iter(reconstruct_jdd(campaign, ["P"]))
        next(stream)
        Campaign.objects.filter(pk=campaign.pk).update(is_current=False)
        with self.assertRaises(ReconstructionBlocked) as error:
            list(stream)
        self.assertEqual(error.exception.code, "campaign_changed")

    def test_automatic_validation_and_distinct_years_outside_accounting(self):
        raw = fixtures.atlas()
        campaign = self.load(
            inventory=[raw],
            proposals=[
                fixtures.proposal(
                    [raw],
                    rule="MATCH_AMOUNT",
                    auto_validation={
                        "source": "AUTO",
                        "rule": "MATCH_AMOUNT",
                        "state": "VALIDATED",
                    },
                )
            ],
        )
        self.assertEqual(campaign.reviews.get().decision["validation_source"], "AUTO")
        _, rows = self.run_export(campaign)
        self.assertEqual(rows[0][HEADERS[17]], Decimal(100))
        # Le même Id reste distinct selon l'exercice ; une ligne hors cadrage reste exportée.
        self.assertEqual(rows[0][HEADERS[12]], "Comptabilisé")
        raws = [
            fixtures.atlas("same", **{"Année": year, "Statut BAP": "Prévision"})
            for year in (2025, 2026)
        ]
        campaign = self.load(inventory=raws, proposals=[])
        _, rows = self.run_export(campaign)
        self.assertEqual([r[HEADERS[1]] for r in rows], [Decimal(2025), Decimal(2026)])
        self.assertEqual([r[HEADERS[30]] for r in rows], ["same", "same"])

    def test_project_amount_policy_changes_q_only(self):
        raw = fixtures.atlas(**{"Total charges projet (€)": "120", "Total charges SAGE (€)": "100"})
        campaign = self.load(inventory=[raw], proposals=[], amount_field="total_project_charges")
        observation = campaign.inventory.get()
        correct_inventory(
            observation.pk,
            self.user,
            reason="AMOUNT",
            amount="90",
            comment="Correction de Q",
            expected_version=observation.business_version,
        )
        _, rows = self.run_export(campaign)
        self.assertEqual(
            (rows[0][HEADERS[16]], rows[0][HEADERS[17]], rows[0][HEADERS[18]]), (90, None, None)
        )
        self.assertEqual(campaign.inventory.get().data["total_sage_charges"], "100.00")

    def test_automatic_residual_gap_uses_effective_decision_for_both_reported_ids(self):
        from projects.models import Project, ProjectPortfolio

        project = Project.objects.create(code="23REX0C068", label="Projet synthétique")
        ProjectPortfolio.objects.create(user=self.user, project=project)
        raws = [
            fixtures.atlas(identifier, **{
                "Code projet": project.code, "Total charges projet (€)": "332.6705",
            })
            for identifier in ("1586799", "1586792")
        ]
        campaign = self.load(inventory=raws, proposals=[
            fixtures.proposal(
                [raw], key=raw["Id"], project=project.code, sage_total="332.66",
                evidence=[{"id": raw["Id"], "rows": [{
                    "Numéro pièce": f"D-{raw['Id']}", "Date comptable": "2026-12-16",
                }]}],
                auto_validation={"source": "AUTO", "rule": "MATCH_AMOUNT", "state": "VALIDATED"},
            ) for raw in raws
        ])
        snapshots = list(campaign.inventory.order_by("pk").values("data", "jdd_source"))
        self.assertEqual(
            list(campaign.reviews.values_list("decision__validation_source", flat=True)),
            ["AUTO", "AUTO"],
        )
        _, rows = self.run_export(campaign, projects=(project.code,))
        self.assertEqual({r[HEADERS[30]] for r in rows}, {"1586799", "1586792"})
        for row in rows:
            self.assertEqual(row[HEADERS[12]], "Comptabilisé")
            self.assertEqual(row[HEADERS[17]], Decimal("332.66"))
            self.assertEqual(row[HEADERS[18]], Decimal("0.01"))
            self.assertEqual(row[HEADERS[14]], f"D-{row[HEADERS[30]]}")
            self.assertEqual(str(row[HEADERS[13]]), "2026-12-16")
        self.assertEqual(
            list(campaign.inventory.order_by("pk").values("data", "jdd_source")), snapshots
        )

    def test_ineffective_proposals_clear_export_but_preserve_atlas_accounting_information(self):
        raw = fixtures.atlas(**{
            "Total charges SAGE (€)": "35", "N° pièce SAGE": "ATLAS-ORIGINE",
            "Date comptable": "2026-01-02",
        })
        campaign = self.load(inventory=[raw], proposals=[fixtures.proposal([raw])])
        source = list(campaign.inventory.values("data", "jdd_source"))
        _, baseline = self.run_export(campaign)
        self.assertEqual(baseline[0][HEADERS[12]], "Envoyé SAGE")
        self.assertTrue(all(baseline[0][HEADERS[i]] is None for i in (13, 14, 17, 18)))
        self.validate(state="REJECTED")
        _, rejected = self.run_export(campaign)
        self.assertEqual(rejected, baseline)
        self.validate()
        line = LineReview.objects.select_related("group", "transaction__project", "campaign").get()
        reopen_review(
            line.pk, self.user, version=line.version, group_version=line.group.version,
            source=signature(line), comment="Révocation synthétique",
        )
        _, revoked = self.run_export(campaign)
        self.assertEqual(revoked, baseline)
        self.validate()
        LineReview.objects.filter(pk=line.pk).update(source_signature="perimee")
        from .business import recalculate

        recalculate(campaign, set(campaign.global_controls.values_list("key", flat=True)))
        _, stale = self.run_export(campaign)
        self.assertEqual(stale, baseline)
        self.assertEqual(list(campaign.inventory.values("data", "jdd_source")), source)

    def test_incomplete_accounted_zero_and_duplicate_keep_their_decisions(self):
        from django.db import transaction

        fields = (
            "data", "jdd_source", "adjustment__reason", "adjustment__amount",
            "adjustment__version",
        )
        for reason in ("AMOUNT", "DUPLICATE"):
            with self.subTest(reason=reason), transaction.atomic():
                raw = fixtures.atlas(**{"Statut BAP": "Comptabilisé"})
                campaign = self.load(inventory=[raw], proposals=[])
                observation = campaign.inventory.get()
                correct_inventory(
                    observation.pk, self.user, reason=reason,
                    amount="0" if reason == "AMOUNT" else None,
                    comment="Neutralisation explicite", expected_version=observation.business_version,
                )
                before = list(campaign.inventory.values(*fields))
                _, rows = self.run_export(campaign)
                self.assertEqual(rows[0][HEADERS[12]], "Comptabilisé")
                self.assertEqual(rows[0][HEADERS[16]], Decimal(100))
                self.assertEqual(rows[0][HEADERS[17]], Decimal(0))
                self.assertIn(rows[0][HEADERS[14]], (None, ""))
                self.assertIsNone(rows[0][HEADERS[13]])
                self.assertEqual(list(campaign.inventory.values(*fields)), before)
                transaction.set_rollback(True)

    def test_unknown_accounting_is_not_a_certified_zero(self):
        raw = fixtures.atlas(**{"Statut BAP": "Comptabilisé"})
        campaign = self.load(inventory=[raw], proposals=[])
        service, rows = self.run_export(campaign)
        self.assertIsNone(rows[0][HEADERS[17]])
        self.assertEqual(service.summary.total_rows, 1)
        self.assertEqual(service.summary.comparisons["P"]["status"], "unavailable")
        self.assertEqual(service.summary.total_comparison["status"], "unavailable")
        self.assertIsNone(service.summary.total_comparison["retained_atlas"])


class LinkedReconstitutionTests(TestCase):
    setUp = fixtures.CampaignTests.setUp
    bundle = fixtures.CampaignTests.bundle
    load = group_fixtures.GroupReviewTests.load
    run_export = ReconstitutionTests.run_export

    def checked_export(self, campaign):
        original = Reconstruction._atlas_row

        def guarded(service, observation, context):
            with CaptureQueriesContext(connection) as captured:
                result = original(service, observation, context)
            self.assertEqual(len(captured), 0)
            return result

        with patch.object(Reconstruction, "_atlas_row", guarded):
            return self.run_export(campaign)

    def test_exact_individual_shares_60_40_and_cancel(self):
        line = self.load(amounts=("60", "40"), proof_amounts=("100",), lot2=True)
        campaign = line.campaign
        entry = campaign.sage_inventory.get()
        snapshot = list(campaign.inventory.order_by("pk").values("data", "jdd_source"))
        for identifier, amount in (("1", "60"), ("2", "40")):
            observation = campaign.inventory.get(source_id=identifier)
            confirm_inventory_link(
                observation.pk,
                self.user,
                entry_ids=[entry.pk],
                amounts={str(entry.pk): amount},
                comment="Part vérifiée",
                expected_version=observation.business_version,
            )
            if identifier == "1":
                _, mixed = self.run_export(campaign)
                self.assertEqual(
                    [r[HEADERS[12]] for r in mixed], ["Comptabilisé", "Envoyé SAGE"]
                )
        service, rows = self.run_export(campaign)
        self.assertEqual([r[HEADERS[17]] for r in rows], [Decimal(60), Decimal(40)])
        self.assertEqual([r[HEADERS[12]] for r in rows], ["Comptabilisé"] * 2)
        self.assertEqual(
            list(campaign.inventory.order_by("pk").values("data", "jdd_source")), snapshot
        )
        self.checked_export(campaign)
        self.assertEqual(service.summary.comparisons["P"]["retained_atlas"], Decimal(100))
        observation = campaign.inventory.get(source_id="1")
        cancel_inventory_link(
            observation.pk, self.user, expected_version=observation.business_version
        )
        _, rows = self.run_export(campaign)
        self.assertIsNone(rows[0][HEADERS[17]])
        self.assertEqual(rows[1][HEADERS[17]], 40)
        self.assertEqual([r[HEADERS[12]] for r in rows], ["Envoyé SAGE", "Comptabilisé"])

    def test_partial_and_signed_gap_validations_preserve_other_exported_values(self):
        from django.db import transaction

        for amount in ("60", "99.99", "120"):
            with self.subTest(sage=amount), transaction.atomic():
                line = self.load(amounts=("100",), proof_amounts=(amount,), lot2=True)
                _, before = self.run_export(line.campaign)
                self.assertEqual(before[0][HEADERS[12]], "Envoyé SAGE")
                fixtures.CampaignTests.validate(self, line=line, amount=amount)
                _, rows = self.run_export(line.campaign)
                self.assertEqual(rows[0][HEADERS[12]], "Comptabilisé")
                self.assertEqual(rows[0][HEADERS[17]], Decimal(amount))
                self.assertEqual(rows[0][HEADERS[18]], Decimal("100") - Decimal(amount))
                self.assertEqual(rows[0][HEADERS[14]], "D")
                self.assertEqual(str(rows[0][HEADERS[13]]), "2026-01-01")
                self.assertEqual(tuple(rows[0]), HEADERS)
                # Cas indépendants : ne pas déclencher une reprise intercampagnes.
                transaction.set_rollback(True)

    def test_two_pieces_preserve_one_row_and_common_attributes(self):
        sources = [fixtures.atlas()]
        proofs = [
            {
                "Projet": "P",
                "Numéro pièce": document,
                "Date comptable": day,
                "Journal": "ACH",
                "Charges (Dépenses)": amount,
                "N° de ligne comptable": str(index),
                "N° de ligne Analytique": "1",
            }
            for index, (document, day, amount) in enumerate(
                (("D30", "2026-01-01", "30"), ("D70", "2026-01-02", "70")), 1
            )
        ]
        path = self.bundle(
            inventory=sources,
            proposals=[fixtures.proposal(sources, evidence=[{"id": "parts", "rows": proofs}])],
        )
        import_bundle(path)
        campaign = Campaign.objects.get(is_current=True)
        observation = campaign.inventory.get()
        confirm_inventory_link(
            observation.pk,
            self.user,
            entry_ids=list(campaign.sage_inventory.values_list("pk", flat=True)),
            comment="Deux pièces vérifiées",
            expected_version=observation.business_version,
        )
        _, rows = self.run_export(campaign)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][HEADERS[17]], 100)
        self.assertEqual(rows[0][HEADERS[12]], "Comptabilisé")
        self.assertIsNone(rows[0][HEADERS[13]])
        self.assertIsNone(rows[0][HEADERS[14]])
        self.assertIn("part 30", rows[0][HEADERS[20]])
        self.assertIn("part 70", rows[0][HEADERS[20]])

    def test_collective_validation_uses_each_part(self):
        from .group_review import confirm_group

        line = self.load(amounts=("60", "40"), lot2=True)
        proposal, assignments = group_fixtures.GroupReviewTests.proposal(self, line)
        confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments)
        _, rows = self.checked_export(line.campaign)
        self.assertEqual([r[HEADERS[17]] for r in rows], [Decimal(60), Decimal(40)])
        self.assertEqual([r[HEADERS[12]] for r in rows], ["Comptabilisé"] * 2)

    def test_tolerated_assignment_difference_reads_confirmed_effect_without_arbitration(self):
        line = self.load(amounts=("60", "40"), proof_amounts=("100",), lot2=True)
        campaign = line.campaign
        entry = campaign.sage_inventory.get()
        observation = campaign.inventory.get(source_id="1")
        confirm_inventory_link(
            observation.pk,
            self.user,
            entry_ids=[entry.pk],
            amounts={str(entry.pk): "59.99"},
            comment="Part dans la tolérance métier",
            expected_version=observation.business_version,
        )
        before = list(campaign.reviews.values("decision"))
        _, rows = self.checked_export(campaign)
        self.assertEqual(rows[0][HEADERS[17]], Decimal("59.99"))
        self.assertEqual(rows[0][HEADERS[16]], Decimal(60))
        self.assertEqual(observation.inventory_match.amount, Decimal(60))
        self.assertEqual(list(campaign.reviews.values("decision")), before)


class SalaryReconstitutionTests(TestCase):
    setUp = salary_fixtures.SalaryFocusTests.setUp
    new_campaign = salary_fixtures.SalaryFocusTests.new_campaign
    sage = salary_fixtures.SalaryFocusTests.sage
    controls = salary_fixtures.SalaryFocusTests.controls
    assessment = salary_fixtures.SalaryFocusTests.assessment
    generate = salary_fixtures.SalaryFocusTests.generate
    run_export = ReconstitutionTests.run_export

    def test_active_modified_frozen_review_and_deleted_ods(self):
        from .accounting import refresh_project
        from .salary_actions import change_line, line_token

        entry = self.sage(amount="-100.123456789")
        _, rows = self.run_export(self.campaign)
        self.assertEqual(rows, [])  # Une écriture SAGE seule ne crée aucune ligne.
        line, _ = self.generate(entry)
        service, rows = self.run_export(self.campaign)
        self.assertEqual(service.summary.generated_rows, 1)
        self.assertIsNone(rows[0][HEADERS[30]])
        self.assertEqual(rows[0][HEADERS[12]], "Comptabilisé")
        self.assertEqual(rows[0][HEADERS[16]], Decimal("-100.123456789"))
        self.assertEqual(rows[0][HEADERS[17]], Decimal("-100.123456789"))
        self.assertEqual(rows[0][HEADERS[14]], entry.document)
        self.assertEqual(str(rows[0][HEADERS[13]]), entry.data["entry"]["date"])
        contribution = SalaryContribution.objects.get(line=line, campaign=self.campaign)
        change_line(
            self.user, line.pk, line_token(line, self.campaign, contribution), "EDIT", amount="-90"
        )
        line.refresh_from_db()
        service, rows = self.run_export(self.campaign)
        self.assertEqual(rows[0][HEADERS[16]], Decimal(-90))
        self.assertEqual(rows[0][HEADERS[17]], Decimal(-90))
        # Le moteur conserve la contribution à réexaminer après changement réel.
        entry.data["entry"]["amount"] = "-120"
        entry.amount = Decimal(-120)
        entry.save(update_fields=["data", "amount"])
        self.controls("P")
        refresh_project(self.campaign, "P")
        service, rows = self.run_export(self.campaign)
        self.assertEqual(service.summary.review_rows, 1)
        self.assertEqual(rows[0][HEADERS[12]], "Comptabilisé")
        self.assertEqual(rows[0][HEADERS[16]], Decimal(-90))
        self.assertEqual(rows[0][HEADERS[17]], Decimal(-90))
        self.assertEqual(str(rows[0][HEADERS[13]]), entry.data["entry"]["date"])
        self.assertEqual(rows[0][HEADERS[14]], entry.document)
        contribution = SalaryContribution.objects.get(line=line, campaign=self.campaign)
        change_line(self.user, line.pk, line_token(line, self.campaign, contribution), "DELETE")
        service, rows = self.run_export(self.campaign)
        self.assertEqual(rows, [])
        self.assertEqual(service.summary.generated_rows, 0)


class OdgReconstitutionTests(TestCase):
    setUp = odg_fixtures.OdgTests.setUp
    source = odg_fixtures.OdgTests.source
    entry = odg_fixtures.OdgTests.entry
    activate = odg_fixtures.OdgTests.activate
    run_export = ReconstitutionTests.run_export

    def test_group_balance_never_invents_individual_amounts_or_documents(self):
        from .accounting import refresh_project

        self.source(id="A", amount="60", document="ODG-A")
        second = self.source(id="B", amount="40", document="ODG-B")
        self.entry(amount="100", document="ODG-X")
        self.activate()
        refresh_project(self.campaign, "P")
        self.assertTrue(
            any(
                (row.current_data or row.data).get("odg")
                for row in self.campaign.global_controls.all()
            )
        )
        service, rows = self.run_export(self.campaign)
        self.assertEqual([r[HEADERS[17]] for r in rows], [Decimal(60), Decimal(40)])
        self.assertEqual([r[HEADERS[14]] for r in rows], ["ODG-A", "ODG-B"])
        self.assertEqual(service.summary.total_comparison["accounting_atlas"], Decimal(100))
        # Le groupe figé conserve son total, mais une part n'est plus établissable.
        self.campaign.inventory.filter(pk=second.pk).update(
            data={**second.data, "total_sage_charges": None}
        )
        with self.assertRaises(ReconstructionBlocked) as error:
            self.run_export(self.campaign)
        self.assertEqual(error.exception.code, "odg_distribution")
        self.assertEqual(error.exception.observation, second.pk)
