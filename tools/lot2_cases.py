"""Mini-campagnes communes référence/candidat ; barrières SQL réelles, aucun service simulé."""

import copy
import io
import json
import os
import re
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from accounts.models import User
from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection, models, transaction
from django.test import TestCase
from django.urls import reverse
from projects.models import ProjectPortfolio
from reconciliation.business import correct_inventory
from reconciliation.models import (
    Campaign,
    CampaignAction,
    CampaignInventory,
    CampaignSageEntry,
    ControlContribution,
    LineReview,
    ManualAllocation,
    SalaryEvent,
)

from reconciliation import test_intercampaign as inter_fixtures
from reconciliation import test_odg as odg_fixtures
from reconciliation import test_partial_allocation as part_fixtures
from reconciliation import test_salary_focus as salary_fixtures


def modern():
    return any(m.__name__ == "HistorySource" for m in apps.get_models())


def emit(name, data):
    path = Path(os.environ["LOT1BIS_ARTIFACTS"]) / (name + ".json")
    path.write_text(
        json.dumps(data, ensure_ascii=False, default=str, sort_keys=True, indent=2),
        encoding="utf-8",
    )


def business_state():
    current = Campaign.objects.get(is_current=True)
    lines = list(
        LineReview.objects.select_related(
            "transaction__project", "group", "campaign", "inventory_link"
        )
    )
    from reconciliation.review import effective, is_current

    return {
        "validation_dates": [
            (r.transaction.business_key, r.validated_at)
            for r in sorted(lines, key=lambda x: x.transaction.business_key)
        ],
        "correction_dates": list(
            current.inventory.filter(adjustment__isnull=False)
            .order_by("business_key")
            .values("business_key", "adjustment__updated_at", "adjustment__amount")
        ),
        "lines": [
            (
                r.transaction.business_key,
                r.state,
                effective(r),
                is_current(r),
                r.source_signature,
            )
            for r in sorted(lines, key=lambda x: x.transaction.business_key)
        ],
        "parts": list(
            ManualAllocation.objects.filter(active=True, entry__campaign=current)
            .order_by("pk")
            .values("entry__entry_ref", "amount", "link__inventory__business_key")
        ),
        "contributions": list(
            ControlContribution.objects.filter(control__campaign=current)
            .order_by("pk")
            .values("line__transaction__business_key", "amount", "entries")
        ),
        "totals": list(
            current.accounting_projects.order_by("project_code").values(
                "project_code", "atlas", "sage", "gap"
            )
        ),
    }


@contextmanager
def no_old_inventory(campaigns=(), *, all_reads=False):
    """Les valeurs sont substituées uniquement pour inspecter les prédicats, jamais exécutées."""
    if not modern():
        yield
        return
    old = set(campaigns)
    old_inventory = set(
        CampaignInventory.objects.filter(campaign_id__in=old).values_list(
            "pk", flat=True
        )
    )
    old_sage = set(
        CampaignSageEntry.objects.filter(campaign_id__in=old).values_list(
            "pk", flat=True
        )
    )
    old_links = set(
        ManualAllocation.objects.filter(entry__campaign_id__in=old).values_list(
            "link_id", flat=True
        )
    )

    def guard(execute, sql, params, many, context):
        if not sql.lstrip().upper().startswith(("SELECT", "DECLARE")):
            return execute(sql, params, many, context)
        tables = (
            "reconciliation_campaigninventory",
            "reconciliation_campaignsageentry",
        )
        aliases = []
        for table in tables:
            for match in re.finditer(
                r'(?:FROM|JOIN) "' + table + r'"(?: ([A-Z]\d+))?', sql
            ):
                aliases.append((table, match.group(1) or '"' + table + '"'))
        if aliases:
            if all_reads:
                raise AssertionError(
                    "Lecture d’inventaire interdite pour la consultation autonome"
                )
            values = iter(params or ())
            rendered = re.sub(r"%s", lambda _: repr(next(values)), sql)
            for table, alias in aliases:
                for field, forbidden in (
                    ("campaign_id", old),
                    ("id", old_inventory if table == tables[0] else old_sage),
                ):
                    pattern = (
                        re.escape(alias)
                        + r'\."'
                        + field
                        + r'" (?:= (\d+)|IN \(([^)]+)\))'
                    )
                    for match in re.finditer(pattern, rendered):
                        if match.group(2) and "SELECT" in match.group(2).upper():
                            # Une valeur de campagne dans une sous-requête n'est
                            # pas une PK d'inventaire dans une liste littérale.
                            continue
                        ids = {
                            int(x)
                            for x in re.findall(
                                r"\b\d+\b", match.group(1) or match.group(2)
                            )
                        }
                        if ids & forbidden:
                            raise AssertionError(
                                "Lecture ancienne interdite : " + table + "." + field
                            )
            if tables[1] in sql:
                for match in re.finditer(r'\."link_id" IN \(([^)]+)\)', rendered):
                    if {
                        int(x) for x in re.findall(r"\b\d+\b", match.group(1))
                    } & old_links:
                        raise AssertionError(
                            "Jointure allocation vers un ancien inventaire SAGE"
                        )
        return execute(sql, params, many, context)

    with connection.execute_wrapper(guard):
        yield


class AutonomousHistoryTests(TestCase):
    setUp = inter_fixtures.IntercampaignTests.setUp
    bundle = inter_fixtures.IntercampaignTests.bundle
    load = inter_fixtures.IntercampaignTests.load
    individual_request = inter_fixtures.IntercampaignTests.individual_request
    validated = inter_fixtures.IntercampaignTests.validated
    next_campaign = inter_fixtures.IntercampaignTests.next_campaign

    def test_action_zero_author_revision_permissions_and_rollback(self):
        self.validated()
        row = Campaign.objects.get(is_current=True).inventory.get()
        correct_inventory(
            row.pk,
            self.user,
            reason="AMOUNT",
            amount="0.00",
            comment="Justification du zéro conservée",
            expected_version=row.business_version,
        )
        event = CampaignAction.objects.filter(kind="CORRECTION").order_by("-pk").first()
        if not modern():
            return
        from reconciliation.history import read_context

        frozen = read_context(CampaignAction.objects.get(pk=event.pk))
        self.assertTrue(frozen["complete"])
        actor_label = frozen["actor"]["label"]
        self.user.username = "auteur-renomme"
        self.user.save(update_fields=["username"])
        CampaignInventory.objects.filter(pk=row.pk).update(
            data={**row.data, "atlas_label": "Libellé ultérieur"}
        )
        with no_old_inventory(all_reads=True):
            response = self.client.get(
                reverse("reconciliation:history-event", args=["action", event.pk])
            )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, actor_label)
        self.assertContains(response, "Justification du zéro conservée")
        self.assertEqual(
            CampaignAction.objects.get(pk=event.pk).historical_context,
            event.historical_context,
        )
        tampered = CampaignAction.objects.get(pk=event.pk)
        tampered.after = {"retained": "999"}
        with self.assertRaises(ValidationError):
            tampered.save()
        before = CampaignAction.objects.count()
        with self.assertRaises(RuntimeError), transaction.atomic():
            current = CampaignInventory.objects.get(pk=row.pk)
            correct_inventory(
                row.pk,
                self.user,
                reason="AMOUNT",
                amount="10",
                comment="Annulé",
                expected_version=current.business_version,
            )
            raise RuntimeError("rollback témoin")
        self.assertEqual(CampaignAction.objects.count(), before)
        ProjectPortfolio.objects.filter(user=self.user).delete()
        self.assertEqual(
            self.client.get(
                reverse("reconciliation:history-event", args=["action", event.pk])
            ).status_code,
            404,
        )
        # Identifiant explicite du lecteur synthétique : ne décale pas la
        # séquence des auteurs des autres scénarios de référence.
        observer = User.objects.create_user(pk=900000, username="history-reader")
        ProjectPortfolio.objects.create(user=observer, project=self.project)
        self.user.delete()
        self.client.force_login(observer)
        with no_old_inventory(all_reads=True):
            response = self.client.get(
                reverse("reconciliation:history-event", args=["action", event.pk])
            )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, actor_label)
        self.assertIsNone(CampaignAction.objects.get(pk=event.pk).actor_id)

    def test_absence_return_same_then_real_change_without_old_sources(self):
        self.validated()
        old = Campaign.objects.get(is_current=True)
        path = Path(self.folder.name) / "campaign.jsonl"
        original = [
            json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()
        ]
        if modern():
            with no_old_inventory([old.pk]), self.assertRaises(AssertionError):
                list(CampaignInventory.objects.filter(campaign=old))

        def absent(records):
            records[:] = [
                r for r in records if r.get("type") not in ("inventory", "proposal")
            ]

        with no_old_inventory([old.pk]):
            self.next_campaign(absent)

        def returned(records):
            records[:] = copy.deepcopy(original)
            records[0]["name"] = "Retour historique contrôlé"

        with no_old_inventory([old.pk]):
            current = self.next_campaign(returned)
        self.assertEqual(current.inventory.get().adjustment.amount, Decimal(2000))
        self.assertEqual(
            ControlContribution.objects.filter(control__campaign=current).count(), 1
        )
        same = business_state()

        def changed(records):
            for record in records:
                rows = (
                    [record["atlas"]]
                    if record.get("type") == "inventory"
                    else record.get("atlas", [])
                )
                for row in rows:
                    row["Total charges projet (€)"] = "2300"

        with no_old_inventory([old.pk, current.pk]):
            self.next_campaign(changed)
        emit("return-business", {"same": same, "changed": business_state()})

    def test_legacy_backfill_dry_run_and_replay(self):
        self.validated()
        if not modern():
            return
        event = CampaignAction.objects.first()
        models.QuerySet(model=CampaignAction).filter(pk=event.pk).update(
            historical_context={}
        )
        kwargs = {
            "campaign": event.inventory.campaign_id,
            "kind": "action",
            "limit": 1,
            "batch_size": 1,
            "after": event.pk - 1,
        }
        out = io.StringIO()
        call_command("backfill_history_context", stdout=out, **kwargs)
        self.assertEqual(CampaignAction.objects.get(pk=event.pk).historical_context, {})
        call_command(
            "backfill_history_context", apply=True, stdout=io.StringIO(), **kwargs
        )
        frozen = CampaignAction.objects.get(pk=event.pk).historical_context
        self.assertFalse(frozen["complete"])
        self.assertIn("indisponible", frozen["actor"]["label"])
        call_command(
            "backfill_history_context", apply=True, stdout=io.StringIO(), **kwargs
        )
        self.assertEqual(
            CampaignAction.objects.get(pk=event.pk).historical_context, frozen
        )


class ODGHistory(TestCase):
    setUp = odg_fixtures.OdgTests.setUp
    source = odg_fixtures.OdgTests.source
    entry = odg_fixtures.OdgTests.entry
    activate = odg_fixtures.OdgTests.activate

    def test_manual_replacement_protected_before_cascade(self):
        from reconciliation import review_import

        original = review_import.import_bundle

        def guarded(*args, **kwargs):
            old = Campaign.objects.get(is_current=True)
            with no_old_inventory([old.pk]):
                return original(*args, **kwargs)

        with patch.object(review_import, "import_bundle", side_effect=guarded):
            odg_fixtures.OdgTests.test_real_import_then_manual_link_carried_before_next_odg_activation(
                self
            )
        emit(
            "odg-business",
            {
                "parts": list(
                    ManualAllocation.objects.order_by("pk").values("amount", "active")
                )
            },
        )


class PartialHistory(part_fixtures.PartialFixture, TestCase):
    def test_partial_carry_without_old_sage(self):
        from reconciliation import test_business

        original = test_business.import_bundle

        def guarded(*args, **kwargs):
            old = Campaign.objects.get(is_current=True)
            with no_old_inventory([old.pk]):
                return original(*args, **kwargs)

        with patch.object(test_business, "import_bundle", side_effect=guarded):
            part_fixtures.PartialAllocationTests.test_shared_parts_carry_to_unchanged_campaign(
                self
            )
        emit("partial-business", business_state())


class SalaryHistory(TestCase):
    setUp = salary_fixtures.SalaryFocusTests.setUp
    new_campaign = salary_fixtures.SalaryFocusTests.new_campaign
    sage = salary_fixtures.SalaryFocusTests.sage
    atlas = salary_fixtures.SalaryFocusTests.atlas
    controls = salary_fixtures.SalaryFocusTests.controls
    assessment = salary_fixtures.SalaryFocusTests.assessment
    generate = salary_fixtures.SalaryFocusTests.generate

    def test_bulk_generation_delete_remains_readable_and_idempotent(self):
        from reconciliation.models import SalaryContribution
        from reconciliation.salary_actions import change_line, confirm, line_token

        line, preview = self.generate(self.sage(amount="-100.123456789"))
        confirm(self.user, preview.pk)
        self.assertEqual(SalaryEvent.objects.filter(action="GENERATE").count(), 1)
        contribution = SalaryContribution.objects.get(line=line, campaign=self.campaign)
        change_line(
            self.user, line.pk, line_token(line, self.campaign, contribution), "DELETE"
        )
        self.assertFalse(
            SalaryContribution.objects.filter(line=line, included=True).exists()
        )
        if modern():
            for event in SalaryEvent.objects.order_by("pk"):
                with no_old_inventory(all_reads=True):
                    response = self.client.get(
                        reverse(
                            "reconciliation:history-event", args=["salary", event.pk]
                        )
                    )
                self.assertEqual(response.status_code, 200)
        emit(
            "salary-business",
            list(SalaryEvent.objects.order_by("pk").values("action", "data")),
        )
