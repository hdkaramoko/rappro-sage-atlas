"""Recette Edge du HTML Django capturé, sans accès à une base métier."""

import json
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app-suivi-reconciliation/tools"))
from check_salary_ux_browser import Browser

OUT = ROOT / ".work_app/recette-ux-reexamen"


class Handler(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        path = urlsplit(path).path
        if "/static/" in path:
            return str(
                ROOT / "app-suivi-reconciliation/static" / path.split("/static/", 1)[1]
            )
        return str(OUT / "available.html")

    def log_message(self, *args):
        pass


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(
        prefix="reex-ux-", ignore_cleanup_errors=True
    ) as profile:
        browser = Browser(profile)
        try:
            browser.request(
                "Page.navigate", {"url": f"http://127.0.0.1:{server.server_port}/"}
            )
            browser.wait(
                "document.readyState === 'complete' && document.querySelector('[data-reex-panel=NONE]').hidden"
            )
            checks = browser.evaluate("""(() => {
              const root = document.querySelector('[data-reexamination]');
              const form = root.querySelector('[data-reex-form]');
              const assert = (ok, message) => {if (!ok) throw Error(message);};
              const choose = value => form.querySelector(`[name=treatment][value=${value}]`).click();
              const correction = form.elements.correction_action;
              const review = form.elements.review_action;
              const change = el => el.dispatchEvent(new Event('change', {bubbles:true}));
              assert(root.querySelector('[data-reex-amount]').hidden, 'Correction cachée par défaut');
              assert(!document.querySelector('.revision-panel'), 'Un seul parcours');
              choose('PREVIOUS');
              assert(root.querySelector('[data-reex-submit]').textContent === 'Confirmer la reprise', 'Bouton reprise');
              assert(!root.querySelector('[data-reex-panel=PREVIOUS]').hidden, 'Résumé reprise');
              choose('MODIFY'); correction.value='SET'; change(correction);
              form.elements.amount.value='1900,00'; form.elements.comment.value='Justification conservée';
              assert(!root.querySelector('[data-reex-amount]').hidden, 'Correction progressive');
              review.value='SELECT'; change(review);
              const entry = root.querySelector('[name=entries]'); entry.click();
              assert(root.querySelector('[data-reex-total]').textContent.includes('1 écriture'), 'Résumé sélection');
              choose('NONE');
              assert(root.querySelector('[data-reex-submit]').textContent === 'Terminer le réexamen', 'Bouton sans rapprochement');
              assert(!form.elements.amount.required, 'Champ caché non bloquant');
              choose('MODIFY');
              assert(form.elements.amount.value==='1900,00' && form.elements.comment.value==='Justification conservée' && entry.checked, 'Saisies conservées');
              return {progressive:true, actions:3, preserved:true, singleJourney:true};
            })()""")
            browser.evaluate("document.getElementById('reex-search').requestSubmit()")
            browser.wait(
                "document.querySelector('[data-reex-search-status]').textContent.includes('actualisés')"
            )
            assert browser.evaluate(
                "document.querySelector('[name=entries]').checked && document.querySelector('#reexamination_amount').value==='1900,00'"
            )
            checks["search_preserves_inputs"] = True
            browser.evaluate(
                "document.getElementById('reexamination').scrollIntoView()"
            )
            browser.capture(OUT / "comparison-1440.png", 1440)
            for action in ("PREVIOUS", "MODIFY", "NONE"):
                browser.evaluate(
                    f"document.querySelector('[name=treatment][value={action}]').click(); document.querySelector('.reex-actions').scrollIntoView()"
                )
                browser.capture(OUT / f"{action.lower()}-1440.png", 1440)
            browser.request(
                "Emulation.setDeviceMetricsOverride",
                {"width": 390, "height": 1000, "deviceScaleFactor": 1, "mobile": False},
            )
            browser.evaluate(
                "document.querySelector('[name=treatment][value=MODIFY]').click(); document.querySelector('.reex-actions').scrollIntoView()"
            )
            browser.capture(OUT / "modify-390.png", 390)
            (OUT / "browser.json").write_text(
                json.dumps(checks, indent=2), encoding="utf-8"
            )
            print(json.dumps(checks))
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
