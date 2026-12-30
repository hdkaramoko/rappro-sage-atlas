"""Recette HTTP 4C, exclusivement sur des bases et fichiers synthétiques isolés."""

import copy
from contextlib import contextmanager, nullcontext
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryFile
from unittest import skipUnless
from unittest.mock import patch

from django.db import connection, connections
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook
from reconciliation_contract.corrected_jdd import HEADERS, MAX_DATA_ROWS, SHEET_NAME

from projects.models import Project, ProjectPortfolio

from . import test_campaigns as fixtures
from . import test_group_review as groups
from .business import confirm_inventory_link
from .corrected_jdd import ReconstructionBlocked, reconstruct_jdd
from .jdd_export import final_authorization
from .models import Campaign, CampaignDepartment, CampaignInventory
from .review_import import import_bundle


@contextmanager
def independent_writer():
    alias = "jdd_http_test_writer"
    other = connection.copy(alias=alias)
    connections[alias] = other
    try:
        yield alias
    finally:
        other.close()
        del connections[alias]


@override_settings(SECRET_KEY="synthetic-jdd-export-http-only")
class ExportHTTPTests(TransactionTestCase):
    bundle = fixtures.CampaignTests.bundle

    def setUp(self):
        fixtures.CampaignTests.setUp(self)
        self.user.is_superuser = True
        self.user.save(update_fields=["is_superuser"])
        root = Path(__file__).resolve().parents[2]
        import_bundle(root / "examples/lot4a/mini_jdd.jsonl")
        self.campaign = Campaign.objects.get(is_current=True)
        self.url = reverse("reconciliation:exports")

    def selection(self, **filters):
        response = self.client.get(self.url, filters or {"mode": "portfolio"})
        self.assertEqual(response.status_code, 200, response.content.decode()[:500])
        return {
            "selection": response.context["selection"],
            "campaign": self.campaign.pk,
            "projects": list(response.context["selected_codes"]),
        }

    def test_only_superusers_can_preview_download_and_see_menu(self):
        selection = self.selection()
        for staff, superuser in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(staff=staff, superuser=superuser):
                type(self.user).objects.filter(pk=self.user.pk).update(
                    is_staff=staff, is_superuser=superuser
                )
                page = self.client.get(reverse("reconciliation:accounting-list"))
                self.assertEqual(page.status_code, 200)
                if superuser:
                    self.assertContains(page, f'href="{self.url}"')
                    self.assertEqual(self.client.get(self.url).status_code, 200)
                    response = self.download(selection)
                    self.assertEqual(response.status_code, 200)
                    response.close()
                else:
                    self.assertNotContains(page, f'href="{self.url}"')
                    with patch("reconciliation.export_views.generate") as generate:
                        self.assertEqual(self.client.get(self.url).status_code, 403)
                        response = self.download(selection)
                        self.assertEqual(response.status_code, 403)
                        self.assertNotIn("Content-Disposition", response)
                        generate.assert_not_called()

    def test_service_guards_reload_active_superuser_from_database(self):
        from django.core.exceptions import PermissionDenied

        from .jdd_export import authorize, generate

        for active, staff in ((True, False), (True, True), (False, True)):
            with self.subTest(active=active, staff=staff):
                type(self.user).objects.filter(pk=self.user.pk).update(
                    is_active=active, is_staff=staff, is_superuser=False
                )
                with self.assertRaises(PermissionDenied):
                    authorize(self.user.pk, ("P",))
                with self.assertRaises(PermissionDenied):
                    final_authorization(self.user.pk, self.campaign.pk, ("P",))
                with patch("reconciliation.jdd_export.write_corrected_jdd") as writer:
                    with self.assertRaises(PermissionDenied):
                        generate(self.user.pk, self.campaign.pk, ("P",))
                    writer.assert_not_called()
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=True)
        with self.assertRaises(PermissionDenied):
            final_authorization(self.user.pk, self.campaign.pk, ("P",))

    def test_revocation_after_generation_closes_file_before_delivery(self):
        from .corrected_jdd_excel import write_corrected_jdd

        selection = self.selection()
        handles = []

        def revoke(*args, **kwargs):
            output = write_corrected_jdd(*args, **kwargs)
            handles.append(output)
            type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=False)
            return output

        # SQLite ne permet pas cette écriture concurrente sous snapshot ; le test
        # PostgreSQL ci-dessous couvre la concurrence avec la vraie transaction.
        with (
            patch("reconciliation.jdd_export.coherent_read", nullcontext),
            patch("reconciliation.jdd_export.write_corrected_jdd", revoke),
        ):
            response = self.download(selection)
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("Content-Disposition", response)
        self.assertTrue(handles and all(handle.closed for handle in handles))

    def test_anonymous_get_and_post_require_login(self):
        anonymous = Client()
        for method in (anonymous.get, anonymous.post):
            response = method(self.url)
            self.assertEqual(response.status_code, 302)
            self.assertIn("next=", response.url)

    def download(self, selection=None):
        return self.client.post(self.url, selection or self.selection())

    def workbook(self, response):
        self.assertEqual(response.status_code, 200)
        data = b"".join(response.streaming_content)
        response.close()
        self.assertTrue(response.closed)
        return data, load_workbook(BytesIO(data))

    def add_project(self):
        project = Project.objects.create(code="Q", label="Deuxième projet")
        ProjectPortfolio.objects.create(user=self.user, project=project)
        original = self.campaign.inventory.get(source_id="001")
        source = copy.deepcopy(original.jdd_source)
        source["identity"][0] = "Q"
        CampaignInventory.objects.create(
            campaign=self.campaign,
            business_key="Q:2026:001",
            project_code="Q",
            source_id="001",
            fiscal_year=2026,
            data={**original.data, "project_code": "Q"},
            jdd_source=source,
        )
        CampaignDepartment.objects.create(
            campaign=self.campaign, project_code="P", consolidated="A"
        )
        CampaignDepartment.objects.create(
            campaign=self.campaign, project_code="Q", consolidated="B"
        )

    def test_authenticated_download_matches_4b_and_delivers_synthetic_example(self):
        from time import monotonic

        from django.templatetags.static import static

        preview = self.client.get(self.url, {"mode": "portfolio"})
        root = Path(__file__).resolve().parents[2]
        folder = root / ".work_app/lot4c"
        folder.mkdir(parents=True, exist_ok=True)
        html = preview.content.decode().replace(
            static(""), (root / "app-suivi-reconciliation/static").as_uri() + "/"
        )
        (folder / "preview.html").write_text(html, encoding="utf-8")
        started = monotonic()
        response = self.download()
        self.assertIn("JDD_corrige_P_", response["Content-Disposition"])
        self.assertNotIn("partiel", response["Content-Disposition"])
        data, workbook = self.workbook(response)
        self.assertEqual(workbook.sheetnames, [SHEET_NAME])
        sheet = workbook.active
        self.assertEqual(tuple(c.value for c in sheet[1]), HEADERS)
        self.assertEqual(sheet.freeze_panes, "A2")
        self.assertEqual(sheet.auto_filter.ref, "A1:AE3")
        expected = [r.as_source() for r in reconstruct_jdd(self.campaign, ["P"])]
        for row_number, values in enumerate(expected, 2):
            from datetime import date, datetime
            from decimal import ROUND_HALF_UP, Decimal

            from reconciliation_contract.corrected_jdd import MONETARY_COLUMNS, typed_row

            for index, expected_value in enumerate(typed_row(values), 1):
                actual = sheet.cell(row_number, index).value
                if isinstance(expected_value, Decimal):
                    actual = Decimal(str(actual))
                    if HEADERS[index - 1] in MONETARY_COLUMNS:
                        expected_value = expected_value.quantize(
                            Decimal("0.01"), rounding=ROUND_HALF_UP
                        )
                elif isinstance(expected_value, date) and not isinstance(expected_value, datetime):
                    actual = actual.date()
                self.assertEqual(actual, expected_value, HEADERS[index - 1])
        self.assertEqual(sheet["AE2"].value, "001")
        self.assertEqual(sheet["AA2"].data_type, "s")
        workbook.close()
        root = Path(__file__).resolve().parents[2] / ".work_app/lot4c"
        root.mkdir(parents=True, exist_ok=True)
        (root / "synthetic-http.xlsx").write_bytes(data)
        print(f"4C HTTP 2 lignes : {monotonic() - started:.3f}s, {len(data)} octets")

    def test_sync_capacity_boundary_on_synthetic_rows(self):
        from time import monotonic

        original = self.campaign.inventory.get(source_id="001")
        rows = []
        for index in range(3, 1001):
            identifier = f"{index:05}"
            source = copy.deepcopy(original.jdd_source)
            source["identity"][2] = identifier
            rows.append(
                CampaignInventory(
                    campaign=self.campaign,
                    business_key=f"P:2026:{identifier}",
                    project_code="P",
                    source_id=identifier,
                    fiscal_year=2026,
                    data={**original.data, "source_id": identifier},
                    jdd_source=source,
                )
            )
        CampaignInventory.objects.bulk_create(rows, batch_size=250)
        started = monotonic()
        response = self.download()
        data, book = self.workbook(response)
        self.assertEqual(book.active.max_row, 1001)
        book.close()
        print(f"4C HTTP 1000 lignes : {monotonic() - started:.3f}s, {len(data)} octets")

    def test_departments_projects_intersection_union_and_empty_selection(self):
        self.add_project()
        combined = self.selection(
            mode="selection", departments=["A", "B", "A"], projects=["Q", "P", "P"]
        )
        self.assertEqual(combined["projects"], ["P", "Q"])
        _, book = self.workbook(self.download(combined))
        consolidated = list(book.active.values)[1:]
        book.close()
        units = []
        for code in ("P", "Q"):
            _, book = self.workbook(
                self.download(self.selection(mode="selection", projects=[code]))
            )
            units += list(book.active.values)[1:]
            book.close()
        self.assertEqual(consolidated, units)
        intersected = self.selection(mode="selection", departments=["A"], projects=["P", "Q"])
        self.assertEqual(intersected["projects"], ["P"])
        self.assertEqual(self.selection(mode="portfolio")["projects"], ["P", "Q"])
        response = self.client.get(self.url, {"mode": "selection"})
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "Aucune ligne exportable", status_code=409)
        self.assertNotContains(response, "data-jdd-download", status_code=409)
        self.assertEqual(
            self.client.get(self.url, {"mode": "portfolio", "projects": "P"}).status_code, 409
        )

    def test_legacy_warning_partial_filename_and_blank_cells(self):
        path = self.bundle()
        import_bundle(path)
        self.campaign = Campaign.objects.get(is_current=True)
        preview = self.client.get(self.url, {"mode": "portfolio"})
        self.assertContains(preview, "Certaines données du JDD")
        response = self.download()
        self.assertIn("_partiel.xlsx", response["Content-Disposition"])
        _, book = self.workbook(response)
        self.assertIsNone(book.active["C2"].value)
        self.assertEqual(book.active["A2"].value, "P")
        book.close()

    def test_forgery_csrf_revocation_and_campaign_eligibility(self):
        selection = self.selection()
        self.assertEqual(
            self.client.get(self.url, {"mode": "selection", "projects": "SECRET"}).status_code, 403
        )
        forged = {**selection, "projects": ["P", "SECRET"]}
        self.assertEqual(self.download(forged).status_code, 403)
        self.assertEqual(self.download({**selection, "selection": "bad-token"}).status_code, 409)
        secured = Client(enforce_csrf_checks=True)
        secured.force_login(self.user)
        self.assertEqual(secured.post(self.url, selection).status_code, 403)
        secured.get(self.url, {"mode": "portfolio"})
        valid = secured.post(
            self.url, {**selection, "csrfmiddlewaretoken": secured.cookies["csrftoken"].value}
        )
        self.assertEqual(valid.status_code, 200)
        valid.close()
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=False)
        self.assertEqual(self.download(selection).status_code, 403)
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=True)
        Campaign.objects.filter(pk=self.campaign.pk).update(inventory_state="REDUCED")
        self.assertEqual(self.download(selection).status_code, 409)
        self.assertContains(self.client.get(self.url), "Aucune campagne courante")
        anonymous = Client()
        self.assertEqual(anonymous.get(self.url).status_code, 302)

    def test_capacity_is_refused_before_writer_without_large_file(self):
        selection = self.selection()
        with (
            override_settings(JDD_EXPORT_MAX_ROWS=1),
            patch("reconciliation.jdd_export.write_corrected_jdd") as writer,
        ):
            # La page utilise désormais le plafond du différé ; l'ancien POST reste borné.
            self.assertEqual(self.client.get(self.url, {"mode": "portfolio"}).status_code, 200)
            self.assertEqual(self.download(selection).status_code, 409)
            writer.assert_not_called()
        with patch(
            "reconciliation.export_views.counts",
            return_value={"atlas": MAX_DATA_ROWS + 1, "generated": 0, "total": MAX_DATA_ROWS + 1},
        ):
            self.assertEqual(self.client.get(self.url, {"mode": "portfolio"}).status_code, 409)

    def test_late_block_closes_private_temporary_and_never_delivers_file(self):
        selection = self.selection()
        handles = []

        def temporary(*args, **kwargs):
            handle = TemporaryFile(*args, **kwargs)
            handles.append(handle)
            return handle

        def broken(campaign, codes):
            actual = reconstruct_jdd(campaign, codes)

            class Interrupted:
                summary = actual.summary

                def __iter__(self):
                    stream = iter(actual)
                    yield next(stream)
                    raise ReconstructionBlocked("invalid_source", "Synthétique")

            return Interrupted()

        with (
            patch("reconciliation.jdd_export.reconstruct_jdd", broken),
            patch("reconciliation.corrected_jdd_excel.TemporaryFile", temporary),
        ):
            response = self.download(selection)
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("Content-Disposition", response)
        self.assertTrue(handles and all(handle.closed for handle in handles))

    @override_settings(JDD_EXPORT_MAX_BYTES=32 * 1024 * 1024)
    def test_default_byte_budget_refuses_oversized_file_before_download(self):
        """Exerce les 32 Mio réels sans générer un gros jeu de données métier."""
        from .corrected_jdd_excel import write_corrected_jdd

        selection = self.selection()
        handles = []

        def oversized(*args, **kwargs):
            output = write_corrected_jdd(*args, **kwargs)
            handles.append(output)
            # Allongement artificiel : teste le garde, pas le coût de génération.
            output.truncate(32 * 1024 * 1024 + 1)
            output.seek(0)
            return output

        with patch("reconciliation.jdd_export.write_corrected_jdd", oversized):
            response = self.download(selection)
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "Le fichier dépasse la capacité actuelle", status_code=409)
        self.assertNotIn("Content-Disposition", response)
        self.assertFalse(response.streaming)
        self.assertTrue(handles and all(handle.closed for handle in handles))

    def test_individual_distribution_displays_existing_structured_amounts(self):
        from decimal import Decimal

        from .export_views import block_message

        precise = ReconstructionBlocked(
            "individual_distribution",
            "Synthétique",
            project="P",
            source_id="A",
            retained=Decimal("60"),
            assigned=Decimal("59.999999999"),
        )
        self.assertIn("59,999999999", block_message(precise))
        groups.GroupReviewTests.load(self, amounts=("60", "40"), proof_amounts=("100",), lot2=True)
        self.campaign = Campaign.objects.get(is_current=True)
        observation = self.campaign.inventory.get(source_id="1")
        entry = self.campaign.sage_inventory.get()
        confirm_inventory_link(
            observation.pk,
            self.user,
            entry_ids=[entry.pk],
            amounts={str(entry.pk): "59.99"},
            comment="Part dans la tolérance",
            expected_version=observation.business_version,
        )
        response = self.download()
        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(BytesIO(b"".join(response.streaming_content)), read_only=True)
        values = list(workbook.active.iter_rows(values_only=True))
        self.assertEqual((values[1][16], values[1][17]), (60, 59.99))
        workbook.close()
        response.close()
        # Une part réellement hors du contrat reste bloquée et diagnostiquée.
        from .models import ManualAllocation

        ManualAllocation.objects.filter(link__inventory=observation, active=True).update(amount="60.02")
        response = self.download()
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "ligne Atlas 1", status_code=409)
        self.assertContains(response, "60,00", status_code=409)
        self.assertContains(response, "60,02", status_code=409)
        self.assertNotIn("Content-Disposition", response)

    @skipUnless(connection.vendor == "postgresql", "Concurrence réelle PostgreSQL")
    def test_concurrent_campaign_switch_is_seen_outside_repeatable_read(self):
        selection = self.selection()

        def switch(user_id, campaign_id, codes):
            with independent_writer() as alias:
                with connections[alias].cursor() as cursor:
                    cursor.execute("SELECT pg_try_advisory_lock(%s)", [734129828])
                    self.assertFalse(
                        cursor.fetchone()[0]
                    )  # garde de conservation réellement détenu
                Campaign.objects.using(alias).filter(pk=campaign_id).update(is_current=False)
                Campaign.objects.using(alias).create(
                    name="Nouvelle campagne", scope="test", is_current=True
                )
            self.assertTrue(Campaign.objects.get(pk=campaign_id).is_current)  # ancien snapshot
            final_authorization(user_id, campaign_id, codes)  # voit le nouvel état

        with patch("reconciliation.jdd_export.final_authorization", switch):
            response = self.download(selection)
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("Content-Disposition", response)

    @skipUnless(connection.vendor == "postgresql", "Concurrence réelle PostgreSQL")
    def test_concurrent_revocation_discards_finalized_temporary(self):
        selection = self.selection()
        handles = []

        def temporary(*args, **kwargs):
            handle = TemporaryFile(*args, **kwargs)
            handles.append(handle)
            return handle

        def revoke(user_id, campaign_id, codes):
            with independent_writer() as alias:
                type(self.user).objects.using(alias).filter(pk=user_id).update(is_superuser=False)
            final_authorization(user_id, campaign_id, codes)

        with (
            patch("reconciliation.jdd_export.final_authorization", revoke),
            patch("reconciliation.corrected_jdd_excel.TemporaryFile", temporary),
        ):
            response = self.download(selection)
        self.assertEqual(response.status_code, 403)
        self.assertTrue(handles and all(h.closed for h in handles))
