"""Help navigation must follow rendered state and remain query free."""

from types import SimpleNamespace

from django.template import Context
from django.template.loader import get_template, render_to_string
from django.test import SimpleTestCase

from .templatetags.contextual_help import contextual_help


class ContextualHelpTests(SimpleTestCase):
    def content(self, name, namespace="reconciliation", **state):
        request = SimpleNamespace(
            resolver_match=SimpleNamespace(url_name=name, namespace=namespace)
        )
        data = contextual_help(Context({"request": request, **state}))
        return render_to_string("help/content.html", data)

    def test_shared_url_navigation(self):
        for state, expected in [
            ({}, "sent"),
            ({"active_view": "controls", "control_channel": "financial"}, "financial"),
            ({"active_view": "controls", "control_channel": "incomplete"}, "incomplete"),
            ({"control_channel": "salary", "salary_state": "READY"}, "salary"),
        ]:
            with self.subTest(state=state):
                self.assertIn(f'data-help-kind="{expected}"', self.content("reviews", **state))

    def test_salary_instructions_match_tab(self):
        for state in ["ALL", None]:
            html = self.content("reviews", control_channel="salary", salary_state=state)
            self.assertNotIn("cochez", html)
            self.assertNotIn("Dépliez", html)
        self.assertIn(
            "cochez", self.content("reviews", control_channel="salary", salary_state="READY")
        )
        self.assertIn(
            "Dépliez", self.content("reviews", control_channel="salary", salary_state="REVIEW")
        )

    def test_detail_states(self):
        self.assertIn(
            "consultation uniquement",
            self.content("inventory-detail", incomplete_workflow=True, readonly=True),
        )
        html = self.content("inventory-detail", incomplete_workflow=True, confirmed=True)
        self.assertIn("Réviser le rapprochement", html)
        self.assertNotIn("<ol>", html)
        self.assertIn(
            "Confirmer définitivement", self.content("inventory-detail", incomplete_workflow=True)
        )
        self.assertIn("sent_detail", self.content("review-detail"))

    def test_uncovered_views_have_no_help(self):
        self.assertEqual(self.content("campaigns").strip(), "")

    def test_all_templates_compile(self):
        from django.conf import settings

        for path in (settings.BASE_DIR / "templates").rglob("*.html"):
            with self.subTest(path=path):
                get_template(str(path.relative_to(settings.BASE_DIR / "templates")))
