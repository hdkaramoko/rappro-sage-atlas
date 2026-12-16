"""Contrôle Edge hors ligne du formulaire 4C rendu par les tests HTTP."""

import html
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

CHECKS = r"""
<script>window.addEventListener('load', async () => {
 const checks = {};
 try {
   const selection = document.querySelector('[data-jdd-selection]');
   const mode = selection.querySelector('[name=mode]');
   const fields = [...selection.querySelectorAll('select[multiple]')];
   checks.portfolio = mode.value === 'portfolio' && fields.every(s => s.disabled);
   mode.value = 'selection'; mode.dispatchEvent(new Event('change'));
   checks.selection = fields.every(s => !s.disabled);
   checks.labels = fields.every(s => document.querySelector(`label[for="${s.id}"]`));
   checks.layout = document.documentElement.scrollWidth <= innerWidth;
   let name = null;
   HTMLAnchorElement.prototype.click = function() { name = this.download; };
   const form = document.querySelector('[data-jdd-download]');
   const button = form.querySelector('button');
   window.fetch = async (url, options) => {
     checks.csrf = Boolean(options.body.get('csrfmiddlewaretoken'));
     checks.projects = JSON.stringify(options.body.getAll('projects')) === '["P"]';
     return new Response('synthetic', {headers: {'Content-Type':
       'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
       'Content-Disposition': 'attachment; filename="JDD_synthetique.xlsx"'}});
   };
   form.dispatchEvent(new Event('submit', {cancelable: true}));
   checks.busy = button.disabled;
   await new Promise(resolve => setTimeout(resolve, 30));
   checks.download = name === 'JDD_synthetique.xlsx' && !button.disabled;
   window.fetch = async () => new Response('<div role="alert">Blocage synthétique</div>',
     {status: 409, headers: {'Content-Type': 'text/html'}});
   form.dispatchEvent(new Event('submit', {cancelable: true}));
   await new Promise(resolve => setTimeout(resolve, 30));
   checks.error = form.querySelector('[data-jdd-status]').textContent === 'Blocage synthétique'
     && !button.disabled;
 } catch (error) { checks.exception = error.message; }
 const output = document.createElement('pre'); output.id = 'browser-result';
 output.textContent = JSON.stringify(checks); document.body.append(output);
});</script>
"""


def run(page):
    browser = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
    checked = page.with_name("browser-checks.html")
    checked.write_text(page.read_text(encoding="utf-8") + CHECKS, encoding="utf-8")
    for width in (390, 1440):
        with TemporaryDirectory(prefix="jdd-edge-") as profile:
            result = subprocess.run(
                [
                    str(browser),
                    "--headless",
                    "--disable-gpu",
                    "--disable-extensions",
                    "--disable-background-networking",
                    "--no-first-run",
                    "--hide-scrollbars",
                    "--allow-file-access-from-files",
                    f"--user-data-dir={profile}",
                    f"--window-size={width},1100",
                    "--virtual-time-budget=5000",
                    "--dump-dom",
                    checked.resolve().as_uri(),
                ],
                capture_output=True,
                timeout=40,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            content = result.stdout.decode("utf-8", errors="replace")
            match = re.search(r'<pre id="browser-result">(.*?)</pre>', content, re.S)
            if not match:
                raise AssertionError("Les contrôles JavaScript ne se sont pas terminés")
            checks = json.loads(html.unescape(match[1]))
            print(json.dumps({"width": width, "checks": checks}, ensure_ascii=False))
            assert checks and all(value is True for value in checks.values()), checks


if __name__ == "__main__":
    run(Path(sys.argv[1]))
