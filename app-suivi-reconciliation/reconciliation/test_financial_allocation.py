"""Recette P0 sur de petites pièces et deux JSONL synthétiques successifs."""

import json
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase
from django.urls import reverse
from reconciliation_contract import entry_from_sage
from reconciliation_contract.sage_inventory import inventory_record

from . import test_campaigns, test_financial_actions, test_group_review, test_intercampaign
from .accounting import refresh_project
from .corrected_jdd import reconstruct_jdd
from .financial_actions import matching_claim
from .models import (
    AtlasAdjustment,
    CampaignAction,
    GeneratedSalaryLine,
    ManualAllocation,
    SalaryContribution,
)
from .test_campaigns import atlas

OUT = Path(__file__).resolve().parents[2] / ".work_app/ventilation-financiere"


class MatchingRequests:
    url = test_financial_actions.FinancialActionsTests.url

    def prepare(self, rows, amounts, entries):
        url = self.url(entries[0])
        response = self.client.post(
            url,
            dict(
                action="match_preview",
                atlas=[r.pk for r in rows],
                sage=[e.pk for e in entries],
                comment="Affectations métier contrôlées",
                request_id=uuid4(),
                **{f"amount_{r.pk}": a for r, a in zip(rows, amounts, strict=True)},
            ),
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.context["token"]

    def revise(self, token, mapping, status=200):
        data = dict(action="match_revise", token=token)
        for row, parts in mapping.items():
            data[f"row_{row}_sage"] = [str(pk) for pk in parts]
            data[f"row_{row}_amount"] = list(parts.values())
        result = self.client.post(
            reverse("reconciliation:financial-actions", args=[self.control.pk]), data
        )
        self.assertEqual(result.status_code, status, result.content)
        return result.context["token"] if status == 200 else token

    def confirm(self, token, status=200):
        result = self.client.post(
            reverse("reconciliation:financial-actions", args=[self.control.pk]),
            dict(action="match_confirm", token=token),
        )
        self.assertEqual(result.status_code, status, result.content)


class FinancialAllocationTests(MatchingRequests, TestCase):
    setUp = test_financial_actions.FinancialActionsTests.setUp
    new_campaign = test_financial_actions.FinancialActionsTests.new_campaign
    controls = test_financial_actions.FinancialActionsTests.controls
    atlas = test_financial_actions.FinancialActionsTests.atlas
    sage = test_financial_actions.FinancialActionsTests.sage

    def test_single_and_three_atlas_single_sage(self):
        entry = self.sage(amount="400")
        rows = [
            self.atlas(document=f"OTHER{i}", amount=str(a), status="Envoyé SAGE")
            for i, a in enumerate((90, 60, 90, 180))
        ]
        token = self.prepare(rows[:1], ["100"], [entry])
        self.confirm(token)
        token = self.prepare(rows[1:], ["50", "80", "170"], [entry])
        self.confirm(token)
        self.assertEqual(
            list(
                ManualAllocation.objects.order_by("link__inventory_id").values_list(
                    "amount", flat=True
                )
            ),
            list(map(Decimal, ("100", "50", "80", "170"))),
        )
        self.assertEqual(rows[0].data["total_project_charges"], "90")

    def test_crossed_assignments_and_retry(self):
        s1, s2 = self.sage(amount="200"), self.sage("2", "100")
        a1 = self.atlas(document="OTHER1", amount="90", status="Envoyé SAGE")
        a2 = self.atlas(document="OTHER2", amount="210", status="Envoyé SAGE")
        token = self.prepare([a1, a2], ["100", "200"], [s1, s2])
        original = matching_claim(self.control, self.user, token)
        self.assertIn(str(s1.pk), original["plans"][0]["allocations"])
        # Des champs modifiés sans revalidation ne peuvent pas confirmer l'ancien plan.
        altered = self.client.post(
            reverse("reconciliation:financial-actions", args=[self.control.pk]),
            dict(
                action="match_confirm",
                token=token,
                **{
                    f"row_{a1.pk}_sage": [s2.pk],
                    f"row_{a1.pk}_amount": ["100"],
                    f"row_{a2.pk}_sage": [s1.pk],
                    f"row_{a2.pk}_amount": ["200"],
                },
            ),
        )
        self.assertEqual(altered.status_code, 422)
        self.assertFalse(ManualAllocation.objects.exists())
        token = self.revise(token, {a1.pk: {s2.pk: "100"}, a2.pk: {s1.pk: "200"}})
        self.confirm(token)
        self.confirm(token)
        self.assertEqual(
            set(
                ManualAllocation.objects.filter(active=True).values_list(
                    "link__inventory_id", "entry_id", "amount"
                )
            ),
            {(a1.pk, s2.pk, Decimal(100)), (a2.pk, s1.pk, Decimal(200))},
        )
        self.assertEqual(self.campaign.accounting_projects.get(project_code="P").gap, 0)

    def test_one_atlas_multiple_entries_partial_and_negative(self):
        s1, s2 = self.sage(amount="-200"), self.sage("2", "-100")
        row = self.atlas(document="OTHER", amount="-220", status="Envoyé SAGE")
        token = self.prepare([row], ["-150"], [s1, s2])
        token = self.revise(token, {row.pk: {s1.pk: "-50", s2.pk: "-100"}})
        self.confirm(token)
        self.assertEqual(
            set(ManualAllocation.objects.values_list("entry_id", "amount")),
            {(s1.pk, Decimal(-50)), (s2.pk, Decimal(-100))},
        )

    def test_invalid_sums_signs_scope_and_shared_capacity(self):
        s1, s2 = self.sage(amount="200"), self.sage("2", "100")
        rows = [
            self.atlas(document=f"O{i}", amount=str(a), status="Envoyé SAGE")
            for i, a in enumerate((100, 200))
        ]
        token = self.prepare(rows, ["100", "200"], [s1, s2])
        for mapping in (
            {rows[0].pk: {s2.pk: "90"}, rows[1].pk: {s1.pk: "200"}},
            {rows[0].pk: {s2.pk: "-100"}, rows[1].pk: {s1.pk: "200"}},
            {rows[0].pk: {s1.pk: "100"}, rows[1].pk: {s1.pk: "200"}},
            {rows[0].pk: {999999: "100"}, rows[1].pk: {s1.pk: "200"}},
        ):
            self.revise(token, mapping, status=422)
        self.assertFalse(ManualAllocation.objects.exists())

    def test_changed_available_balance_refuses_entire_batch(self):
        s1, s2 = self.sage(amount="200"), self.sage("2", "100")
        rows = [
            self.atlas(document=f"O{i}", amount=str(a), status="Envoyé SAGE")
            for i, a in enumerate((90, 210))
        ]
        token = self.prepare(rows, ["40", "60"], [s1, s2])
        token = self.revise(token, {rows[0].pk: {s2.pk: "40"}, rows[1].pk: {s1.pk: "60"}})
        other = self.atlas(document="OTHER", amount="50", status="Envoyé SAGE")
        from .business import confirm_inventory_link

        confirm_inventory_link(
            other.pk,
            self.user,
            entry_ids=[s1.pk],
            amounts={str(s1.pk): "50"},
            expected_version=other.business_version,
            comment="Autre décision concurrente",
        )
        self.confirm(token, status=422)
        self.assertFalse(ManualAllocation.objects.filter(link__inventory__in=rows).exists())
        self.assertFalse(AtlasAdjustment.objects.filter(inventory__in=rows).exists())

    def test_atomic_failure_and_expiry(self):
        s1, s2 = self.sage(amount="200"), self.sage("2", "100")
        rows = [
            self.atlas(document=f"O{i}", amount=str(a), status="Envoyé SAGE")
            for i, a in enumerate((90, 210))
        ]
        token = self.prepare(rows, ["100", "200"], [s1, s2])
        token = self.revise(token, {rows[0].pk: {s2.pk: "100"}, rows[1].pk: {s1.pk: "200"}})
        from django.core.exceptions import ValidationError

        from .incomplete_workflow import confirm_workflow

        def fail_second(pk, *args, **kwargs):
            if pk == rows[1].pk:
                raise ValidationError("Échec de la deuxième affectation")
            return confirm_workflow(pk, *args, **kwargs)

        with patch("reconciliation.financial_actions.confirm_workflow", side_effect=fail_second):
            self.confirm(token, status=422)
        self.assertFalse(ManualAllocation.objects.exists())
        self.assertFalse(AtlasAdjustment.objects.exists())
        claim = matching_claim(self.control, self.user, token)
        with patch("reconciliation.financial_actions.timezone.now") as now:
            now.return_value.timestamp.return_value = claim["expires_at"] + 1
            from .financial_actions import confirm_matching

            with self.assertRaises(ValidationError):
                confirm_matching(self.control, self.user, token)


class FinancialImportTests(MatchingRequests, TestCase):
    setUp = test_campaigns.CampaignTests.setUp
    bundle = test_campaigns.CampaignTests.bundle
    load = test_group_review.GroupReviewTests.load
    next_campaign = test_intercampaign.IntercampaignTests.next_campaign

    def initial(self, match=True):
        line = self.load(amounts=("90", "210"), proof_amounts=("200", "100"), lot2=True)
        self.campaign = line.campaign
        rows = list(self.campaign.inventory.order_by("source_id"))
        entries = list(self.campaign.sage_inventory.order_by("pk"))
        if match:
            token = self.prepare(rows, ["100", "200"], entries)
            token = self.revise(
                token, {rows[0].pk: {entries[1].pk: "100"}, rows[1].pk: {entries[0].pk: "200"}}
            )
            self.confirm(token)
        return rows, entries

    def snapshot(self):
        parts = list(
            ManualAllocation.objects.filter(active=True, entry__campaign=self.campaign)
            .order_by("link__inventory__source_id", "entry__entry_ref")
            .values_list(
                "link__inventory__source_id", "entry__entry_ref", "amount", "link__actor_id"
            )
        )
        refresh_project(self.campaign, "P")
        exported = reconstruct_jdd(self.campaign, ["P"])
        list(exported)
        self.assertTrue(
            all(c["status"] == "matched" for c in exported.summary.comparisons.values())
        )
        from .business import retained_amount

        return dict(
            parts=[list(p) for p in parts],
            retained={
                r.source_id: str(retained_amount(r))
                for r in self.campaign.inventory.select_related("campaign", "adjustment")
            },
            sources={
                r.source_id: r.data["total_project_charges"] for r in self.campaign.inventory.all()
            },
            decisions={
                r.line.transaction.source_id: dict(
                    actor=r.decision.get("actor"), date=r.decision.get("validated_at")
                )
                for r in self.campaign.reviews.select_related("line__transaction")
            },
            pending=list(
                CampaignAction.objects.filter(
                    inventory__campaign=self.campaign, kind="CARRY_PENDING"
                ).values_list("inventory__source_id", flat=True)
            ),
            gap=self.campaign.accounting_projects.get(project_code="P").gap,
            export=exported.summary.comparisons,
        )

    def scenario(self, name, change=None, expected_pending=(), expected_gap="0"):
        rows, entries = self.initial()
        before = self.snapshot()
        path = Path(self.folder.name) / "campaign.jsonl"
        first_json = path.read_text(encoding="utf-8")
        old_history = list(
            CampaignAction.objects.filter(inventory__campaign=self.campaign).values()
        )
        old_ids = [r.pk for r in rows] + [e.pk for e in entries]
        self.campaign = self.next_campaign(change)
        second_json = path.read_text(encoding="utf-8")
        for content in (first_json, second_json):
            self.assertLessEqual(len(content.splitlines()), 20)
            self.assertLess(len(content.encode("utf-8")), 50000)
        after = self.snapshot()
        self.assertEqual(set(after["pending"]), set(expected_pending))
        self.assertEqual(
            list(CampaignAction.objects.filter(pk__in=[e["id"] for e in old_history]).values()),
            old_history,
        )
        if not expected_pending:
            self.assertEqual(after["parts"], before["parts"])
            self.assertEqual(after["gap"], Decimal(expected_gap))
            self.assertEqual(after["retained"], before["retained"])
            self.assertEqual(after["decisions"], before["decisions"])
        self.assertTrue(
            set(old_ids).isdisjoint(set(self.campaign.inventory.values_list("pk", flat=True)))
        )
        self.assertTrue(
            {e.pk for e in entries}.isdisjoint(
                set(self.campaign.sage_inventory.values_list("pk", flat=True))
            )
        )
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{name}-1.jsonl").write_text(first_json, encoding="utf-8")
        (OUT / f"{name}-2.jsonl").write_text(second_json, encoding="utf-8")
        (OUT / f"{name}.json").write_text(
            json.dumps(dict(before=before, after=after), default=str, indent=2), encoding="utf-8"
        )

    def test_import_unchanged(self):
        self.scenario("unchanged")

    def test_import_reordered_and_new_internal_ids(self):
        def change(records):
            for kind in ("inventory", "sage_inventory"):
                positions = [i for i, r in enumerate(records) if r.get("type") == kind]
                values = [records[i] for i in positions][::-1]
                for i, value in zip(positions, values, strict=True):
                    records[i] = value

        self.scenario("reordered", change)

    def test_import_atlas_changed(self):
        def change(records):
            for record in records:
                rows = (
                    [record["atlas"]]
                    if record.get("type") == "inventory"
                    else record.get("atlas", [])
                )
                for row in rows:
                    if row["Id"] == "1":
                        row["Total charges projet (€)"] = "95"

        self.scenario("atlas-changed", change, ("1",))

    def test_import_sage_changed(self):
        def change(records):
            for record in records:
                if (
                    record.get("type") == "sage_inventory"
                    and record["data"]["entry"]["amount"] == "200"
                ):
                    data = record["data"]
                    record["data"] = inventory_record(
                        {**data["entry"], "amount": "205"},
                        records[0]["sage_exclusions"],
                        source_fingerprint=data["source_fingerprint"],
                        attributes=data["attributes"],
                    )
                if record.get("type") == "proposal":
                    for candidate in record["evidence"]:
                        for raw in candidate["rows"]:
                            if raw["Charges (Dépenses)"] == "200":
                                raw["Charges (Dépenses)"] = "205"
                    record["sage_total"] = "305"

        self.scenario("sage-changed", change, ("2",))

    def test_import_sage_missing(self):
        def change(records):
            records[:] = [
                r
                for r in records
                if not (r.get("type") == "sage_inventory" and r["data"]["entry"]["amount"] == "200")
            ]
            for record in records:
                if record.get("type") == "proposal":
                    for candidate in record["evidence"]:
                        candidate["rows"] = [
                            raw for raw in candidate["rows"] if raw["Charges (Dépenses)"] != "200"
                        ]
                    record["sage_total"] = "100"

        self.scenario("sage-missing", change, ("2",))

    def test_import_new_sage_same_document(self):
        def change(records):
            entry = entry_from_sage(
                {
                    "Projet": "P",
                    "Numéro pièce": "D",
                    "Date comptable": "2026-01-01",
                    "Journal": "ACH",
                    "N° de ligne comptable": "1",
                    "N° de ligne Analytique": "3",
                    "Code Tiers - Tiers doc Orig": "T",
                    "Libellé pièce": "Autre dépense",
                    "Charges (Dépenses)": "50",
                    "Devise": "EUR",
                }
            )
            position = next(
                i for i, r in enumerate(records) if r.get("type") in ("proposal", "control")
            )
            records.insert(
                position,
                dict(
                    type="sage_inventory",
                    data=inventory_record(entry, records[0]["sage_exclusions"]),
                ),
            )

        # La nouvelle écriture de 50 € reste non affectée ; les anciennes parts ne bougent pas.
        self.scenario("sage-added", change, expected_gap="-50")

    def test_import_real_atlas_replaces_generated(self):
        from reconciliation_contract import control_identity, snapshot

        from .models import Campaign
        from .review_import import import_bundle
        from .test_sage_inventory import sign_records

        path = self.bundle(
            inventory=[
                atlas(
                    "ANCHOR",
                    **{
                        "Statut BAP": "Comptabilisé",
                        "Total charges SAGE (€)": "1",
                        "N° pièce SAGE": "ANCHOR",
                        "Date comptable": "2026-01-01",
                        "Total charges projet (€)": "1",
                        "Code tiers SAGE": "OTHER",
                        "Libellé ATLAS": "Autre dépense indépendante",
                    },
                )
            ],
            proposals=[],
            year=2026,
        )
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        entry = entry_from_sage(
            {
                "Projet": "P",
                "Numéro pièce": "D",
                "Date comptable": "2026-01-01",
                "Journal": "ACH",
                "N° de ligne comptable": "1",
                "N° de ligne Analytique": "1",
                "Code Tiers - Tiers doc Orig": "T",
                "Libellé pièce": "Mission",
                "Charges (Dépenses)": "200",
                "Devise": "EUR",
            }
        )
        control = snapshot(
            control_identity(entry, sage=True), [], [entry], amount_field="total_sage_charges"
        )
        position = next(
            i
            for i, r in enumerate(records)
            if r.get("type") in ("control", "odg_plan") or "complete" in r
        )
        records.insert(
            position,
            dict(
                type="sage_inventory", data=inventory_record(entry, records[0]["sage_exclusions"])
            ),
        )
        position = next(
            i for i, r in enumerate(records) if r.get("type") == "odg_plan" or "complete" in r
        )
        records.insert(position, dict(type="control", data=control))
        from collections import Counter

        controls = [r["data"] for r in records if r.get("type") == "control"]
        records[-1].update(
            control_count=len(controls),
            control_statuses=dict(Counter(c["status"] for c in controls)),
        )
        sign_records(records)
        path.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
        import_bundle(path)
        first_json = path.read_text(encoding="utf-8")
        self.campaign = Campaign.objects.get(is_current=True)
        target = self.campaign.sage_inventory.get()
        url = self.url(target)
        response = self.client.post(
            url, dict(action="generate_preview", sage=[target.pk], review_checked="yes")
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.client.post(
            url, dict(action="generate_confirm", preview=response.context["operation"].pk)
        )
        generated = GeneratedSalaryLine.objects.get(active=True)
        first_export = reconstruct_jdd(self.campaign, ["P"])
        list(first_export)
        self.assertEqual(first_export.summary.generated_rows, 1)

        def change(records):
            position = next(i for i, r in enumerate(records) if r.get("type") == "sage_inventory")
            records.insert(
                position,
                dict(
                    type="inventory",
                    atlas=atlas(
                        "REAL",
                        **{
                            "Statut BAP": "Comptabilisé",
                            "Total charges projet (€)": "200",
                            "Total charges SAGE (€)": "200",
                            "N° pièce SAGE": "D",
                            "Date comptable": "2026-01-01",
                            "Code tiers SAGE": "T",
                            "Libellé ATLAS": "Mission",
                        },
                    ),
                ),
            )

        self.campaign = self.next_campaign(change)
        refresh_project(self.campaign, "P")
        contribution = SalaryContribution.objects.get(campaign=self.campaign, line=generated)
        self.assertFalse(contribution.included)
        self.assertEqual(contribution.state, "REPLACED")
        export = reconstruct_jdd(self.campaign, ["P"])
        list(export)
        self.assertEqual(export.summary.generated_rows, 0)
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "generated-takeover-1.jsonl").write_text(first_json, encoding="utf-8")
        (OUT / "generated-takeover-2.jsonl").write_text(
            path.read_text(encoding="utf-8"), encoding="utf-8"
        )
        (OUT / "generated-takeover.json").write_text(
            json.dumps(
                dict(
                    before_generated=first_export.summary.generated_rows,
                    before_comparisons=first_export.summary.comparisons,
                    state=contribution.state,
                    included=contribution.included,
                    export_generated=export.summary.generated_rows,
                    comparisons=export.summary.comparisons,
                ),
                default=str,
                indent=2,
            ),
            encoding="utf-8",
        )
