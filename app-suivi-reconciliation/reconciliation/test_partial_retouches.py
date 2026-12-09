"""Recette des retouches de présentation et de la correction atomique Envoyé."""

import copy
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from reconciliation_contract import control_identity, digest, snapshot
from reconciliation_contract.sage_inventory import inventory_record

from .business import cancel_inventory_link, correct_inventory, source_amount
from .incomplete_workflow import confirm_workflow, workflow_summary
from .models import AtlasAdjustment, CampaignAction, LineReview, ManualAllocation
from .partial_allocation import piece_available, posted_amounts
from .test_partial_allocation import PartialFixture


class PartialRetouchesTests(PartialFixture, TestCase):
    def url(self, identifier="1762615"):
        return reverse("reconciliation:inventory-detail", args=[self.inventory(identifier).pk])

    def values(self, **changes):
        return {
            "version": self.inventory().business_version,
            "request_id": uuid4(),
            "comment": "Facture vérifiée : ajustement de la charge retenue",
            "replace_existing": False,
            "apply_correction": True,
            "corrected_amount": Decimal("36.00"),
            "correction_comment": "Facture vérifiée : ajustement de la charge retenue",
            **changes,
        }

    def post_data(self, entry, amount, **changes):
        return {
            "action": "preview",
            "version": self.inventory().business_version,
            "request_id": uuid4(),
            "entries": [entry.pk],
            f"allocation_{entry.pk}": amount,
            **changes,
        }

    def small_records(self, first_amount="30.51", sage_amount="36"):
        records = copy.deepcopy(self.records)
        for record in records:
            raws = (
                [record["atlas"]]
                if record.get("type") == "inventory"
                else record["atlas"]
                if record.get("type") == "proposal"
                else []
            )
            for raw in raws:
                raw["Total charges projet (€)"] = first_amount if raw["Id"] == "1762615" else "5.49"
        source = next(record for record in records if record.get("type") == "sage_inventory")
        data = source["data"]
        entry = {**data["entry"], "amount": sage_amount, "document": "RWF0126070111"}
        entry["ref"] = digest(
            [
                entry[k]
                for k in (
                    "project_code",
                    "fiscal_year",
                    "document",
                    "journal",
                    "line",
                    "analytic_line",
                )
            ]
        )
        source["data"] = inventory_record(
            entry,
            records[0]["sage_exclusions"],
            source_fingerprint=data["source_fingerprint"],
            attributes=data["attributes"],
        )
        for record in records:
            if record.get("type") == "control" and record["data"]["entries"]:
                record["data"] = snapshot(
                    control_identity(entry, sage=True),
                    [],
                    [entry],
                    amount_field=record["data"]["amount_field"],
                    tolerance=record["data"]["tolerance"],
                )
        return records

    def load_small(self):
        self.campaign = self.load(self.small_records())
        return self.campaign.sage_inventory.get(document="RWF0126070111")

    def test_badge_uses_only_active_validated_decision(self):
        entry = self.entry()
        self.assertNotContains(self.client.get(self.url()), "data-sent-validated")
        response = self.client.post(self.url(), self.post_data(entry, "630,00"))
        self.assertContains(response, "Récapitulatif avant confirmation")
        self.assertNotContains(response, "data-sent-validated")
        self.confirm()
        validated = self.client.get(self.url())
        self.assertContains(validated, 'class="sent-heading-title"')
        self.assertContains(validated, 'class="badge success decision-status"')
        self.assertContains(validated, '<use href="#icon-check"></use>')
        self.assertContains(validated, "data-sent-validated", count=1)
        # Une correction seule invalide la fraîcheur de la décision.
        row = self.inventory()
        correct_inventory(
            row.pk, self.user, reason="AMOUNT", amount="629", expected_version=row.business_version
        )
        self.assertNotContains(self.client.get(self.url()), "data-sent-validated")

    def test_cancellation_and_refusal_remove_badge(self):
        self.confirm()
        row = self.inventory()
        cancel_inventory_link(
            row.pk, self.user, expected_version=row.business_version, comment="Annulation"
        )
        self.assertNotContains(self.client.get(self.url()), "data-sent-validated")
        self.confirm()
        from .review import decide, signature

        line = LineReview.objects.select_related(
            "transaction__project", "group", "campaign", "inventory_link"
        ).get(campaign=self.campaign, transaction__source_id="1762615")
        decide(
            line.pk,
            self.user,
            state="REJECTED",
            values=line.values,
            comment="Refus",
            expected_version=line.version,
            expected_group_version=line.group.version,
            expected_source=signature(line),
            acknowledge=True,
        )
        self.assertNotContains(self.client.get(self.url()), "data-sent-validated")

    def test_french_input_and_three_control_amounts(self):
        response = self.client.get(self.url("1762614"))
        self.assertContains(response, 'value="" data-partial-amount')
        self.confirm("1762614", "945")
        response = self.client.get(self.url("1762614"))
        self.assertContains(response, "data-sent-validated", count=1)
        from django.template.loader import render_to_string

        controls = render_to_string(
            "components/sent_controls.html",
            {
                "controls": response.context["controls"],
                "controls_available": True,
            },
        )
        self.assertIn("1\u202f575,00 €", controls)
        self.assertIn("945,00 €", controls)
        self.assertIn("630,00 €", controls)
        self.assertNotIn("Comptabilisé retenu", controls)
        self.assertNotIn("Écart", controls)
        self.assertEqual(controls.count("<dt>"), 3)
        self.confirm("1762615", "630")
        response = self.client.get(self.url())
        data = response.context["controls"][0]
        self.assertEqual(Decimal(data.result["confirmed_sent_total"]), Decimal(1575))
        self.assertEqual(data.available, Decimal(0))

    def test_formatted_display_keeps_exact_amount_without_edit(self):
        self.confirm(amount="629.9999")
        response = self.client.get(self.url() + "?revise=1")
        self.assertContains(
            response, 'value="" data-partial-amount data-proposed-amount="629.999900000"'
        )
        self.assertContains(response, 'value="" data-partial-exact')
        # Après erreur, la ligne cochée conserve sa saisie et sa valeur exacte.
        response = self.client.post(
            self.url(), self.post_data(self.entry(), "629.9999", action="confirm")
        )
        self.assertContains(response, 'value="630,00" data-partial-amount')
        self.assertContains(response, 'value="629.9999" data-partial-exact')
        from django.http import QueryDict

        data = QueryDict("allocation_1=1%E2%80%AF575%2C00")
        self.assertEqual(posted_amounts(data), {"1": "1575.00"})

    def test_unselected_available_entry_is_blank_and_checked_error_keeps_amount(self):
        self.campaign = self.load(self.small_records(first_amount="110.20", sage_amount="110.20"))
        entry = self.campaign.sage_inventory.get(document="RWF0126070111")
        for suffix in ("", "?document=RWF0126070111"):
            response = self.client.get(self.url() + suffix)
            self.assertContains(response, f'name="display_amount_{entry.pk}" value=""')
            self.assertContains(response, f'name="allocation_{entry.pk}" value=""')
            self.assertFalse(response.context["page"].object_list[0].reex_selected)
        data = self.post_data(entry, "109,25", action="confirm")
        response = self.client.post(self.url(), data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'name="display_amount_{entry.pk}" value="109,25"')
        self.assertContains(response, f'name="allocation_{entry.pk}" value="109,25"')
        self.assertContains(response, 'name="entries"')
        self.assertTrue(response.context["page"].object_list[0].reex_selected)
        self.assertEqual(response.context["page"].object_list[0].default_amount, Decimal("110.20"))
        self.assertEqual(response.context["preview"]["sage_total"], Decimal("109.25"))
        self.assertFalse(ManualAllocation.objects.exists())

    def test_small_selection_without_correction_leaves_remaining_capacity(self):
        entry = self.load_small()
        data = self.post_data(entry, "30,51", action="confirm", comment="Part vérifiée")
        self.assertEqual(self.client.post(self.url(), data).status_code, 302)
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertEqual(ManualAllocation.objects.get(active=True).amount, Decimal("30.51"))
        control = self.campaign.global_controls.get(key=entry.control_key)
        self.assertEqual(piece_available(control.current_data), Decimal("5.49"))

    def test_explicit_adjustment_confirms_once_preserving_source_and_audit(self):
        entry = self.load_small()
        data = self.post_data(entry, "36,00")
        preview = self.client.post(self.url(), data)
        self.assertContains(preview, "Corriger le montant retenu à 36,00 €")
        self.assertContains(preview, "30,51 € → 36,00 € (+5,49 €)")
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertFalse(ManualAllocation.objects.exists())
        data.update(
            apply_correction="on", corrected_amount="36,00", comment="Facture complète vérifiée"
        )
        preview = self.client.post(self.url(), data)
        self.assertContains(preview, "Confirmer le rapprochement et la correction")
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertEqual(
            self.client.post(self.url(), {**data, "action": "confirm"}).status_code, 302
        )
        row = self.inventory()
        self.assertEqual(source_amount(row), Decimal("30.51"))
        self.assertEqual(row.adjustment.amount, Decimal(36))
        self.assertEqual(row.inventory_match.amount, Decimal(36))
        self.assertEqual(ManualAllocation.objects.get(active=True).amount, Decimal(36))
        control = self.campaign.global_controls.get(key=entry.control_key)
        self.assertEqual(Decimal(control.current_data["confirmed_sent_total"]), Decimal(36))
        self.assertEqual(piece_available(control.current_data), Decimal(0))
        correction = CampaignAction.objects.get(kind="CORRECTION")
        self.assertEqual(
            Decimal(correction.after["retained"]) - Decimal(correction.before["retained"]),
            Decimal("5.49"),
        )
        self.assertEqual(
            self.client.post(self.url(), {**data, "action": "confirm"}).status_code, 302
        )
        self.assertEqual(AtlasAdjustment.objects.count(), 1)
        self.assertEqual(ManualAllocation.objects.filter(active=True).count(), 1)

    def test_lower_retained_amount_requires_explicit_correction(self):
        self.campaign = self.load(self.small_records(first_amount="1069.16", sage_amount="890.97"))
        entry = self.campaign.sage_inventory.get(document="RWF0126070111")
        data = self.post_data(entry, "890,97")
        response = self.client.post(self.url(), data)
        self.assertTrue(response.context["preview"]["offer_correction"])
        self.assertEqual(response.context["preview"]["gap"], Decimal("178.19"))
        self.assertContains(response, "Corriger le montant retenu à 890,97 €")
        data.update(apply_correction="on", corrected_amount="890,97")
        response = self.client.post(self.url(), {**data, "action": "confirm"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertFalse(ManualAllocation.objects.exists())
        data["comment"] = "Montant vérifié sur la facture"
        response = self.client.post(self.url(), data)
        self.assertEqual(response.context["preview"]["gap"], Decimal(0))
        response = self.client.post(self.url(), {**data, "action": "confirm"}, follow=True)
        self.assertContains(response, "data-sent-validated")
        self.assertEqual(source_amount(self.inventory()), Decimal("1069.16"))
        self.assertEqual(self.inventory().adjustment.amount, Decimal("890.97"))
        self.assertEqual(ManualAllocation.objects.get(active=True).amount, Decimal("890.97"))

    def test_success_redirects_same_detail_to_header_only_after_confirmation(self):
        entry = self.load_small()
        from urllib.parse import urlencode, urlsplit, parse_qs
        return_url = reverse("reconciliation:reviews") + "?state=DRAFT&page_size=25"
        url = self.url() + "?" + urlencode({"return": return_url, "mode": "search", "revise": "1"})
        data = self.post_data(entry, "36,00", apply_correction="on",
                              corrected_amount="36,00", comment="Facture vérifiée")
        preview = self.client.post(url, data)
        self.assertEqual(preview.status_code, 200)
        self.assertNotContains(preview, "data-validation-complete")
        refused = self.client.post(url, {**data, "action": "confirm", "version": 9999})
        self.assertEqual(refused.status_code, 200)
        self.assertContains(refused, "Récapitulatif avant confirmation")
        self.assertContains(refused, "Facture vérifiée")
        self.assertNotContains(refused, "data-validation-complete")
        response = self.client.post(url, {**data, "action": "confirm"})
        self.assertEqual(response.status_code, 302)
        target = response.url
        location = urlsplit(target)
        self.assertEqual(location.path, self.url())
        self.assertEqual(location.fragment, "inventory-heading")
        self.assertEqual(parse_qs(location.query)["return"], [return_url])
        self.assertIn("completed", parse_qs(location.query))
        confirmed = self.client.get(target)
        self.assertContains(confirmed, "data-validation-complete")
        self.assertContains(confirmed, "data-sent-validated")
        self.assertContains(confirmed, "Rapprochement suivant")
        next_url = confirmed.context["next_review_url"]
        self.assertEqual(parse_qs(urlsplit(next_url).query)["return"], [return_url])
        next_page = self.client.get(next_url)
        self.assertEqual(next_page.status_code, 200)
        self.assertNotEqual(next_page.context["line"].transaction.source_id, "1762615")
        self.assertNotContains(self.client.get(self.url()), "data-validation-complete")

    def test_multiple_entries_propose_sum_of_entered_allocations(self):
        entry = self.load_small()
        second = copy.deepcopy(entry)
        second.pk = None
        second.record_id = "second-record"
        second.entry_ref = "second-entry"
        second.data = copy.deepcopy(entry.data)
        second.data["entry"]["ref"] = second.entry_ref
        second.data["entry"]["line"] = "second"
        second.save(force_insert=True)
        response = self.client.post(self.url(), {
            **self.post_data(entry, "12,34"), "entries": [entry.pk, second.pk],
            f"allocation_{second.pk}": "15,67",
        })
        self.assertEqual(response.context["preview"]["proposed_amount"], Decimal("28.01"))
        self.assertTrue(response.context["preview"]["offer_correction"])

    def test_no_option_and_no_comment_never_correct_implicitly(self):
        entry = self.load_small()
        for extra in (
            {"comment": "Facture"},
            {"apply_correction": "on", "corrected_amount": "36,00"},
        ):
            response = self.client.post(
                self.url(), self.post_data(entry, "36,00", action="confirm", **extra)
            )
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Récapitulatif avant confirmation")
            self.assertFalse(AtlasAdjustment.objects.exists())
            self.assertFalse(ManualAllocation.objects.exists())
            self.assertFalse(
                CampaignAction.objects.filter(kind__in=["CORRECTION", "LINK"]).exists()
            )

    def test_failure_after_correction_rolls_back_both_actions(self):
        entry = self.load_small()
        values = self.values()
        amounts = {str(entry.pk): "36"}
        workflow_summary(self.inventory(), self.user, [entry.pk], values, amounts=amounts)
        # Le dernier contrôle, sous la transaction commune, peut encore refuser.
        with patch(
            "reconciliation.business._assert_capacity",
            side_effect=ValidationError("Disponible insuffisant"),
        ):
            with self.assertRaisesMessage(ValidationError, "Disponible insuffisant"):
                confirm_workflow(
                    self.inventory().pk,
                    self.user,
                    entry_ids=[entry.pk],
                    values=values,
                    amounts=amounts,
                )
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertFalse(ManualAllocation.objects.exists())
        self.assertFalse(CampaignAction.objects.exists())

    def test_capacity_changed_since_preview_is_reported_in_summary(self):
        entry = self.load_small()
        data = self.post_data(
            entry, "36,00", apply_correction="on", corrected_amount="36,00", comment="Facture"
        )
        self.client.post(self.url(), data)
        # L'autre ligne valide les 5,49 entre l'aperçu et la confirmation.
        from .business import confirm_inventory_link

        other = self.inventory("1762614")
        confirm_inventory_link(
            other.pk,
            self.user,
            entry_ids=[entry.pk],
            amounts={str(entry.pk): "5.49"},
            expected_version=0,
            comment="Solde validé ailleurs",
        )
        response = self.client.post(self.url(), {**data, "action": "confirm"})
        self.assertContains(response, "Récapitulatif avant confirmation")
        self.assertContains(response, "capacité")
        self.assertFalse(AtlasAdjustment.objects.exists())
        self.assertEqual(ManualAllocation.objects.filter(active=True).count(), 1)

    def test_adjustment_uses_partial_total_and_carries_or_reexamines(self):
        records = self.small_records()
        self.campaign = self.load(records)
        entry = self.campaign.sage_inventory.get(document="RWF0126070111")
        values = self.values(corrected_amount=Decimal("999"))
        # La valeur cachée forgée n'autorise jamais une autre correction que le total rechargé.
        confirm_workflow(
            self.inventory().pk,
            self.user,
            entry_ids=[entry.pk],
            values=values,
            amounts={str(entry.pk): "35"},
        )
        self.assertEqual(self.inventory().adjustment.amount, Decimal(35))
        self.campaign = self.load(records)
        self.assertEqual(self.inventory().adjustment.amount, Decimal(35))
        self.assertEqual(self.inventory().inventory_match.amount, Decimal(35))
        row = self.inventory()
        # Révision sans nouvel ajustement : ne pas créer une deuxième correction.
        current = self.campaign.sage_inventory.get(document="RWF0126070111")
        confirm_workflow(
            row.pk,
            self.user,
            entry_ids=[current.pk],
            values=self.values(apply_correction=False, replace_existing=True),
            amounts={str(current.pk): "35"},
        )
        self.assertEqual(AtlasAdjustment.objects.filter(inventory=row).count(), 1)
        for record in records:
            raws = (
                [record["atlas"]]
                if record.get("type") == "inventory"
                else record["atlas"]
                if record.get("type") == "proposal"
                else []
            )
            for raw in raws:
                if raw["Id"] == "1762615":
                    raw["Total charges projet (€)"] = "31"
        self.campaign = self.load(records)
        self.assertTrue(self.inventory().business_events.filter(kind="CARRY_PENDING").exists())

    def test_revision_updates_existing_correction_and_replaces_only_its_allocation(self):
        entry = self.load_small()
        confirm_workflow(
            self.inventory().pk,
            self.user,
            entry_ids=[entry.pk],
            values=self.values(),
            amounts={str(entry.pk): "35"},
        )
        previous = self.inventory()
        version = previous.adjustment.version
        confirm_workflow(
            previous.pk,
            self.user,
            entry_ids=[entry.pk],
            values=self.values(replace_existing=True),
            amounts={str(entry.pk): "36"},
        )
        current = self.inventory()
        self.assertEqual(source_amount(current), Decimal("30.51"))
        self.assertEqual(current.adjustment.pk, previous.adjustment.pk)
        self.assertEqual(current.adjustment.version, version + 1)
        self.assertEqual(current.adjustment.amount, Decimal(36))
        self.assertEqual(
            list(ManualAllocation.objects.filter(active=True).values_list("amount", flat=True)),
            [Decimal(36)],
        )
        control = self.campaign.global_controls.get(key=entry.control_key)
        self.assertEqual(Decimal(control.current_data["confirmed_sent_total"]), Decimal(36))
        self.assertEqual(piece_available(control.current_data), Decimal(0))
        self.assertEqual(CampaignAction.objects.filter(kind="CORRECTION").count(), 2)


@skipUnless(connection.vendor == "postgresql", "Verrous réels PostgreSQL requis")
class ConcurrentRetouchesTests(PartialFixture, TransactionTestCase):
    def test_competing_corrections_and_links_are_atomic(self):
        from accounts.models import User

        entry = self.entry()
        inventories = [self.inventory(), self.inventory("1762614")]
        barrier = Barrier(2)

        def attempt(pk):
            connections.close_all()
            try:
                actor = User.objects.get(pk=self.user.pk)
                values = {
                    "version": 0,
                    "request_id": uuid4(),
                    "comment": "Justificatif vérifié",
                    "replace_existing": False,
                    "apply_correction": True,
                    "corrected_amount": Decimal(1000),
                    "correction_comment": "Justificatif vérifié",
                }
                barrier.wait(timeout=10)
                try:
                    confirm_workflow(
                        pk,
                        actor,
                        entry_ids=[entry.pk],
                        values=values,
                        amounts={str(entry.pk): "1000"},
                    )
                    return "OK"
                except ValidationError:
                    return "CONFLICT"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(attempt, [row.pk for row in inventories]))
        self.assertCountEqual(outcomes, ["OK", "CONFLICT"])
        self.assertEqual(AtlasAdjustment.objects.filter(active=True).count(), 1)
        self.assertEqual(
            list(ManualAllocation.objects.filter(active=True).values_list("amount", flat=True)),
            [Decimal(1000)],
        )
        self.assertEqual(CampaignAction.objects.filter(kind="CORRECTION").count(), 1)
        self.assertEqual(CampaignAction.objects.filter(kind="LINK").count(), 1)
