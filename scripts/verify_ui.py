"""Browser smoke test with synthetic data, isolated SQLite and a loopback server."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen


def main():
    from playwright.sync_api import sync_playwright, expect
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix='redux-ui-') as tmp:
        tmp = Path(tmp)
        (tmp / 'ui_settings.py').write_text(
            'from config.settings import *\n'
            f"DATABASES={{'default':{{'ENGINE':'django.db.backends.sqlite3','NAME':{str(tmp/'db.sqlite3')!r}}}}}\n"
            "STORAGES={'default': {'BACKEND':'django.core.files.storage.FileSystemStorage'},"
            "'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}}\n"
            "ALLOWED_HOSTS=['127.0.0.1']\n"
        )
        env = dict(os.environ, DJANGO_DEBUG='1', DJANGO_SETTINGS_MODULE='ui_settings',
                   PYTHONPATH=os.pathsep.join((str(tmp), str(root))), REDUX_LEGACY_FINANCE='0',
                   REDUX_MEMBER_PORTAL='0', REQUIRE_PRIVILEGED_MFA='0')
        def manage(*args):
            subprocess.run([sys.executable,'manage.py',*args],cwd=root,env=env,check=True)
        manage('migrate','--noinput')
        manage('shell','-c', "from club.models import Club, Access, Group; from django.contrib.auth import get_user_model; "
               "from ledger.models import Account; u=get_user_model().objects.create_user(username='demo',"
               "email='demo@example.test',password='Browser-Test-Only:1234'); c=Club.objects.create(name='Testverein'); "
               "Access.objects.create(club=c,user=u,role='admin'); Account.objects.create(club=c,name='Vereinskasse'); "
               "Group.objects.create(club=c,name='Training')")
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
        base=f'http://127.0.0.1:{port}'
        server=subprocess.Popen([sys.executable,'manage.py','runserver',f'127.0.0.1:{port}','--noreload'],
                                cwd=root,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                try:
                    with urlopen(base+'/healthz/',timeout=2) as res:
                        if res.status==200: break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError('Test server did not start')
            with sync_playwright() as p:
                executable = os.environ.get('CHROME_BIN') or shutil.which('google-chrome') or shutil.which('chromium')
                browser=p.chromium.launch(executable_path=executable, args=['--no-sandbox'])
                context=browser.new_context(viewport={'width':390,'height':844},device_scale_factor=1,
                                            locale='de-DE',color_scheme='dark',is_mobile=True,has_touch=True)
                page=context.new_page()
                errors=[]
                page.on('pageerror',lambda error: errors.append(str(error)))
                def login(tab):
                    tab.goto(base+'/anmelden/')
                    tab.locator('input[name=email]').fill('demo')
                    tab.locator('input[name=password]').fill('Browser-Test-Only:1234')
                    tab.locator('#password-login button').click()
                    tab.wait_for_url(base+'/')
                login(page)
                page.locator('#menu-button').click()
                expect(page.locator('#menu-button')).to_have_attribute('aria-expanded','true')
                try:
                    expect(page.locator('#menu-close')).to_be_visible(timeout=3000)
                except AssertionError:
                    print('Menu diagnostics:',page.evaluate("({width:innerWidth,sidebar:getComputedStyle(document.getElementById('sidebar')).visibility,close:getComputedStyle(document.getElementById('menu-close')).display,open:document.getElementById('sidebar').className})"),errors)
                    raise
                page.mouse.click(375,200)
                expect(page.locator('#menu-button')).to_have_attribute('aria-expanded','false')
                page.locator('#menu-button').click()
                page.keyboard.press('Escape')
                expect(page.locator('#menu-button')).to_have_attribute('aria-expanded','false')
                page.goto(base+'/mitglieder/')
                assert page.locator('.search-input input').evaluate('(el)=>parseFloat(getComputedStyle(el).paddingInlineStart)')>=40
                page.get_by_role('link',name='Mitglied anlegen').click()
                page.locator('input[name=first_name]').fill('Mia')
                page.get_by_role('button',name='Speichern').click()
                assert page.locator('.errorlist').count()>0
                assert page.locator('input[name=first_name]').input_value()=='Mia'
                page.locator('input[name=last_name]').fill('Test')
                page.get_by_role('button',name='Speichern').click()
                assert 'M-0001' in page.locator('body').inner_text()
                page.goto(base+'/app-einstellungen/')
                assert page.locator('select[name=language]').is_visible()
                page.locator('#theme-choice').select_option('light')
                assert page.locator('html').get_attribute('data-theme')=='light'
                page.locator('#theme-choice').select_option('auto')
                assert page.locator('html').get_attribute('data-theme')=='dark'
                for path in ['/','/finanzen/','/mitglieder/','/dokumente/','/app-einstellungen/','/konto/','/finanzen/buchen/?kind=expense']:
                    page.goto(base+path)
                    page.wait_for_load_state('networkidle')
                    sizes=page.evaluate('({width:document.documentElement.clientWidth,scroll:document.documentElement.scrollWidth})')
                    assert sizes['scroll']<=sizes['width']+1,(path,sizes)
                page.goto(base+'/')
                page.evaluate('navigator.serviceWorker.ready')
                page.reload()
                page.wait_for_function('navigator.serviceWorker.controller !== null')
                assert page.evaluate('caches.keys().then(keys=>keys.length)')==0
                context.set_offline(True)
                page.goto(base+'/dokumente/')
                assert page.locator('h1').inner_text()=='Keine Verbindung'
                context.set_offline(False)
                desktop=browser.new_context(viewport={'width':1366,'height':900},locale='de-DE',color_scheme='light')
                desk=desktop.new_page()
                login(desk)
                assert desk.locator('#sidebar').is_visible()
                assert desk.locator('#menu-button').is_hidden()
                assert not errors,errors
                browser.close()
            print('Responsive browser, form validation, menu, theme and offline checks passed.')
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__=='__main__':
    main()
