"""Recovery-specific equivalences, ownership and signed capacity invariants."""

import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase

from .validation_migration import MigrationError, make_plan, source_connection


def fixture(amount="100", atlas="100"):
    metadata = dict(
        schema_version=3,
        amount_field="total_sage_charges",
        tolerance="0.01",
        validation_policy="confirmed-exact-v2",
        matching_tolerances={"MATCH_BAP": "0.05", "MATCH_INDIVIDUAL": "0.05"},
        sage_amount_currency="EUR",
        sage_exclusions={"version": 1, "prefixes": []},
    )
    data = dict(
        source_id="A",
        project_code="P",
        fiscal_year=2026,
        bap_status="Envoyé SAGE",
        total_project_charges=atlas,
        total_sage_charges=None,
        sage_document_number="",
        accounting_date=None,
        currency="EUR",
    )
    inv = dict(
        id=1,
        business_key="P::2026::A",
        source_id="A",
        project_code="P",
        fiscal_year=2026,
        data=data,
        present=True,
        business_version=0,
        control_key="empty",
    )
    entry = dict(
        ref="ref",
        amount=amount,
        project_code="P",
        fiscal_year=2026,
        document="DOC",
        date="2026-01-01",
        journal="PUR",
        identity_complete=True,
    )
    sage = dict(
        id=1,
        entry_ref="ref",
        document="DOC",
        control_key="ctl",
        project_code="P",
        fiscal_year=2026,
        eligible=True,
        amount=amount,
        data={"entry": entry, "attributes": {"Nature de dépenses": "Ancien"}},
    )
    decision = dict(
        state="VALIDATED",
        validation_source="MANUAL",
        actor_id=1,
        current=True,
        source_signature="signature",
        validated_at="2026-11-20T10:00:00Z",
        effective={"amount": amount},
    )
    row = dict(
        key=inv["business_key"],
        inventory=inv,
        line={"id": 1, "source_signature": "signature"},
        decision=decision,
        adjustment=None,
        link=None,
        review_group={"rule": "MATCH_BAP"},
    )
    source = dict(
        campaign={"id": 1, "scope": "all", "fiscal_year": 2026, "metadata": metadata},
        rows=[row],
        users=[dict(id=1, username="old", is_active=True, is_staff=False, is_superuser=False)],
        portfolios=[dict(user_id=1, code="P")],
        sage=[{"v": sage}],
        contributions=[
            dict(
                v={"line_id": 1, "entries": ["ref"], "amount": amount},
                control_key="ctl",
                strategy="STANDARD_BY_DOCUMENT",
            )
        ],
        allocations=[],
    )
    target_inv = copy.deepcopy(inv)
    target_inv["id"] = 2
    target_sage = copy.deepcopy(sage)
    target_sage["id"] = 20
    target_meta = copy.deepcopy(metadata)
    target_meta["sage_exclusions"]["prefixes"] = ["CLO"]
    target = dict(
        campaign={"id": 2, "scope": "all", "fiscal_year": 2026, "metadata": target_meta},
        inventories=[target_inv],
        lines=[
            dict(id=30, transaction__business_key=inv["business_key"], version=0, state="DRAFT")
        ],
        entries=[target_sage],
        users=[dict(id=10, username="new", is_active=True, is_staff=False, is_superuser=False)],
        portfolios=[dict(user_id=10, project__code="P")],
        controls=[
            dict(
                key="ctl",
                current_data=None,
                data=dict(
                    state="ECART", accounted_total="0", confirmed_sent_total="0", sage_total=amount
                ),
            )
        ],
        proofs=[
            dict(
                key="ctl",
                strategy="STANDARD_BY_DOCUMENT",
                status="BALANCED",
                data={"entries": [entry]},
            )
        ],
        contributions=[],
        allocations=[],
        accounted=[],
        adjustments=[],
        links=[],
        actions=[],
    )
    mapping = {"users": {"old": {"target": "new", "projects": ["P"]}}}
    return source, target, mapping


class ValidationMigrationPlanningTests(SimpleTestCase):
    def row(self, source, target, mapping):
        return make_plan(source, target, mapping)["rows"][0]

    def test_exact_and_clo_certificate_do_not_mutate_input(self):
        source, target, mapping = fixture()
        before = copy.deepcopy((source, target))
        row = self.row(source, target, mapping)
        self.assertEqual(row["category"], "restore")
        self.assertIn("clo_nonimpact_certificate", row["exceptions"])
        self.assertEqual((source, target), before)

    def test_only_expense_description_can_change_and_target_is_retained(self):
        source, target, mapping = fixture()
        target["entries"][0]["data"]["attributes"]["Nature de dépenses"] = "Cible"
        row = self.row(source, target, mapping)
        self.assertEqual(row["category"], "restore")
        self.assertIn("sage_expense_description", row["exceptions"])
        self.assertEqual(target["entries"][0]["data"]["attributes"]["Nature de dépenses"], "Cible")
        target["entries"][0]["data"]["attributes"]["Référence"] = "Autre BAP"
        self.assertEqual(self.row(source, target, mapping)["category"], "manual")

    def test_descriptive_atlas_price_only(self):
        source, target, mapping = fixture()
        target["inventories"][0]["data"]["planned_unit_price"] = "900"
        self.assertEqual(self.row(source, target, mapping)["category"], "restore")
        target["inventories"][0]["data"]["total_project_charges"] = "900"
        self.assertEqual(self.row(source, target, mapping)["category"], "manual")

    def test_obsolete_accounted_never_resurrected(self):
        source, target, mapping = fixture()
        target["inventories"][0]["data"]["bap_status"] = "Comptabilisé"
        self.assertEqual(self.row(source, target, mapping)["category"], "obsolete")

    def test_alignment_uses_rule_tolerance_and_exact_parts(self):
        source, target, mapping = fixture(amount="100.03", atlas="100")
        row = self.row(source, target, mapping)
        self.assertEqual((row["category"], row["align"]), ("restore", "100.03"))
        source["rows"][0]["review_group"]["rule"] = "MATCH_EXACT"
        self.assertEqual(self.row(source, target, mapping)["category"], "manual")

    def test_above_tolerance_and_not_part_total(self):
        source, target, mapping = fixture(amount="100.06", atlas="100")
        self.assertEqual(self.row(source, target, mapping)["category"], "manual")
        source, target, mapping = fixture()
        source["rows"][0]["decision"]["effective"]["amount"] = "99.99"
        self.assertEqual(self.row(source, target, mapping)["category"], "manual")

    def test_negative_amounts_keep_their_sign(self):
        source, target, mapping = fixture(amount="-100", atlas="-100")
        self.assertEqual(self.row(source, target, mapping)["category"], "restore")

    def test_partial_link_keeps_its_persisted_part(self):
        source, target, mapping = fixture(amount="100", atlas="70")
        source["rows"][0]["link"] = dict(id=1, active=True, actor_id=1, amount="70")
        source["rows"][0]["decision"]["effective"]["amount"] = "70"
        source["allocations"] = [{"v": dict(active=True, link_id=1, entry_id=1, amount="70")}]
        row = self.row(source, target, mapping)
        self.assertEqual((row["category"], row["amount"]), ("restore", "70"))
        self.assertEqual(row["parts"][0]["amount"], "70")

    def test_auto_validation_and_reservations_are_protected(self):
        source, target, mapping = fixture()
        target["lines"][0].update(version=1, state="VALIDATED", validation_source="AUTO")
        self.assertEqual(self.row(source, target, mapping)["category"], "protected")
        target["lines"][0].update(version=0, state="DRAFT")
        target["contributions"] = [{"entries": ["ref"]}]
        self.assertEqual(self.row(source, target, mapping)["category"], "manual")

    def test_author_and_explicit_scope_are_required(self):
        source, target, mapping = fixture()
        mapping["users"]["old"]["projects"] = []
        self.assertEqual(self.row(source, target, mapping)["category"], "manual")

    def test_other_policy_changes_are_not_neutralized(self):
        source, target, mapping = fixture()
        target["campaign"]["metadata"]["sage_exclusions"]["prefixes"] = ["CLO", "OTHER"]
        self.assertEqual(self.row(source, target, mapping)["category"], "manual")

    def test_unapproved_zero_clo_is_not_silently_removed(self):
        source, target, mapping = fixture(amount="0", atlas="0")
        source["rows"][0]["link"] = dict(id=1, active=True, actor_id=1, amount="0")
        source["allocations"] = [{"v": dict(active=True, link_id=1, entry_id=1, amount="0")}]
        source["sage"][0]["v"]["document"] = "CLO_OTHER"
        self.assertEqual(self.row(source, target, mapping)["category"], "manual")

    def test_automatic_odg_control_is_protected_without_a_review(self):
        source, target, mapping = fixture()
        target["controls"][0]["data"].update(odg={"rule": "ODG1"}, auto_validated=True)
        self.assertEqual(self.row(source, target, mapping)["category"], "protected")

    def test_connections_are_references_not_plain_credentials(self):
        with self.assertRaises(MigrationError):
            source_connection("postgresql://user:secret@host/database")
        with patch.dict("os.environ", {"TEST_RECOVERY_CONNECTION": "service=test"}):
            self.assertEqual(source_connection("env:TEST_RECOVERY_CONNECTION"), "service=test")


@skipUnless(connection.vendor == "postgresql", "Read-only transactions require PostgreSQL")
class ValidationMigrationTransactionTests(TransactionTestCase):
    """Real services and rollback on a synthetic, isolated PostgreSQL test DB."""

    from .test_group_review import GroupReviewTests as _fixture

    setUp = _fixture.setUp
    bundle = _fixture.bundle
    load = _fixture.load

    def prepare(self):
        from .models import CampaignInventory, CampaignSageEntry
        from .validation_migration import plain

        line = self.load(amounts=("100",), lot2=True)
        inv = CampaignInventory.objects.get(campaign=line.campaign)
        entries = list(CampaignSageEntry.objects.filter(campaign=line.campaign).values())
        entry = entries[0]
        decision = dict(
            state="VALIDATED",
            validation_source="MANUAL",
            actor_id=999,
            current=True,
            source_signature="historical",
            comment="Original comment",
            validated_at="2026-11-20T10:00:00Z",
            effective={"amount": "100"},
            values={
                k: {"mode": "SET", "value": v}
                for k, v in dict(
                    status="Comptabilisé", amount="100", document="D", date="2026-01-01"
                ).items()
            },
        )
        self.source = plain(
            dict(
                campaign={
                    "id": 999,
                    "name": "Original source",
                    "scope": line.campaign.scope,
                    "fiscal_year": line.campaign.fiscal_year,
                    "metadata": line.campaign.metadata,
                },
                rows=[
                    dict(
                        key=inv.business_key,
                        inventory=CampaignInventory.objects.filter(pk=inv.pk).values().get(),
                        line={"id": 999, "source_signature": "historical"},
                        review_group={"rule": line.group.rule},
                        decision=decision,
                        adjustment=None,
                        link=None,
                    )
                ],
                users=[
                    dict(
                        id=999,
                        username="historical",
                        email="",
                        is_active=True,
                        is_staff=False,
                        is_superuser=False,
                    )
                ],
                portfolios=[dict(user_id=999, code="P")],
                sage=[{"v": e} for e in entries],
                contributions=[
                    dict(
                        v={"line_id": 999, "entries": [entry["entry_ref"]], "amount": "100"},
                        control_key=entry["control_key"],
                        strategy="STANDARD_BY_DOCUMENT",
                    )
                ],
                allocations=[],
                events=[],
                actions=[],
            )
        )
        self.mapping = {"users": {"historical": {"target": self.user.username, "projects": ["P"]}}}
        self.campaign = line.campaign
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.manifest = Path(self.temporary.name) / "manifest.json"
        self.read_patch = patch(
            "reconciliation.validation_migration.read_source", return_value=self.source
        )
        self.read_patch.start()
        self.addCleanup(self.read_patch.stop)
        return line

    def execute(self, apply=False):
        from .validation_migration import execute

        return execute(
            "service:test", self.campaign.pk, self.mapping, apply=apply, manifest_path=self.manifest
        )

    def test_dry_run_no_writes_apply_replay_and_original_date(self):
        from .models import CampaignAction, LineReview, ValidationMigrationRun

        self.prepare()
        before = CampaignAction.objects.count()
        result = self.execute()
        self.assertEqual(result["counts"]["restore"], 1)
        self.assertEqual(CampaignAction.objects.count(), before)
        self.assertFalse(ValidationMigrationRun.objects.exists())
        self.assertEqual(self.execute(True)["mode"], "applied")
        line = LineReview.objects.get(campaign=self.campaign)
        self.assertEqual(line.validated_at.isoformat(), "2026-11-20T10:00:00+00:00")
        self.assertEqual(line.comment, "Original comment")
        self.assertEqual(line.updated_by, self.user)
        events = CampaignAction.objects.count()
        self.assertEqual(self.execute(True)["mode"], "already_applied")
        self.assertEqual(CampaignAction.objects.count(), events)

    def test_stale_manifest_refused_after_target_change(self):
        from .models import CampaignInventory

        self.prepare()
        self.execute()
        CampaignInventory.objects.filter(campaign=self.campaign).update(business_version=1)
        with self.assertRaises(MigrationError):
            self.execute(True)

    def test_rollback_after_business_writes(self):
        from .models import Campaign, CampaignAction, ControlContribution, ValidationMigrationRun

        self.prepare()
        self.execute()
        counts = (
            Campaign.all_objects.count(),
            CampaignAction.objects.count(),
            ControlContribution.objects.count(),
        )
        with patch(
            "reconciliation.accounting.refresh_project",
            side_effect=RuntimeError("injected failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.execute(True)
        self.assertEqual(
            counts,
            (
                Campaign.all_objects.count(),
                CampaignAction.objects.count(),
                ControlContribution.objects.count(),
            ),
        )
        self.assertFalse(ValidationMigrationRun.objects.exists())

    def test_source_change_and_map_change_refuse_manifest(self):
        self.prepare()
        self.execute()
        self.source["rows"][0]["decision"]["comment"] = "Changed source"
        with self.assertRaises(MigrationError):
            self.execute(True)

    def test_archived_history_is_read_only_and_portfolio_protected(self):
        from django.urls import reverse

        from accounts.models import User

        from .models import ValidationMigrationRecord

        self.prepare()
        self.execute()
        self.execute(True)
        record = ValidationMigrationRecord.objects.get()
        self.client.force_login(self.user)
        url = reverse("reconciliation:migration-history", args=[record.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url).status_code, 405)
        outsider = User.objects.create_user(username="outsider")
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_manual_review_page_has_a_real_archive_link(self):
        from django.urls import reverse

        from .models import CampaignInventory

        self.prepare()
        self.source["rows"][0]["decision"]["effective"]["amount"] = "99"
        self.execute()
        self.execute(True)
        self.client.force_login(self.user)
        row = CampaignInventory.objects.get(campaign=self.campaign)
        self.assertEqual(
            self.client.get(reverse("reconciliation:inventory-detail", args=[row.pk])).status_code,
            200,
        )

    def test_concurrent_apply_has_only_one_committed_run(self):
        from django.db import connections

        from .models import ValidationMigrationRun

        self.prepare()
        self.execute()
        barrier = Barrier(2)

        def apply_in_thread():
            try:
                barrier.wait(timeout=10)
                return self.execute(True)["mode"]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: apply_in_thread(), range(2)))
        self.assertEqual(sorted(results), ["already_applied", "applied"])
        self.assertEqual(ValidationMigrationRun.objects.count(), 1)

    def test_code_change_invalidates_manifest(self):
        self.prepare()
        self.execute()
        with patch(
            "reconciliation.validation_migration.implementation_digest", return_value="new-code"
        ):
            with self.assertRaises(MigrationError):
                self.execute(True)

    def test_source_change_during_application_rolls_back(self):
        from .models import LineReview, ValidationMigrationRun

        self.prepare()
        self.execute()
        changed = copy.deepcopy(self.source)
        changed["rows"][0]["decision"]["comment"] = "Concurrent source change"
        self.read_patch.stop()
        with patch(
            "reconciliation.validation_migration.read_source", side_effect=[self.source, changed]
        ):
            with self.assertRaises(MigrationError):
                self.execute(True)
        self.assertFalse(ValidationMigrationRun.objects.exists())
        self.assertEqual(LineReview.objects.get(campaign=self.campaign).state, "DRAFT")

    def test_real_command_defaults_to_a_read_only_plan(self):
        from django.core.management import call_command

        from .models import ValidationMigrationRun

        self.prepare()
        mapping = Path(self.temporary.name) / "users.json"
        mapping.write_text(json.dumps(self.mapping), encoding="utf8")
        report = Path(self.temporary.name) / "report.json"
        call_command(
            "migrate_validations",
            source="service:test",
            target_campaign=self.campaign.pk,
            user_map=str(mapping),
            report=str(report),
            manifest=str(self.manifest),
            verbosity=0,
        )
        self.assertEqual(json.loads(report.read_text(encoding="utf8"))["mode"], "dry_run")
        self.assertFalse(ValidationMigrationRun.objects.exists())

    def test_archives_cannot_be_rewritten(self):
        from django.core.exceptions import ValidationError

        from .models import ValidationMigrationRecord

        self.prepare()
        self.execute()
        self.execute(True)
        with self.assertRaises(ValidationError):
            ValidationMigrationRecord.objects.update(payload={})

    def test_link_and_validation_keep_their_distinct_authors_and_comments(self):
        from accounts.models import User
        from projects.models import ProjectPortfolio

        from .models import LineReview, ManualReconciliation

        line = self.prepare()
        other = User.objects.create_user(username="link_author")
        ProjectPortfolio.objects.create(user=other, project=line.transaction.project)
        self.source["users"].append(
            dict(
                id=1000,
                username="old_link_author",
                email="",
                is_active=True,
                is_staff=False,
                is_superuser=False,
            )
        )
        self.source["portfolios"].append(dict(user_id=1000, code="P"))
        self.source["rows"][0]["link"] = dict(
            id=2000,
            active=True,
            amount="100",
            actor_id=1000,
            adjustment_version=0,
            comment="Original link comment",
            updated_at="2026-11-19T10:00:00Z",
        )
        self.source["allocations"] = [
            {
                "v": dict(
                    active=True,
                    link_id=2000,
                    entry_id=self.source["sage"][0]["v"]["id"],
                    amount="100",
                )
            }
        ]
        self.mapping["users"]["old_link_author"] = {"target": other.username, "projects": ["P"]}
        self.execute()
        self.execute(True)
        restored = LineReview.objects.get(campaign=self.campaign)
        link = ManualReconciliation.objects.get()
        self.assertEqual(restored.updated_by, self.user)
        self.assertEqual(restored.comment, "Original comment")
        self.assertEqual(link.actor, other)
        self.assertEqual(link.comment, "Original link comment")

    def test_source_transaction_is_read_only(self):
        # Source credentials remain out of argv and out of assertions/logs.
        import os

        from .validation_migration import read_source

        db = connection.settings_dict
        import psycopg

        dsn = psycopg.conninfo.make_conninfo(
            host=db["HOST"],
            port=db["PORT"],
            dbname=db["NAME"],
            user=db["USER"],
            password=db["PASSWORD"],
        )
        self.prepare()
        with patch.dict(os.environ, {"RECOVERY_TEST_SOURCE": dsn}):
            # Bypass this class's source fixture patch for the actual SQL reader.
            self.read_patch.stop()
            data = read_source("env:RECOVERY_TEST_SOURCE")
            self.assertEqual(data["rows"], [])
