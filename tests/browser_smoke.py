"""Run against a live local/public app. Uses synthetic papers and deletes test account."""
import os,uuid
from playwright.sync_api import sync_playwright,expect
url=os.getenv('BASE_URL','http://127.0.0.1:8001'); email=f'ui-{uuid.uuid4().hex[:10]}@example.test'; password='test-password-12345'
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True,**({'executable_path':os.environ['CHROMIUM_PATH']} if os.getenv('CHROMIUM_PATH') else {})); context=browser.new_context(viewport={'width':1440,'height':900},accept_downloads=True); page=context.new_page();page.set_default_timeout(15000)
    page.goto(url);expect(page.locator('#welcome')).to_be_visible();page.locator('#switchAuth').click();page.locator('#email').fill(email);page.locator('#password').fill(password);page.locator('#authButton').click();expect(page.locator('#workspace')).to_be_visible()
    try:
        page.locator('#loadDemo').click();expect(page.locator('#count')).to_have_text('2');page.locator('[data-view=summary]').click();page.locator('#runSummary').click();expect(page.locator('#result')).to_be_visible();expect(page.locator('#resultBody')).to_contain_text('methodology');page.locator('#resultBody .cite').first.click();expect(page.locator('#sourceDialog')).to_be_visible();expect(page.locator('#sourceText')).to_contain_text('DEMONSTRATION ONLY');page.locator('#closeSource').click();
        page.locator('[data-view=compare]').click();page.locator('#runCompare').click();expect(page.locator('#resultBody')).to_contain_text('Evidence by paper');page.locator('[data-view=ask]').click();page.locator('#question').fill('packet delivery');page.locator('#askForm button.primary').click();expect(page.locator('#resultBody')).to_contain_text('92%');
        with page.expect_download() as dl:page.locator('#export').click()
        assert dl.value.suggested_filename.endswith('.md');page.locator('[data-view=history]').click();expect(page.locator('#historyList .paper')).to_have_count(3)
        page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1');page.screenshot(path='/tmp/scholarlens-mobile.png');page.locator('[data-view=library]').click();expect(page.locator('#count')).to_have_text('2');page.reload();expect(page.locator('#count')).to_have_text('2');
    finally:
        page.locator('[data-view=settings]').click();page.locator('#deletePassword').fill(password);page.once('dialog',lambda d:d.accept());page.locator('#deleteForm button').click();expect(page.locator('#welcome')).to_be_visible();browser.close()
print('Browser smoke passed')
