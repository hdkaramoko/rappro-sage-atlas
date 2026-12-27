"""Recette Edge/CDP sur les vrais HTML de fixtures exportés par les tests P1.

Réutilise le navigateur sans dépendance tierce du contrôle salarial existant.
Ne se connecte à aucune application ni base réelle ; aucun POST navigateur.
"""

import json
from pathlib import Path
import sys
import tempfile

from check_salary_ux_browser import Browser


def run(directory):
    with tempfile.TemporaryDirectory(prefix="p1-correction-edge-", ignore_cleanup_errors=True) as profile:
        browser = Browser(profile)
        try:
            browser.request("Runtime.enable")
            for name in ("before", "corrected", "cancelled", "error", "control"):
                path = directory / (name + ".html")
                assert path.exists(), path
                fragment = "#search" if name == "error" else "#correct" if name != "control" else "#sage-lines"
                browser.request("Page.navigate", {"url": path.resolve().as_uri() + fragment})
                browser.wait("document.readyState === 'complete'")
                if name in ("corrected", "cancelled"):
                    browser.wait("scrollY === 0 && document.activeElement?.id === 'inventory-heading'")
                    active = browser.evaluate("!!document.querySelector('[data-financial-corrected]')")
                    assert active == (name == "corrected"), (name, active)
                    assert not browser.evaluate("!!document.querySelector('[data-sent-validated]')")
                elif name == "error":
                    browser.wait("document.activeElement?.hasAttribute('data-correction-error')")
                    assert browser.evaluate("!document.getElementById('correct').hidden")
                    assert browser.evaluate("document.querySelector('[name=comment]').value === 'Saisie à conserver'")
                    assert browser.evaluate("document.querySelector('[name=amount]').value === '-38,00'")
                    assert browser.evaluate("(() => {const r=document.activeElement.getBoundingClientRect();return r.top>=0 && r.bottom<=innerHeight})()")
                elif name == "before":
                    assert browser.evaluate("""(() => {
                      const reason=document.querySelector('[name=reason]');
                      const amount=document.querySelector('[name=amount]');
                      const comment=document.querySelector('[name=comment]');
                      reason.value='SIGN_ERROR';reason.dispatchEvent(new Event('change', {bubbles:true}));
                      const ok=amount.readOnly && amount.value==='-39,21' && comment.required;
                      reason.value='AMOUNT';reason.dispatchEvent(new Event('change', {bubbles:true}));
                      return ok && !amount.readOnly && !comment.required;
                    })()""")
                for width in (390, 1024, 1440):
                    browser.request("Emulation.setDeviceMetricsOverride", {"width": width, "height": 1000,
                        "deviceScaleFactor": 1, "mobile": False})
                    # L'application anime la marge du menu lors du changement de largeur.
                    browser.wait("document.documentElement.scrollWidth <= innerWidth")
                    if name == "control":
                        metrics = browser.evaluate("""(() => {
                          const headers=[...document.querySelectorAll('.atlas-lines-table th.numeric,.sage-control-table th.numeric')];
                          return headers.map(h=>({width:h.getBoundingClientRect().width,align:getComputedStyle(h).textAlign}));
                        })()""")
                        assert len(metrics) == 3, metrics
                        assert all(m["align"] == "right" for m in metrics), metrics
                        assert max(m["width"] for m in metrics) - min(m["width"] for m in metrics) < 2, metrics
                    browser.capture(directory / (name + f"-{width}.png"), width)
                print(json.dumps({"page": name, "checks": "OK", "widths": [390, 1024, 1440]}), flush=True)
        finally:
            browser.close()


if __name__ == "__main__":
    run(Path(sys.argv[1]))
