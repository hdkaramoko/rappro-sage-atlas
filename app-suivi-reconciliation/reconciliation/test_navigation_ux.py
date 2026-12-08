"""Synthetic acceptance tests for continuation, shared scope and exact assignments."""

from urllib.parse import parse_qs, urlencode, urlsplit

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.template.loader import render_to_string
from django.urls import reverse

from projects.models import ProjectPortfolio
from . import test_cascade_filters, test_group_review, test_ui
from .assignment_display import attach_validated_assignments
from .models import CampaignInventory, LineReview, ManualAllocation, ManualReconciliation
from .review import signature
from .test_incomplete_accounting import IncompleteFixture


class NextReviewTests(TestCase):
    setUp = test_ui.ReviewUITests.setUp
    make_line = test_ui.ReviewUITests.make_line

    def validate(self, line, origin=None):
        line.refresh_from_db()
        data = {"action": "VALIDATED", "version": line.version,
                "group_version": line.group.version, "source": signature(line),
                "comment": "Vérifié avec les justificatifs"}
        data.update({name + "_mode": "KEEP" for name in ("amount", "date", "document", "status")})
        url = reverse("reconciliation:review-detail", args=[line.pk])
        if origin:
            url += "?" + urlencode({"return": origin})
        return self.client.post(url, data, follow=True)

    def test_next_across_page_after_current_disappears_and_exact_return(self):
        lines = [self.line] + [self.make_line(str(i)) for i in range(26)]
        origin = reverse("reconciliation:reviews") + "?project=P&state=DRAFT&page_size=25&page=1&q=BAP-01"
        response = self.validate(lines[24], origin)
        self.assertContains(response, "Rapprochement suivant")
        next_url = response.context["next_review_url"]
        self.assertEqual(urlsplit(next_url).path, reverse("reconciliation:review-detail", args=[lines[25].pk]))
        self.assertEqual(parse_qs(urlsplit(next_url).query)["return"], [origin])
        self.assertEqual(response.context["return_url"], origin)
        self.assertEqual(self.client.get(origin).context["page"].paginator.count, 26)

    def test_end_without_wrapping_and_without_list_context(self):
        response = self.validate(self.line, reverse("reconciliation:reviews") + "?state=DRAFT")
        self.assertContains(response, "Aucun rapprochement ne suit dans cette liste")
        self.assertContains(response, "Retour aux rapprochements")
        response = self.validate(self.make_line("SECOND"))
        self.assertNotContains(response, "Rapprochement suivant")
        self.assertNotContains(response, "Aucun rapprochement ne suit")

    def test_tampered_completion_does_not_offer_navigation(self):
        response = self.client.get(reverse("reconciliation:review-detail", args=[self.line.pk]),
            {"return": reverse("reconciliation:reviews"), "completed": "forged"})
        self.assertNotContains(response, "Rapprochement suivant")


class CollectiveNextTests(TestCase):
    setUp = test_group_review.GroupReviewTests.setUp
    bundle = test_group_review.GroupReviewTests.bundle
    load = test_group_review.GroupReviewTests.load
    proposal = test_group_review.GroupReviewTests.proposal

    def test_success_skips_the_validated_group(self):
        line = self.load()
        proposal, assignments = self.proposal(line)
        origin = reverse("reconciliation:reviews") + "?state=&project=P"
        response = self.client.post(reverse("reconciliation:review-detail", args=[line.pk]) + "?" + urlencode({"return": origin}),
            {"action": "COLLECTIVE", "collective_token": proposal["token"],
             **{"group_refs_" + key: refs for key, refs in assignments.items()}}, follow=True)
        self.assertContains(response, "Rapprochement collectif validé")
        self.assertContains(response, "Aucun rapprochement ne suit dans cette liste")
        self.assertEqual(LineReview.objects.filter(state="VALIDATED").count(), 2)

    def test_exact_legacy_assignments_ignore_draft_rejected_and_stale(self):
        from .group_review import confirm_group
        from .models import ControlContribution
        line = self.load(lot2=True)
        proposal, assignments = self.proposal(line)
        confirm_group(line.pk, self.user, token=proposal["token"], assignments=assignments)
        entries = list(line.campaign.sage_inventory.all())
        attach_validated_assignments(entries, line.campaign, self.user)
        self.assertEqual([len(entry.validated_assignments) for entry in entries], [1, 1])
        # Historical persisted references may associate several validated Atlas lines.
        refs = [entry.entry_ref for entry in entries]
        ControlContribution.objects.update(entries=refs)
        attach_validated_assignments(entries, line.campaign, self.user)
        self.assertEqual([len(entry.validated_assignments) for entry in entries], [2, 2])
        html = render_to_string("components/validated_assignments.html", {"entry": entries[0]})
        self.assertIn("2 lignes Atlas", html)
        for state in ("DRAFT", "REJECTED"):
            LineReview.objects.filter(pk=line.pk).update(state=state)
            attach_validated_assignments(entries, line.campaign, self.user)
            self.assertEqual([len(entry.validated_assignments) for entry in entries], [1, 1])
        LineReview.objects.update(state="VALIDATED", source_signature="outdated")
        attach_validated_assignments(entries, line.campaign, self.user)
        self.assertTrue(all(not entry.validated_assignments for entry in entries))


class RememberedScopeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        test_cascade_filters.CascadeFilterTests.setUpTestData.__func__(cls)

    def setUp(self):
        self.client.force_login(self.user)

    def menus(self, **query):
        response = self.client.get(reverse("reconciliation:reviews"), query)
        self.assertEqual(response.status_code, 200)
        return {menu["name"]: menu["selected"] for menu in response.context["filter_menus"]}

    def test_scope_across_views_clear_and_project_search_switch_department(self):
        self.menus(department="D1", project=self.project.code)
        inherited = self.menus(view="controls", channel="incomplete")
        self.assertEqual(inherited["project"], [self.project.code])
        self.assertEqual(inherited["department"], ["D1"])
        switched = self.menus(q="B")
        self.assertEqual(switched["project"], ["B"])
        self.assertEqual(switched["department"], ["D2"])
        self.menus(department="", project="")
        cleared = self.menus(view="controls")
        self.assertEqual(cleared["project"], [])
        self.assertEqual(cleared["department"], [])

    def test_department_change_clears_incompatible_project_and_text_stays_local(self):
        self.menus(department="D1", project=self.project.code)
        menus = self.menus(department="D2", project=self.project.code)
        self.assertEqual(menus["project"], [])
        self.menus(q="texte libre")
        response = self.client.get(reverse("reconciliation:reviews"), {"view": "controls"})
        self.assertEqual(response.context["search"], "")

    def test_revoked_project_is_removed_on_next_request(self):
        self.menus(project="B")
        ProjectPortfolio.objects.filter(user=self.user, project__code="B").delete()
        self.assertEqual(self.menus()["project"], [])

    def test_accounting_section_does_not_inherit_or_overwrite_scope(self):
        self.menus(department="D1", project=self.project.code)
        response = self.client.get(reverse("reconciliation:accounting-list"), {"project": "B"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.menus()["project"], [self.project.code])

    def test_reset_link_explicitly_clears_remembered_scope(self):
        import re
        self.menus(department="D1", project=self.project.code)
        response = self.client.get(reverse("reconciliation:reviews"))
        reset = re.search(r'href="([^"]+)" class="reset-link"', response.content.decode()).group(1)
        self.client.get(reset.replace("&amp;", "&"))
        self.assertEqual(self.menus()["department"], [])
        self.assertEqual(self.menus()["project"], [])

    def test_inherited_project_absent_from_view_does_not_expand_results(self):
        self.menus(project="B")
        CampaignInventory.objects.filter(project_code="B").delete()
        response = self.client.get(reverse("reconciliation:reviews"), {"view": "controls", "channel": "incomplete"})
        self.assertEqual(response.context["page"].paginator.count, 0)
        menus = {menu["name"]: menu["selected"] for menu in response.context["filter_menus"]}
        self.assertEqual(menus["project"], ["B"])

    def test_inherited_scope_is_in_detail_return_even_if_session_changes(self):
        self.menus(department="D1", project=self.project.code)
        response = self.client.get(reverse("reconciliation:reviews"))
        query = parse_qs(urlsplit(response.wsgi_request.get_full_path()).query)
        self.assertEqual(query["department"], ["D1"])
        self.assertEqual(query["project"], [self.project.code])

    def test_project_removed_by_pole_does_not_return_on_next_view(self):
        self.menus(project="B")
        self.assertEqual(self.menus(pole="Other")["project"], [])
        self.assertEqual(self.menus(view="controls")["project"], [])


class AssignmentAndIncompleteNextTests(IncompleteFixture, TestCase):
    def test_exact_entry_current_confirmation_and_constant_batch_queries(self):
        self.correction()
        self.confirmation()
        entry = self.entry
        with CaptureQueriesContext(connection) as one:
            attach_validated_assignments([entry], self.campaign, self.user)
        self.assertEqual([item["number"] for item in entry.validated_assignments], [self.inventory().source_id])
        other = type(entry).objects.get(pk=entry.pk)
        other.pk = None
        other.record_id += "-different"
        other.entry_ref += "-different"
        other.save()
        with CaptureQueriesContext(connection) as two:
            attach_validated_assignments([entry, other], self.campaign, self.user)
        self.assertEqual(len(one), len(two))
        self.assertEqual(other.document, entry.document)
        self.assertEqual(other.validated_assignments, [])
        html = render_to_string("components/validated_assignments.html", {"entry": entry})
        self.assertIn("1 ligne Atlas", html)
        self.assertNotIn("<details open", html)
        self.assertIn(reverse("reconciliation:inventory-detail", args=[self.inventory().pk]), html)
        ManualReconciliation.objects.update(active=False)
        attach_validated_assignments([entry], self.campaign, self.user)
        self.assertEqual(entry.validated_assignments, [])

    def test_hidden_assignment_has_no_number_link_or_count(self):
        self.correction()
        self.confirmation()
        ProjectPortfolio.objects.filter(user=self.user).delete()
        attach_validated_assignments([self.entry], self.campaign, self.user)
        self.assertEqual(self.entry.validated_assignments, [])
        html = render_to_string("components/validated_assignments.html", {"entry": self.entry})
        self.assertIn("Détail des affectations indisponible", html)
        self.assertNotIn("<details", html)

    def test_incomplete_next_uses_original_filtered_project_queue(self):
        from .campaigns import insert_inventory
        from .inventory_navigation import confirmed_redirect
        from django.test import RequestFactory
        inventory = self.inventory()
        insert_inventory(self.campaign, [{**self.source, "source_id": "9999999"}])
        origin = reverse("reconciliation:incomplete-project", args=[inventory.project_code]) + "?resolution=active&page=1"
        self.correction()
        self.confirmation()
        url = reverse("reconciliation:inventory-detail", args=[inventory.pk])
        request = RequestFactory().get(url, {"return": origin})
        result = confirmed_redirect(request, inventory)
        response = self.client.get(result.url)
        following = CampaignInventory.objects.get(source_id="9999999")
        self.assertEqual(urlsplit(response.context["next_review_url"]).path,
                         reverse("reconciliation:inventory-detail", args=[following.pk]))
        self.assertEqual(response.context["return_url"], origin)
        self.assertTrue(ManualAllocation.objects.filter(active=True).exists())
