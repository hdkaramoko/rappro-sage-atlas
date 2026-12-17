"""Reproduce and verify info tip layout using synthetic data and Edge/CDP.

Run from the repository root with --phase before or after. Screenshots and
computed geometry are retained under .work_app; no business database is used.
"""

# ruff: noqa: E501
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from check_session_browser import APP, CDP, ROOT, free_port


def serve(folder, port):
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.import_test_settings"
    os.environ["DJANGO_ENV"] = "development"
    os.environ["MATCHING_STORAGE_BACKEND"] = "filesystem"
    os.environ.pop("IMPORT_TEST_POSTGRES", None)
    sys.path.insert(0, str(APP))
    import django
    from django.conf import settings

    settings.DATABASES["default"]["NAME"] = str(folder / "fixture.sqlite3")
    settings.DEBUG = True
    settings.STATIC_URL = "/static/"
    settings.FORCE_SCRIPT_NAME = None
    settings.ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    settings.LOGGING = {"version": 1, "disable_existing_loggers": True}
    django.setup()
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.management import call_command
    from django.core.wsgi import get_wsgi_application
    from django.test import Client
    from django.urls import reverse

    from reconciliation.accounting import refresh_project
    from reconciliation.test_group_review import GroupReviewTests
    from reconciliation.test_salary_focus import SalaryFocusTests

    call_command("migrate", verbosity=0)
    fixture = GroupReviewTests()
    fixture.client = Client()
    fixture.setUp()
    line = fixture.load(lot2=True)
    fixture.user.set_password("browser-test-only")
    fixture.user.save()
    salary = SalaryFocusTests()
    salary.campaign, salary.user = line.campaign, fixture.user
    salary.sage(document="ODS-READY")
    salary.sage(document="ODS-REVIEW")
    salary.atlas(document="ODS-REVIEW", label="Candidat à vérifier", party="AUTRE", amount="-90")
    refresh_project(line.campaign, "P")
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                "detail": reverse("reconciliation:review-detail", args=[line.pk]),
                "username": fixture.user.username,
            }
        ),
        encoding="utf-8",
    )
    from wsgiref.simple_server import WSGIRequestHandler, make_server

    class Quiet(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    make_server(
        "127.0.0.1", port, StaticFilesHandler(get_wsgi_application()), handler_class=Quiet
    ).serve_forever()


def main(phase):
    folder = Path(tempfile.mkdtemp(prefix=f"info-tips-{phase}-", dir=ROOT / ".work_app"))
    port, browser_port = free_port(), free_port()
    origin = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(
        [sys.executable, __file__, "--serve", str(folder), str(port)],
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    browser = None
    metrics = {}
    try:
        for _ in range(250):
            if (folder / "manifest.json").exists():
                try:
                    urllib.request.urlopen(origin + "/health/live/", timeout=1).close()
                    break
                except OSError:
                    pass
            time.sleep(0.1)
        else:
            raise AssertionError("Fixture server unavailable")
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        browser = subprocess.Popen(
            [
                "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
                "--headless",
                "--disable-gpu",
                "--no-first-run",
                "--disable-background-networking",
                f"--remote-debugging-port={browser_port}",
                "--user-data-dir=" + str(folder / "edge"),
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        for _ in range(100):
            try:
                tabs = json.load(
                    urllib.request.urlopen(f"http://127.0.0.1:{browser_port}/json", timeout=1)
                )
                break
            except OSError:
                time.sleep(0.1)
        tab = CDP(next(t for t in tabs if t["type"] == "page")["webSocketDebuggerUrl"])
        tab.call("Page.bringToFront")
        tab.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
        tab.navigate(origin + "/connexion/")
        tab.evaluate(
            "document.querySelector('[name=username]').value="
            + json.dumps(manifest["username"])
            + ";document.querySelector('[name=password]').value='browser-test-only';document.querySelector('.login-form').requestSubmit()"
        )
        tab.wait("!!document.querySelector('#dashboard-department')")

        def screenshot(name):
            (folder / f"{name}.png").write_bytes(
                base64.b64decode(tab.call("Page.captureScreenshot", {"format": "png"})["data"])
            )

        def size(width):
            tab.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": width, "height": 1000, "deviceScaleFactor": 1, "mobile": False},
            )

        def geometry():
            return tab.evaluate("""(()=>{
              const rect=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height}};
              const fields=document.querySelector('.workspace-filter-fields');
              return {children:[...fields.children].map(e=>({tag:e.tagName,text:e.textContent.trim().slice(0,35),...rect(e)})),
                directTips:fields.querySelectorAll(':scope > [data-help-tip]').length,
                tips:[...fields.querySelectorAll('[data-help-tip]')].map(e=>({parent:e.parentElement.tagName,...rect(e),minHeight:getComputedStyle(e).minHeight,alignSelf:getComputedStyle(e).alignSelf})),
                search:rect(fields.querySelector('.search-field')), columns:getComputedStyle(fields).gridTemplateColumns};})()""")

        def field_geometry():
            return tab.evaluate("""(()=>{const form=document.querySelector('[data-review-form]');
              return [...form.querySelectorAll('[data-edit-field]')].slice(0,2).map(e=>{
                const r=n=>{const x=n.getBoundingClientRect();return {x:x.x,y:x.y,height:x.height,width:x.width}};
                return {label:e.querySelector('legend').textContent.trim(),legend:r(e.querySelector('legend')),source:r(e.querySelector('.source-value')),controls:r(e.querySelector('.edit-controls')),tip:e.querySelector('[data-help-tip]')?r(e.querySelector('[data-help-tip]')):null};});})()""")

        for width in [1600, 390]:
            size(width)
            tab.navigate(origin + "/rapprochements/validation/")
            tab.wait("!!document.querySelector('.workspace-filter-fields')")
            metrics[f"filters-{width}"] = geometry()
            screenshot(f"filters-{width}")
            if phase == "after":
                assert metrics[f"filters-{width}"]["directTips"] == 0
                assert all(
                    abs(t["width"] - t["height"]) < 0.5 for t in metrics[f"filters-{width}"]["tips"]
                )
                if width == 1600:
                    children = metrics[f"filters-{width}"]["children"]
                    assert len(children) == 7, children
                    assert (
                        max(c["y"] + c["height"] for c in children)
                        - min(c["y"] + c["height"] for c in children)
                        < 1
                    ), children
                    assert metrics[f"filters-{width}"]["search"]["width"] > children[0]["width"] * 2
                else:
                    assert metrics[f"filters-{width}"]["search"]["width"] <= 390
                verify_filters(tab, screenshot, width)
                verify_table(tab, screenshot, width)
            tab.navigate(origin + manifest["detail"])
            if tab.evaluate("!!document.querySelector('[data-decision-tab=individual]')"):
                tab.evaluate("document.querySelector('[data-decision-tab=individual]').click()")
            tab.evaluate("document.querySelector('#decision-workspace').scrollIntoView()")
            metrics[f"fields-{width}"] = field_geometry()
            screenshot(f"fields-{width}")
            if phase == "after":
                fields = metrics[f"fields-{width}"]
                if width == 1600:
                    for part in ["legend", "source", "controls"]:
                        assert abs(fields[0][part]["y"] - fields[1][part]["y"]) < 1, fields
                verify_form(tab, screenshot, width)
        if phase == "after":
            verify_other_views(tab, origin, screenshot)
        (folder / "geometry.json").write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {"phase": phase, "artifacts": str(folder)}, ensure_ascii=True
            ),
            flush=True,
        )
    finally:
        if browser:
            browser.terminate()
        server.terminate()


def assert_popup(tab):
    tab.wait("!!document.querySelector('.help-popover')")
    assert tab.evaluate(
        """(()=>{const p=document.querySelector('.help-popover'),r=p.getBoundingClientRect();return r.left>=12 && r.right<=document.documentElement.clientWidth-11 && r.top>=11 && r.bottom<=innerHeight-11 && p.matches(':popover-open') && p.contains(document.elementFromPoint(r.left+20,r.top+20));})()"""
    )


def escape(tab):
    tab.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape"})
    tab.wait("!document.querySelector('.help-popover')")


def activate_with_space(tab):
    tab.call(
        "Input.dispatchKeyEvent",
        {"type": "keyDown", "key": " ", "code": "Space", "windowsVirtualKeyCode": 32},
    )
    tab.call(
        "Input.dispatchKeyEvent",
        {"type": "keyUp", "key": " ", "code": "Space", "windowsVirtualKeyCode": 32},
    )


def verify_filters(tab, screenshot, width):
    tab.evaluate("""window.originMenu=document.querySelector('[data-multi-filter]:has([name=validation_source])');window.originTip=originMenu.querySelector('[data-help-tip]');originTip.scrollIntoView({block:'center'});
      window.submits=0;window.summaryClicks=0;
      originMenu.querySelector('summary').addEventListener('click',()=>summaryClicks++);
      originMenu.closest('form').addEventListener('submit',()=>submits++);
      document.querySelector('.search-field input').value='Saisie conservée';
      window.gridSnapshot=()=>JSON.stringify([...document.querySelector('.workspace-filter-fields').children].map(e=>{const r=e.getBoundingClientRect();return [r.x,r.y,r.width,r.height]}));
      window.beforeGrid=gridSnapshot();originTip.click();""")
    assert_popup(tab)
    assert tab.evaluate(
        "beforeGrid===gridSnapshot() && !originMenu.open && summaryClicks===0 && submits===0 && document.querySelector('.search-field input').value==='Saisie conservée'"
    )
    assert tab.evaluate("document.querySelector('#context-help-tip-title').textContent==='Origine'")
    screenshot(f"filter-popup-{width}")
    tab.evaluate("originTip.click()")
    assert tab.evaluate("!document.querySelector('.help-popover') && beforeGrid===gridSnapshot()")
    tab.evaluate("originTip.focus()")
    activate_with_space(tab)
    assert_popup(tab)
    escape(tab)
    assert tab.evaluate("document.activeElement===originTip && beforeGrid===gridSnapshot()")
    tab.evaluate("originMenu.querySelector('summary').click()")
    tab.wait("originMenu.open")
    tab.evaluate("originTip.click()")
    assert_popup(tab)
    assert tab.evaluate("originMenu.open && summaryClicks===1")
    tab.evaluate(
        "document.querySelector('.help-popover-close').focus();document.querySelector('.help-popover-close').click()"
    )
    assert tab.evaluate("document.activeElement===originTip && originMenu.open")
    tab.evaluate("originMenu.querySelector('summary').click()")
    tab.wait("!originMenu.open")
    if width == 390:
        tab.call("Emulation.setTouchEmulationEnabled", {"enabled": True})
        x, y = tab.evaluate(
            "(()=>{const r=originTip.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})()"
        )
        tab.call(
            "Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]}
        )
        tab.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        assert_popup(tab)
        escape(tab)
        tab.call("Emulation.setTouchEmulationEnabled", {"enabled": False})
    tab.evaluate(
        "originMenu.querySelector('summary').click();const box=originMenu.querySelector('[value=MANUAL]');box.checked=true;box.dispatchEvent(new Event('change',{bubbles:true}))"
    )
    assert tab.evaluate(
        "originMenu.querySelector('[data-filter-summary]').textContent==='1 sélection(s)'"
    )
    tab.evaluate("originMenu.querySelector('summary').click()")


def verify_table(tab, screenshot, width):
    tab.evaluate("""window.tableTip=document.querySelector('th [data-help-tip]');tableTip.scrollIntoView({block:'center',inline:'center'});
      window.headerClicks=0;tableTip.closest('th').addEventListener('click',()=>headerClicks++);
      window.tableSnapshot=()=>JSON.stringify([...tableTip.closest('table').querySelectorAll('tr')].map(e=>[e.offsetWidth,e.offsetHeight]));
      window.beforeTable=tableSnapshot();tableTip.click();""")
    assert_popup(tab)
    assert tab.evaluate("headerClicks===0 && beforeTable===tableSnapshot() && submits===0")
    screenshot(f"table-popup-{width}")
    tab.evaluate("tableTip.closest('.table-scroll').scrollLeft+=20")
    tab.wait(
        "!document.querySelector('.help-popover') || document.querySelector('.help-popover').getBoundingClientRect().left>=12"
    )
    if tab.evaluate("!!document.querySelector('.help-popover')"):
        assert_popup(tab)
        escape(tab)
    assert tab.evaluate("beforeTable===tableSnapshot()")
    # The adjacent column filter must still open normally, above a sticky table.
    tab.evaluate(
        "window.columnButton=document.querySelector('.column-filter-trigger');columnButton.scrollIntoView({block:'center',inline:'center'});columnButton.click()"
    )
    tab.wait("!!document.querySelector('.column-filter-panel:popover-open')")
    tab.evaluate("document.querySelector('.column-filter-panel:popover-open').hidePopover()")


def verify_form(tab, screenshot, width):
    tab.evaluate("""window.amountTip=document.querySelector('[data-edit-field] [data-help-tip]');amountTip.scrollIntoView({block:'end'});
      window.formSnapshot=()=>JSON.stringify([...document.querySelectorAll('[data-edit-field]')].map(e=>{const s=e.querySelector('.source-value').getBoundingClientRect(),c=e.querySelector('.edit-controls').getBoundingClientRect();return [s.x,s.y,s.width,s.height,c.x,c.y,c.width,c.height]}));
      window.beforeForm=formSnapshot();window.formSubmits=0;
      document.querySelector('[data-review-form]').addEventListener('submit',()=>formSubmits++);
      document.querySelector('[name=comment]').value='Commentaire non enregistré';
      amountTip.click();""")
    assert_popup(tab)
    assert tab.evaluate(
        "beforeForm===formSnapshot() && formSubmits===0 && document.querySelector('[name=comment]').value==='Commentaire non enregistré'"
    )
    assert tab.evaluate("document.querySelector('.help-popover').dataset.placement==='above'")
    screenshot(f"form-popup-{width}")
    tab.evaluate(
        "document.querySelector('.help-popover-close').focus();document.querySelector('.help-popover-close').click()"
    )
    assert tab.evaluate("document.activeElement===amountTip && beforeForm===formSnapshot()")
    tab.evaluate(
        "amountTip.click();document.querySelector('[name=comment]').focus();document.querySelector('[name=comment]').click()"
    )
    assert tab.evaluate(
        "!document.querySelector('.help-popover') && document.activeElement.matches('[name=comment]') && document.querySelector('[name=comment]').value==='Commentaire non enregistré' && formSubmits===0"
    )


def verify_other_views(tab, origin, screenshot):
    tab.call(
        "Emulation.setDeviceMetricsOverride",
        {"width": 1600, "height": 1000, "deviceScaleFactor": 1, "mobile": False},
    )
    for suffix in [
        "/",
        "/rapprochements/validation/?view=controls",
        "/rapprochements/validation/?view=controls&channel=incomplete",
        "/rapprochements/validation/?view=controls&channel=salary&salary_state=REVIEW",
        "/rapprochements/validation/reaffectations/generees/",
    ]:
        tab.navigate(origin + suffix)
        tab.wait("!!document.querySelector('[data-help-tip]')")
        assert tab.evaluate(
            "[...document.querySelectorAll('[data-help-tip]')].every(e=>{const r=e.getBoundingClientRect();return Math.abs(r.width-r.height)<.5})"
        )
        tab.evaluate(
            "window.otherTip=document.querySelector('[data-help-tip]');otherTip.scrollIntoView({block:'center',inline:'center'});otherTip.click()"
        )
        assert_popup(tab)
        escape(tab)
        assert tab.evaluate("document.activeElement===otherTip")
    # The general panel keeps its existing open/close behavior.
    tab.evaluate("document.querySelector('[data-help-toggle]').click()")
    assert tab.evaluate("!document.querySelector('#context-help-panel').hidden")
    tab.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape"})
    assert tab.evaluate("document.querySelector('#context-help-panel').hidden")
    screenshot("other-views")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--serve":
        serve(Path(sys.argv[2]), int(sys.argv[3]))
    else:
        main(sys.argv[sys.argv.index("--phase") + 1] if "--phase" in sys.argv else "after")
