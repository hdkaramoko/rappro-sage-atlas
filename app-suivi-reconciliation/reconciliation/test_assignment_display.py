"""Capacity explanations and authorized automatic links, using synthetic data."""

from decimal import Decimal

from django.db import connection
from django.template.loader import render_to_string
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from projects.models import ProjectPortfolio

from .assignment_display import attach_validated_assignments
from .campaigns import insert_inventory
from .global_control import initialize_controls
from .models import CampaignGlobalControl
from .test_incomplete_accounting import IncompleteFixture


class AutomaticAssignmentTests(IncompleteFixture, TestCase):
    def accounted(self, document, amount, number, *, sage_amount=None):
        entry = self.add_entry(
            document,
            sage_amount or amount,
            Journal="ODDIV" if document.startswith("ODG") else "ACHGN",
        )
        insert_inventory(
            self.campaign,
            [
                {
                    **self.source,
                    "source_id": number,
                    "sage_document_number": document,
                    "accounting_date": "2026-04-07",
                    "total_sage_charges": amount,
                    "total_project_charges": amount,
                }
            ],
        )
        initialize_controls(self.campaign)
        return entry, self.campaign.inventory.get(source_id=number)

    def test_four_signed_522_controls_have_independent_automatic_links(self):
        cases = [
            ("ODG0126050186", "522", "1708862"),
            ("ODG0126050187", "522", "1708864"),
            ("INV012604000169", "-522", "1700676"),
            ("INV012604000177", "-522", "1700677"),
        ]
        # Distinct ODG group labels, as in the actual four independent controls.
        entries = []
        for document, amount, number in cases:
            self.source["atlas_label"] = document
            self.source["sage_label"] = document
            entry, inventory = self.accounted(document, amount, number)
            entries.append(entry)
        with CaptureQueriesContext(connection) as batch:
            attach_validated_assignments(entries, self.campaign, self.user)
        with CaptureQueriesContext(connection) as single:
            attach_validated_assignments(entries[:1], self.campaign, self.user)
        self.assertEqual(len(batch), len(single))
        for entry, (_, amount, number) in zip(entries, cases, strict=True):
            data = self.campaign.global_controls.get(key=entry.control_key).data
            self.assertEqual(
                Decimal(data["sage_total"])
                - Decimal(data["accounted_total"])
                - Decimal(data["confirmed_sent_total"]),
                0,
            )
            self.assertTrue(data["auto_validated"])
            self.assertEqual([a["number"] for a in entry.validated_assignments], [number])
            self.assertEqual(entry.validated_assignments[0]["amount"], Decimal(amount))
            html = render_to_string("components/validated_assignments.html", {"entry": entry})
            self.assertIn("1 ligne Atlas affectée", html)
            self.assertNotIn("<details open", html)

    def test_collective_control_has_no_invented_entry_amount(self):
        entry, inventory = self.accounted("FAC-COLLECTIVE", "422", "ATLAS-C", sage_amount="522")
        other = self.add_entry("FAC-COLLECTIVE", "-100", **{"N° de ligne comptable": "3"})
        from .business import recalculate

        recalculate(self.campaign, {entry.control_key})
        attach_validated_assignments([entry, other], self.campaign, self.user)
        for item in (entry, other):
            self.assertEqual(item.validated_assignments[0]["amount"], None)
            self.assertTrue(item.validated_assignments[0]["collective"])
        html = render_to_string("components/validated_assignments.html", {"entry": entry})
        self.assertIn("Affectation collective", html)
        self.assertIn(reverse("reconciliation:inventory-detail", args=[inventory.pk]), html)

    def test_partial_consumption_preserves_remaining_capacity(self):
        entry, inventory = self.accounted("FAC-PARTIAL", "322", "ATLAS-P", sage_amount="522")
        data = self.campaign.global_controls.get(key=entry.control_key).data
        self.assertEqual(
            Decimal(data["sage_total"])
            - Decimal(data["accounted_total"])
            - Decimal(data["confirmed_sent_total"]),
            Decimal("200"),
        )
        attach_validated_assignments([entry], self.campaign, self.user)
        self.assertEqual(entry.validated_assignments[0]["amount"], Decimal("322"))
        self.assertEqual(entry.validated_assignments[0]["number"], inventory.source_id)

    def test_portfolio_protects_automatic_numbers_links_and_counts(self):
        entry, inventory = self.accounted("FAC-PRIVATE", "522", "PRIVATE-ATLAS")
        ProjectPortfolio.objects.filter(user=self.user).delete()
        attach_validated_assignments([entry], self.campaign, self.user)
        html = render_to_string("components/validated_assignments.html", {"entry": entry})
        self.assertIn("Détail des affectations indisponible", html)
        self.assertNotIn(inventory.source_id, html)
        self.assertNotIn("<details", html)
        self.assertNotIn("href=", html)

    def test_net_zero_without_assignment_and_available_without_empty_message(self):
        control = CampaignGlobalControl.objects.get(
            campaign=self.campaign, key=self.entry.control_key
        )
        control.current_data = {
            **control.data,
            "sage_total": "0",
            "accounted_total": "0",
            "confirmed_sent_total": "0",
            "atlas_ids": [],
            "confirmed_allocations": [],
        }
        control.save()
        attach_validated_assignments([self.entry], self.campaign, self.user)
        self.assertEqual(self.entry.assignment_note, "Capacité nette à 0 €")
        control.current_data["sage_total"] = "100"
        control.save()
        attach_validated_assignments([self.entry], self.campaign, self.user)
        self.assertEqual(self.entry.assignment_note, "")
        html = render_to_string("components/validated_assignments.html", {"entry": self.entry})
        self.assertNotIn("Aucune affectation", html)
