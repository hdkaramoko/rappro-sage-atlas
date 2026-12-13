"""Recette Edge courte, serveur et base SQLite synthétiques entièrement jetables.

Depuis la racine : app-suivi-reconciliation/.venv/Scripts/python.exe
                  app-suivi-reconciliation/tools/check_salary_ux_browser.py
"""
import base64
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from urllib.parse import urlsplit
from wsgiref.simple_server import make_server, WSGIRequestHandler
from wsgiref.simple_server import WSGIServer
from socketserver import ThreadingMixIn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'app-suivi-reconciliation'))


class Browser:
    def __init__(self, profile):
        edge = Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
        with socket.socket() as probe:
            probe.bind(('127.0.0.1',0))
            port = probe.getsockname()[1]
        self.process = subprocess.Popen([str(edge), '--headless', '--disable-gpu', '--disable-extensions',
            '--disable-background-networking', '--no-first-run', '--remote-debugging-port='+str(port),
            '--user-data-dir='+str(profile), 'about:blank'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        for attempt in range(80):
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/json',timeout=1) as response:
                    tab = next(t for t in json.load(response) if t['type']=='page')
                break
            except OSError:
                time.sleep(.1)
        else:
            self.process.terminate()
            raise RuntimeError('Edge CDP indisponible : vérifier les droits du navigateur.')
        address = urlsplit(tab['webSocketDebuggerUrl'])
        self.channel = socket.create_connection((address.hostname,address.port),timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.channel.sendall((f'GET {address.path} HTTP/1.1\r\nHost: {address.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        response = b''
        while b'\r\n\r\n' not in response:
            response += self.channel.recv(1)
        assert response.startswith(b'HTTP/1.1 101'), response
        self.sequence = 0

    def receive(self, size):
        data = b''
        while len(data)<size:
            part = self.channel.recv(size-len(data))
            if not part:
                raise RuntimeError('Connexion navigateur fermée.')
            data += part
        return data

    def request(self, method, params=None):
        self.sequence += 1
        payload = json.dumps({'id':self.sequence,'method':method,'params':params or {}}).encode()
        mask = os.urandom(4)
        header = bytes([0x81,0x80|len(payload)]) if len(payload)<126 else bytes([0x81,0xfe])+struct.pack('!H',len(payload))
        self.channel.sendall(header+mask+bytes(v^mask[i%4] for i,v in enumerate(payload)))
        while True:
            first, size = self.receive(2)
            size &= 127
            if size == 126:
                size = struct.unpack('!H',self.receive(2))[0]
            elif size == 127:
                size = struct.unpack('!Q',self.receive(8))[0]
            raw = self.receive(size)
            if first&15 != 1:
                continue
            result = json.loads(raw)
            if result.get('id') == self.sequence:
                if 'error' in result:
                    raise RuntimeError(result['error'])
                return result['result']

    def evaluate(self, expression):
        result = self.request('Runtime.evaluate',{'expression':expression,'returnByValue':True,'awaitPromise':True})
        assert 'exceptionDetails' not in result, result
        return result['result'].get('value')

    def wait(self, expression):
        for attempt in range(150):
            if self.evaluate(expression):
                return
            time.sleep(.1)
        raise AssertionError('État attendu absent : '+expression+'\n'+str(self.evaluate('document.body.innerText.slice(-2500)')))

    def key(self, key, code, number):
        for event in ('keyDown','keyUp'):
            self.request('Input.dispatchKeyEvent',{'type':event,'key':key,'code':code,'windowsVirtualKeyCode':number})

    def capture(self, output, width):
        self.request('Emulation.setDeviceMetricsOverride',{'width':width,'height':1000,'deviceScaleFactor':1,'mobile':False})
        time.sleep(.1)
        metrics = self.evaluate('({width:innerWidth,scroll:document.documentElement.scrollWidth})')
        assert metrics['scroll'] <= width, metrics
        output.write_bytes(base64.b64decode(self.request('Page.captureScreenshot',{'format':'png'})['data']))

    def close(self):
        self.channel.close()
        self.process.terminate()
        self.process.wait(timeout=10)


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class QuietServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True

    def handle_error(self, request, address):
        pass


def main():
    output = ROOT/'.work_app'/'salary-ux-browser'
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='salary-ux-',ignore_cleanup_errors=True) as folder:
        os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
        from django.conf import settings
        settings.DATABASES = {'default':{'ENGINE':'django.db.backends.sqlite3','NAME':str(Path(folder)/'synthetic.sqlite3')}}
        settings.ALLOWED_HOSTS = ['127.0.0.1','localhost','testserver']
        settings.SESSION_COOKIE_SECURE = settings.CSRF_COOKIE_SECURE = settings.SECURE_SSL_REDIRECT = False
        import django
        django.setup()
        from django.core.management import call_command
        from django.core.wsgi import get_wsgi_application
        from django.contrib.staticfiles.handlers import StaticFilesHandler
        from django.db import connections
        from django.test import Client
        from reconciliation.test_salary_focus import SalaryFocusTests
        from reconciliation.accounting import refresh_project
        from reconciliation.models import GeneratedSalaryLine, SalaryPreview
        call_command('migrate',verbosity=0)
        case = SalaryFocusTests('test_navigation_and_cadrage_components')
        case.client = Client()
        case.setUp()
        entries = [case.sage(document=f'ODS-DEMO-{i:02}',label=f'Salaire {i:02}',party='TIERS-DEMO') for i in range(27)]
        review = case.sage(document='ODS-REVIEW',label='Cas de revue')
        case.atlas(document=review.document,label='Contrepartie possible',party='AUTRE',amount='-90')
        refresh_project(case.campaign,'P')
        server = make_server('127.0.0.1',0,StaticFilesHandler(get_wsgi_application()),server_class=QuietServer,handler_class=QuietHandler)
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        browser = None
        try:
            browser = Browser(Path(folder)/'edge')
            base = f'http://127.0.0.1:{server.server_port}'
            browser.request('Network.enable')
            browser.request('Network.setCookie',{'name':settings.SESSION_COOKIE_NAME,'value':case.client.cookies[settings.SESSION_COOKIE_NAME].value,'url':base})
            browser.request('Page.navigate',{'url':base+'/rapprochements/validation/?view=controls&channel=salary&project=P&counterpart=with&entry_availability=used'})
            browser.wait("document.readyState === 'complete' && document.querySelector('#salary-generate')?.textContent === 'Générer ces 0 lignes'")
            assert browser.evaluate("document.querySelector('.salary-navigation').textContent.includes('À générer (27)')")
            assert browser.evaluate("document.querySelectorAll('.salary-candidates thead th').length === 6 && !document.querySelector('#salary-counterpart') && !document.querySelector('#salary-availability') && !document.body.innerText.includes('Voir le motif')")
            assert browser.evaluate("[...document.querySelectorAll('.salary-selection-actions button')].map(b => b.id).join(',') === 'salary-select-page,salary-select-all,salary-generate,salary-clear'")
            assert browser.evaluate("[...document.querySelectorAll('.salary-navigation a')].every(a => !new URL(a.href).searchParams.has('counterpart') && !new URL(a.href).searchParams.has('entry_availability'))")
            browser.evaluate("document.querySelector('[data-salary-entry]').click()")
            assert browser.evaluate("document.querySelector('#salary-selected-count').textContent.startsWith('1 écriture') && document.querySelector('#salary-page-select').indeterminate")
            browser.evaluate("document.querySelector('#salary-page-select').focus()")
            browser.key(' ','Space',32)
            assert browser.evaluate("document.querySelector('#salary-selected-count').textContent.startsWith('25 écritures')")
            browser.evaluate("document.querySelector('#salary-select-all').click()")
            browser.evaluate("document.querySelector('#salary-select-page').click()")
            assert browser.evaluate("document.querySelector('#salary-selected-count').textContent.startsWith('25 écritures')")
            browser.evaluate("document.querySelector('#salary-select-all').click()")
            def go_page(number):
                browser.evaluate(f"[...document.querySelectorAll('.table-footer .pagination a')].find(a => a.textContent.trim() === '{number}').click()")
                browser.wait(f"document.readyState === 'complete' && document.querySelector('.table-footer [aria-current]')?.textContent.trim() === '{number}' && !!document.querySelector('[data-salary-entry]')")
                browser.wait("!document.querySelector('#salary-generate').disabled")
            go_page(2)
            browser.wait("document.querySelector('#salary-selected-count').textContent.startsWith('27 écritures')")
            browser.evaluate("[...document.querySelectorAll('[data-salary-entry]')].at(-1).click()")
            assert browser.evaluate("document.querySelector('#salary-selected-count').textContent.startsWith('26 écritures')")
            go_page(1)
            go_page(2)
            assert browser.evaluate("![...document.querySelectorAll('[data-salary-entry]')].at(-1).checked")
            def search(term):
                browser.evaluate(f"document.querySelector('#salary-search').value = {json.dumps(term)}; document.querySelector('#salary-filters').requestSubmit()")
                browser.wait(f"document.readyState === 'complete' && document.querySelector('#salary-search')?.value === {json.dumps(term)} && new URL(location.href).searchParams.get('q') === {json.dumps(term)}")
            search('ABSENT')
            browser.wait("document.querySelector('#salary-selection-notice').textContent.includes('réinitialisée')")
            assert browser.evaluate("document.querySelector('.empty-state').textContent.includes('Aucune écriture') && document.querySelector('#salary-selection-bar').hidden")
            search('P')
            assert browser.evaluate("JSON.parse(document.querySelector('#salary-selection-config').textContent).eligible_count === 27 && document.querySelector('#salary-selection-bar').hidden")
            search('TIERS-DEMO')
            assert browser.evaluate("JSON.parse(document.querySelector('#salary-selection-config').textContent).eligible_count === 27")
            search('ODS-DEMO-00')
            assert browser.evaluate("document.querySelectorAll('[data-salary-entry]').length === 1")
            search('')
            browser.evaluate("document.querySelector('#salary-page-select').click(); document.querySelector('#salary-select-all').click()")
            go_page(2)
            browser.evaluate("[...document.querySelectorAll('[data-salary-entry]')].at(-1).click()")
            browser.capture(output/'selection-desktop.png',1440)
            browser.evaluate("document.querySelector('#salary-generate').click()")
            browser.wait("!!document.querySelector('#salary-confirmation[open] [data-salary-confirm]')")
            browser.key('Tab','Tab',9)
            assert browser.evaluate("document.querySelector('#salary-confirmation').contains(document.activeElement)")
            browser.key('Escape','Escape',27)
            browser.wait("!document.querySelector('#salary-confirmation').open")
            assert GeneratedSalaryLine.objects.count() == 0
            browser.evaluate("document.querySelector('#salary-generate').click()")
            browser.wait("!!document.querySelector('#salary-confirmation[open] [data-salary-confirm]')")
            assert browser.evaluate("document.querySelector('#salary-confirmation-title').textContent.includes('26 lignes')")
            operation = SalaryPreview.objects.get(pk=browser.evaluate("document.querySelector('[data-salary-confirm] [name=preview]').value"))
            expected = {r['ref'] for r in operation.selection}
            assert len(expected) == 26 and entries[-1].entry_ref not in expected and review.entry_ref not in expected
            browser.capture(output/'confirmation-mobile.png',390)
            case.sage(document='ODS-NEW',label='Nouvelle écriture')
            browser.evaluate("document.querySelector('[data-salary-confirm]').requestSubmit()")
            browser.wait("!document.querySelector('#salary-confirmation')?.open && document.body.innerText.includes('26 ligne(s) créée(s)')")
            assert set(GeneratedSalaryLine.objects.values_list('entry_ref',flat=True)) == expected
            browser.evaluate("[...document.querySelectorAll('.salary-navigation a')].find(a => a.textContent.includes('Lignes générées')).click()")
            browser.wait("document.querySelector('.salary-navigation [aria-current]')?.textContent.includes('Lignes générées')")
            browser.capture(output/'generated-desktop.png',1440)
            browser.evaluate("document.querySelector('#salary-page-select').click()")
            assert browser.evaluate("document.querySelector('#salary-selected-count').textContent.startsWith('25 écritures')")
            browser.evaluate("document.querySelector('#salary-select-all').click()")
            go_page(2)
            browser.evaluate("document.querySelector('[data-salary-entry]').click()")
            assert browser.evaluate("document.querySelector('#salary-generate').textContent === 'Supprimer ces 25 lignes'")
            browser.evaluate("document.querySelector('#salary-generate').click()")
            browser.wait("!!document.querySelector('#salary-confirmation[open] [name=action][value=confirm_delete]')")
            browser.key('Escape','Escape',27)
            browser.wait("!document.querySelector('#salary-confirmation').open")
            assert GeneratedSalaryLine.objects.filter(active=True).count() == 26
            browser.evaluate("document.querySelector('#salary-generate').click()")
            browser.wait("!!document.querySelector('#salary-confirmation[open] [name=action][value=confirm_delete]')")
            browser.capture(output/'delete-confirmation-desktop.png',1440)
            from reconciliation.models import SalaryContribution
            operation = SalaryPreview.objects.get(pk=browser.evaluate("document.querySelector('[data-salary-confirm] [name=preview]').value"))
            SalaryContribution.objects.filter(line_id=operation.selection[0]['id']).update(amount='-80')
            browser.evaluate("document.querySelector('[data-salary-confirm]').requestSubmit()")
            browser.wait("document.querySelector('#salary-confirmation').textContent.includes('aperçu actualisé')")
            assert GeneratedSalaryLine.objects.filter(active=True).count() == 26
            browser.evaluate("document.querySelector('[data-salary-confirm]').requestSubmit()")
            browser.wait("!document.querySelector('#salary-confirmation')?.open && document.body.innerText.includes('25 ligne(s) supprimée(s).')")
            assert GeneratedSalaryLine.objects.filter(active=True).count() == 1
            browser.evaluate("[...document.querySelectorAll('.salary-navigation a')].find(a => a.textContent.includes('À vérifier')).click()")
            browser.wait("!!document.querySelector('[data-salary-examine]')")
            assert browser.evaluate("document.querySelectorAll('[data-salary-entry]').length === 0")
            assert browser.evaluate("document.querySelectorAll('.salary-candidates thead th').length === 7 && !document.querySelector('#salary-counterpart') && !document.querySelector('#salary-availability') && !document.querySelector('#salary-page-select')")
            assert browser.evaluate("!document.querySelector('.salary-atlas-candidates a') && document.querySelector('.salary-atlas-candidates summary').textContent.trim() === '1 candidat'")
            browser.evaluate("document.querySelector('.salary-atlas-candidates summary').focus()")
            browser.key(' ','Space',32)
            assert browser.evaluate("document.querySelector('.salary-atlas-candidates').open")
            browser.evaluate("document.querySelector('[data-salary-examine]').click()")
            browser.wait("document.querySelector('#salary-confirmation[open]')?.textContent.includes('Contreparties Atlas proposées')")
            assert browser.evaluate("!document.querySelector('#salary-confirmation').textContent.includes('La génération ajoute') && [...document.querySelectorAll('.salary-comparison-table')].map(t => t.querySelectorAll('th').length).join(',') === '6,7' && document.querySelector('.salary-comparison-table:last-of-type') !== null")
            browser.capture(output/'review-desktop.png',1440)
            browser.capture(output/'review-mobile.png',390)
            browser.key('Escape','Escape',27)
            line_id = GeneratedSalaryLine.objects.filter(active=True).order_by('pk').first().pk
            browser.request('Page.navigate',{'url':base+f'/rapprochements/validation/reaffectations/generees/{line_id}/'})
            browser.wait("document.body.innerText.includes('Montant retenu pour le cadrage')")
            assert browser.evaluate("!document.querySelector('input[type=checkbox]') && !document.querySelector('pre')")
            browser.capture(output/'detail-desktop.png',1440)
            print(json.dumps({'result':'OK','generated':len(expected),'excluded':'ODS-DEMO-26','pages':2,
                'search':['project','party','document'],'reset_on_filter':True,'keyboard':True,
                'individual_review':True,'screenshots':str(output)},ensure_ascii=False))
        finally:
            if browser:
                browser.close()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
            connections.close_all()


if __name__ == '__main__':
    main()
