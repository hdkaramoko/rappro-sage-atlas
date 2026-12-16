"""Contrat de présentation des filtres, sur une base de test synthétique."""

from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from reconciliation_contract.matrix import POLICY

from . import test_salary_focus as salary_fixtures
from .matrix import CHOICES, UNAVAILABLE


class MatrixDisclosureTests(SimpleTestCase):
    def test_radio_choices_and_separate_accessible_help(self):
        for disabled in (False, True):
            html = render_to_string(
                "components/multifilter.html",
                {
                    "filter": {
                        "single": True,
                        "name": "matrix",
                        "label": "Matrice",
                        "disabled": disabled,
                        "help": UNAVAILABLE if disabled else "",
                        "choices": [
                            {"value": key, "label": label, "checked": key == ""}
                            for key, label in CHOICES
                        ],
                    }
                },
            )
            self.assertNotIn("<select", html)
            self.assertEqual(html.count('type="radio"'), 3)
            self.assertEqual(html.count('name="matrix"'), 3)
            self.assertIn("data-filter-summary>Tous</span>", html)
            self.assertEqual("<fieldset disabled>" in html, disabled)
            if disabled:
                self.assertIn('aria-label="Aide : Matrice"', html)
                self.assertGreater(html.index("data-help-tip="), html.index("</details>"))


class FilterJourneyTests(TestCase):
    new_campaign = salary_fixtures.SalaryFocusTests.new_campaign
    setUp = salary_fixtures.SalaryFocusTests.setUp

    def test_four_views_and_generated_keep_filter_order_with_or_without_reference(self):
        urls = [
            (
                reverse("reconciliation:reviews"),
                ["department", "pole", "project", "matrix", "rule", "state", "validation_source"],
            ),
            (
                reverse("reconciliation:reviews") + "?view=controls&channel=incomplete",
                ["department", "pole", "project", "matrix", "resolution"],
            ),
            (
                reverse("reconciliation:reviews") + "?view=controls&channel=salary",
                ["department", "pole", "project", "matrix"],
            ),
            (
                reverse("reconciliation:reviews") + "?view=controls",
                [
                    "department",
                    "pole",
                    "project",
                    "matrix",
                    "control_state",
                    "piece_type",
                    "origin",
                ],
            ),
            (
                reverse("reconciliation:salary-generated"),
                ["department", "pole", "project", "matrix"],
            ),
            (
                reverse("reconciliation:reviews") + "?state=REEXAMINE",
                ["department", "pole", "project", "matrix"],
            ),
        ]
        for mode in ("available", "missing", "no_campaign"):
            self.campaign.metadata["matrix_policy"] = POLICY if mode == "available" else ""
            self.campaign.is_current = mode != "no_campaign"
            self.campaign.save()
            for url, names in urls:
                with self.subTest(mode=mode, url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual([m["name"] for m in response.context["filter_menus"]], names)
                    menu = next(
                        m for m in response.context["filter_menus"] if m["name"] == "matrix"
                    )
                    self.assertEqual(menu["disabled"], mode != "available")
                    self.assertContains(response, "data-filter-summary>Tous</span>")

    def test_control_navigation_order_and_generic_entry(self):
        for channel in ("incomplete", "salary", ""):
            response = self.client.get(
                reverse("reconciliation:reviews"), {"view": "controls", "channel": channel}
            )
            html = response.content.decode()
            nav = html.split('aria-label="Parcours du contrôle des montants">', 1)[1].split(
                "</nav>", 1
            )[0]
            self.assertLess(
                nav.index("Comptabilisés incomplets"), nav.index("Focus réaffectations de salaire")
            )
            self.assertLess(
                nav.index("Focus réaffectations de salaire"), nav.index("Contrôles financiers")
            )
            self.assertEqual(nav.count('aria-current="page"'), 1)
            # L'onglet générique pointe déjà vers le premier volet, sans changer l'URL financière.
            self.assertIn("?view=controls&amp;channel=incomplete", html)
