"""Recette des filtres sur SQLite jetable ; captures et mesures dans .work_app."""

# ruff: noqa: E501  # Les expressions JavaScript sont transmises telles quelles à CDP.
import base64
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from wsgiref.simple_server import make_server

from check_salary_ux_browser import ROOT, Browser, QuietHandler, QuietServer


def main():
    output = ROOT / ".work_app/filter-journey-browser"
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / "app-suivi-reconciliation"))
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.import_test_settings"
    with tempfile.TemporaryDirectory(prefix="filter-ux-", ignore_cleanup_errors=True) as folder:
        from django.conf import settings

        settings.DATABASES = {
            "default": {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": str(Path(folder) / "test.sqlite3"),
            }
        }
        settings.ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]
        settings.SESSION_COOKIE_SECURE = settings.CSRF_COOKIE_SECURE = (
            settings.SECURE_SSL_REDIRECT
        ) = False
        import django

        django.setup()
        from django.contrib.staticfiles.handlers import StaticFilesHandler
        from django.core.management import call_command
        from django.core.wsgi import get_wsgi_application
        from django.test import Client
        from reconciliation_contract.matrix import POLICY

        from reconciliation.accounting import refresh_project
        from reconciliation.models import (
            CampaignMatrixProject,
            LineReview,
            ReconciliationTransaction,
            ReviewGroup,
        )
        from reconciliation.test_salary_focus import SalaryFocusTests

        call_command("migrate", verbosity=0)
        case = SalaryFocusTests("test_navigation_and_cadrage_components")
        case.client = Client()
        case.setUp()
        case.sage(document="ODS-SYNTH")
        incomplete = case.atlas(document="ODS-INCOMPLETE", label="Projet synthétique de contrôle")
        incomplete.sage_missing_mask = 1
        incomplete.save()
        transaction = ReconciliationTransaction.objects.create(
            project=case.project,
            business_key="UX-SYNTH",
            source_id="UX-SYNTH",
            reference="UX-SYNTH",
            label="Recette interface",
            atlas_label="Ligne synthétique",
            bap_status="Envoyé SAGE",
            total_project_charges="100",
            total_sage_charges="100",
        )
        group = ReviewGroup.objects.create(
            project=case.project,
            key="UX-SYNTH",
            rule="UNMATCHED",
            match_status="UNMATCHED",
            sage_total="0",
        )
        LineReview.objects.create(transaction=transaction, group=group, campaign=case.campaign)
        case.generate(case.sage(document="ODS-GENERATED"))
        refresh_project(case.campaign, "P")
        case.campaign.metadata["matrix_policy"] = POLICY
        case.campaign.save()
        CampaignMatrixProject.objects.create(campaign=case.campaign, project_code="P")
        server = make_server(
            "127.0.0.1",
            0,
            StaticFilesHandler(get_wsgi_application()),
            server_class=QuietServer,
            handler_class=QuietHandler,
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = None
        measurements = []
        try:
            browser = Browser(Path(folder) / "edge")
            base = f"http://127.0.0.1:{server.server_port}"
            browser.request("Network.enable")
            browser.request("Network.setCacheDisabled", {"cacheDisabled": True})
            browser.request(
                "Network.setCookie",
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": case.client.cookies[settings.SESSION_COOKIE_NAME].value,
                    "url": base,
                },
            )
            views = {
                "sent": "/rapprochements/validation/",
                "reexamination": "/rapprochements/validation/?state=REEXAMINE",
                "incomplete": "/rapprochements/validation/?view=controls&channel=incomplete",
                "salary": "/rapprochements/validation/?view=controls&channel=salary",
                "financial": "/rapprochements/validation/?view=controls",
                "generated": "/rapprochements/validation/reaffectations/generees/",
            }

            def go(path):
                browser.request("Page.navigate", {"url": base + path})
                browser.wait(
                    "document.readyState === 'complete' && !!document.querySelector('.workspace-filter-fields')"
                )

            def click(selector, touch=False):
                point = browser.evaluate(
                    "(() => {const r=document.querySelector("
                    + json.dumps(selector)
                    + ").getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()"
                )
                if touch:
                    browser.request(
                        "Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]}
                    )
                    browser.request(
                        "Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}
                    )
                else:
                    for kind in ("mousePressed", "mouseReleased"):
                        browser.request(
                            "Input.dispatchMouseEvent",
                            {"type": kind, "button": "left", "clickCount": 1, **point},
                        )

            for mode in ("missing", "available", "no_campaign"):
                case.campaign.metadata["matrix_policy"] = POLICY if mode == "available" else ""
                case.campaign.is_current = mode != "no_campaign"
                case.campaign.save()
                for name, path in views.items():
                    go(path)
                    for collapsed in (False, True):
                        browser.evaluate(
                            f"document.body.classList.toggle('sidebar-collapsed', {str(collapsed).lower()})"
                        )
                        time.sleep(0.25)
                        for width in (1366, 1440, 1536, 1850, 1920, 768, 390):
                            browser.request(
                                "Emulation.setDeviceMetricsOverride",
                                {
                                    "width": width,
                                    "height": 1000,
                                    "deviceScaleFactor": 1,
                                    "mobile": False,
                                },
                            )
                            # Le changement de seuil mobile anime aussi la marge du contenu.
                            time.sleep(0.25)
                            result = browser.evaluate("""(() => {
                              const grid=document.querySelector('.workspace-filter-fields');
                              const controls=[...grid.children].map(e=>{const r=e.getBoundingClientRect();return {width:r.width,top:r.top,bottom:r.bottom}});
                              const form=grid.closest('form');
                              const main=document.querySelector('main');
                              return {controls, overflow:form.scrollWidth>form.clientWidth, pageOverflow:document.documentElement.scrollWidth>innerWidth,
                                mainMargin:getComputedStyle(main).marginLeft,mainWidth:main.clientWidth,innerWidth,bodyClass:document.body.className};
                            })()""")
                            measurements.append(
                                dict(
                                    mode=mode,
                                    view=name,
                                    collapsed=collapsed,
                                    viewport=width,
                                    **result,
                                )
                            )
                            if result["overflow"] or result["pageOverflow"]:
                                (output / "overflow.png").write_bytes(
                                    base64.b64decode(
                                        browser.request(
                                            "Page.captureScreenshot", {"format": "png"}
                                        )["data"]
                                    )
                                )
                            assert not result["overflow"] and not result["pageOverflow"], (
                                measurements[-1]
                            )
                            sizes = result["controls"]
                            assert (
                                sizes[-1]["width"] > max(r["width"] for r in sizes[:-1])
                                or width == 390
                            ), measurements[-1]
                            if width >= 1366:
                                assert (
                                    max(r["top"] for r in sizes) - min(r["top"] for r in sizes) < 1
                                ), measurements[-1]
                                assert (
                                    max(r["bottom"] for r in sizes)
                                    - min(r["bottom"] for r in sizes)
                                    < 1
                                ), measurements[-1]
                            if width in (768, 390):
                                panels = browser.evaluate("""(() => {
                                  const grid=document.querySelector('.workspace-filter-fields');
                                  const before=grid.getBoundingClientRect().height;
                                  return [...grid.querySelectorAll('details')].map(menu=>{
                                    menu.open=true;
                                    const r=menu.querySelector('fieldset').getBoundingClientRect();
                                    const stable=grid.getBoundingClientRect().height===before;
                                    menu.open=false;
                                    return {left:r.left,right:r.right,stable};
                                  });
                                })()""")
                                assert all(
                                    p["left"] >= 0 and p["right"] <= width and p["stable"]
                                    for p in panels
                                ), (name, width, panels)
                            if mode == "available" and not collapsed and width in (1440, 390):
                                (output / f"{name}-{width}.png").write_bytes(
                                    base64.b64decode(
                                        browser.request(
                                            "Page.captureScreenshot", {"format": "png"}
                                        )["data"]
                                    )
                                )
                    browser.request(
                        "Emulation.setDeviceMetricsOverride",
                        {"width": 1440, "height": 1000, "deviceScaleFactor": 1, "mobile": False},
                    )
                    browser.evaluate("document.body.classList.remove('sidebar-collapsed')")
                    time.sleep(0.25)
                    if mode == "available":
                        for value, label in (("yes", "Oui"), ("no", "Non"), ("", "Tous")):
                            click(".single-filter summary")
                            click(f'.single-filter input[value="{value}"]')
                            assert (
                                browser.evaluate(
                                    "document.querySelector('.single-filter [data-filter-summary]').textContent.trim()"
                                )
                                == label
                            )
                            assert (
                                browser.evaluate(
                                    "new FormData(document.querySelector('.single-filter').closest('form')).getAll('matrix').length"
                                )
                                == 1
                            )
                            browser.evaluate(
                                "document.querySelector('.single-filter summary').focus()"
                            )
                            browser.key("Escape", "Escape", 27)
                            assert browser.evaluate(
                                "!document.querySelector('.single-filter details').open"
                            )
                            browser.evaluate(
                                "document.querySelector('.single-filter').closest('form').requestSubmit()"
                            )
                            browser.wait(
                                "document.readyState === 'complete' && new URL(location.href).searchParams.get('matrix') === "
                                + json.dumps(value)
                            )
                        click(".single-filter summary")
                        click("h1")
                        assert browser.evaluate(
                            "!document.querySelector('.single-filter details').open"
                        )
                    else:
                        assert browser.evaluate(
                            "document.querySelector('.single-filter fieldset').disabled && !new FormData(document.querySelector('.single-filter').closest('form')).has('matrix')"
                        )
                        before = browser.evaluate(
                            "document.querySelector('.workspace-filter-fields').getBoundingClientRect().height"
                        )
                        browser.evaluate(
                            "document.querySelector('.single-filter [data-help-tip]').focus()"
                        )
                        time.sleep(0.1)
                        browser.key(" ", "Space", 32)
                        assert browser.evaluate(
                            "document.querySelector('.single-filter [data-help-tip]').getAttribute('aria-expanded') === 'true'"
                        ), (
                            mode,
                            name,
                            browser.evaluate(
                                "({active:document.activeElement.outerHTML, tip:document.querySelector('.single-filter [data-help-tip]').outerHTML,rect:document.querySelector('.single-filter [data-help-tip]').getBoundingClientRect().toJSON(),scrollY,helpScript:!!document.querySelector('[data-help-shell]')})"
                            ),
                        )
                        assert before == browser.evaluate(
                            "document.querySelector('.workspace-filter-fields').getBoundingClientRect().height"
                        )
                        browser.key("Escape", "Escape", 27)
                        browser.request("Emulation.setTouchEmulationEnabled", {"enabled": True})
                        click(".single-filter [data-help-tip]", touch=True)
                        assert browser.evaluate(
                            "document.querySelector('.single-filter [data-help-tip]').getAttribute('aria-expanded') === 'true'"
                        )
                        browser.key("Escape", "Escape", 27)
                        browser.request("Emulation.setTouchEmulationEnabled", {"enabled": False})
            # Chaque volet reste directement accessible depuis les deux autres.
            for source in ("incomplete", "salary", "financial"):
                for target, label in enumerate(
                    (
                        "Comptabilisés incomplets",
                        "Focus réaffectations de salaire",
                        "Contrôles financiers",
                    )
                ):
                    go(views[source])
                    browser.evaluate(
                        f"document.querySelectorAll('[aria-label=\"Parcours du contrôle des montants\"] a')[{target}].click()"
                    )
                    browser.wait(
                        "document.readyState === 'complete' && document.querySelector('[aria-label=\"Parcours du contrôle des montants\"] [aria-current]')?.textContent === "
                        + json.dumps(label)
                    )
            # Zoom 200 % : largeur CSS équivalente et libellé de projet long.
            go(views["financial"])
            browser.request(
                "Emulation.setDeviceMetricsOverride",
                {"width": 720, "height": 500, "deviceScaleFactor": 2, "mobile": False},
            )
            browser.evaluate(
                "document.querySelector('[data-multi-filter] [data-filter-summary]').textContent='Un libellé synthétique particulièrement long pour vérifier le retour adapté'"
            )
            assert browser.evaluate(
                "document.querySelector('form.workspace-filters').scrollWidth <= document.querySelector('form.workspace-filters').clientWidth"
            )
            (output / "measurements.json").write_text(
                json.dumps(measurements, indent=2), encoding="utf-8"
            )
            print(
                f"OK: {len(measurements)} mesures, radios, clavier, Échap, extérieur et aide tactile. Captures: {output}"
            )
        finally:
            (output / "measurements.json").write_text(
                json.dumps(measurements, indent=2), encoding="utf-8"
            )
            if browser:
                browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
