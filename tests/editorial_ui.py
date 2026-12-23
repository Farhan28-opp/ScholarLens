"""Offline Chromium UI check. Real backend fixtures; browser fetch is mocked.
Does not contact a live server, Gemini or the network. Run from project root:
    python tests/editorial_ui.py
Set PREVIEW_DIR to save screenshots, CHROMIUM_PATH to select installed Chromium.
"""
import json
import os
from pathlib import Path
from test_app import app, register, upload
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
static = ROOT / 'static'
preview = os.getenv('PREVIEW_DIR')
html = (static / 'index.html').read_text().replace(
    '<link rel="stylesheet" href="/static/style.css">',
    '<style>' + (static / 'style.css').read_text() + '</style>'
).replace('<script defer src="/static/app.js"></script>', '')

# Capture representative, real responses without using browser network access.
with TestClient(app, base_url='https://testserver') as client:
    headers = register(client, 'reader@example.test')
    ids = upload(client, headers)
    data = {'/api/config': client.get('/api/config').json(), '/api/me': {},
            '/api/auth': client.get('/api/me').json(), '/api/papers': client.get('/api/papers').json()}
    for kind, selected, question in [('summary', ids[:1], ''), ('compare', ids, ''), ('ask', ids, 'packet delivery')]:
        response = client.post('/api/'+kind, headers=headers, json={'ids': selected, 'question': question})
        assert response.status_code == 200, response.text
        data['/api/'+kind] = response.json()
    for paper in ids:
        for num in (1, 2):
            path = f'/api/papers/{paper}/page/{num}'
            data[path] = client.get(path).json()
    data['/api/history'] = client.get('/api/history').json()

with sync_playwright() as p:
    opts = {'executable_path': os.environ['CHROMIUM_PATH']} if os.getenv('CHROMIUM_PATH') else {}
    browser = p.chromium.launch(headless=True, **opts)
    page = browser.new_page(viewport={'width': 1440, 'height': 1000}, device_scale_factor=1, accept_downloads=True)
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.set_content(html)
    page.evaluate('''fixtures => {
      window.fetch = async (path, options) => {
        if (!(path in fixtures)) throw new Error('Unmocked request: '+path);
        return {ok: true, json: async () => fixtures[path]};
      };
    }''', data)
    page.add_script_tag(content=(static / 'app.js').read_text())
    expect(page.locator('#welcome')).to_be_visible()
    if preview:
        Path(preview).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(preview)/'ScholarLens_Login_Preview.png'))
    page.locator('#switchAuth').click()
    expect(page.locator('#authTitle')).to_have_text('Create your workspace')
    page.locator('#email').fill('reader@example.test')
    page.locator('#password').fill('longpassword123')
    page.locator('#authButton').click()
    expect(page.locator('#count')).to_have_text('2')
    expect(page.locator('#selectionInfo')).to_have_text('2 of 2 papers selected')
    expect(page.locator('#nav .active')).to_have_attribute('aria-current', 'page')
    if preview:
        page.screenshot(path=str(Path(preview)/'ScholarLens_Library_Preview.png'))
    page.locator('#selectAll').click()
    expect(page.locator('#selectionInfo')).to_have_text('0 of 2 papers selected')
    page.locator('#selectAll').click()
    expect(page.locator('#selectionInfo')).to_have_text('2 of 2 papers selected')
    page.locator('[data-view=summary]').click()
    page.locator('#runSummary').click()
    expect(page.locator('#resultBody')).to_contain_text('methodology')
    page.locator('#resultBody .cite').first.click()
    expect(page.locator('#sourceDialog')).to_be_visible()
    expect(page.locator('#sourceText')).to_contain_text('DEMONSTRATION ONLY')
    page.locator('#closeSource').click()
    page.locator('[data-view=compare]').click()
    page.locator('#runCompare').click()
    expect(page.locator('#resultBody')).to_contain_text('Evidence by paper')
    page.locator('[data-view=ask]').click()
    page.locator('.prompt').first.click()
    expect(page.locator('#question')).to_have_value('What are the main findings?')
    page.locator('#question').fill('packet delivery')
    page.locator('#askForm button.primary').click()
    expect(page.locator('#resultBody')).to_contain_text('92%')
    if preview:
        page.locator('#result').scroll_into_view_if_needed()
        page.screenshot(path=str(Path(preview)/'ScholarLens_Research_Preview.png'))
    with page.expect_download() as download:
        page.locator('#export').click()
    assert download.value.suggested_filename.endswith('.md')
    page.locator('[data-view=history]').click()
    expect(page.locator('#historyList .paper')).to_have_count(3)
    # Check all views at common handset, tablet and desktop widths.
    for width in (320, 390, 768, 1024, 1440):
        page.set_viewport_size({'width': width, 'height': 844})
        for view in ('library', 'summary', 'compare', 'ask', 'history', 'settings'):
            page.locator(f'[data-view={view}]').click()
            expect(page.locator('#'+view)).to_be_visible()
            expect(page.locator('#status')).to_have_text('')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), (width, view)
        if width == 390 and preview:
            page.locator('[data-view=library]').click()
            page.evaluate('window.scrollTo(0,0)')
            page.screenshot(path=str(Path(preview)/'ScholarLens_Mobile_Preview.png'), full_page=True)
    assert not errors, errors
    browser.close()
print('PASS: offline Chromium UI workflow, citation dialog, export and six responsive views at five widths (mocked fetch, real backend fixtures).')
