// Дополнительные проверки поведения, не входят в долю 20 задач.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

(async () => {
  const browser = await chromium.launch({channel: process.env.BROWSER_CHANNEL || undefined});
  try {
    const page = await browser.newPage({viewport: {width: 1366, height: 768}, reducedMotion: 'reduce'});
    page.setDefaultTimeout(15000);
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.goto(process.argv[2] || 'http://127.0.0.1:18764/');
    await page.waitForSelector('#document:enabled');
    if (process.argv[3]) await page.screenshot({path: process.argv[3]});
    for (const id of ['template','policy','contract']) {
      await page.click('#' + id);
      assert.equal(await page.getAttribute('#viewer', 'aria-labelledby'), id);
    }
    await page.click('#check');
    await page.waitForSelector('[data-status="revise"]');
    await page.locator('[data-code="price_change"] .link').last().click();
    assert.match(await page.innerText('#modal .marked'), /письменному соглашению/);
    await page.keyboard.press('Escape');
    await page.selectOption('#decision', 'revise');
    assert.ok(await page.isEnabled('#export'));
    if (process.argv[4]) {
      await page.focus('#result');
      await page.locator('#result').screenshot({path: process.argv[4]});
    }
    await page.fill('#amount', '500000');
    assert.equal(await page.locator('#export').count(), 0);
    assert.ok(await page.isHidden('#result'));
    console.log('Источники и отмена прежнего решения · OK');

    await page.route('**/api/review', route => route.fulfill({ status: 503 }), { times: 1 });
    await page.click('#check');
    await page.waitForSelector('#error:visible');
    assert.equal(await page.inputValue('#amount'), '500000');
    assert.equal(await page.locator('#export').count(), 0);
    await page.click('#check');
    await page.waitForSelector('[data-code="amount"]');
    assert.equal(await page.inputValue('#decision'), '');
    assert.ok(await page.isDisabled('#export'));
    console.log('Смоделированный отказ сервиса и повтор · OK');

    let release, started;
    const intercept = new Promise(resolve => { started = resolve; });
    const resume = new Promise(resolve => { release = resolve; });
    await page.route('**/api/review', async route => {
      started();
      await resume;
      await route.continue().catch(() => {});
    }, {times: 1});
    await page.click('#check');
    await intercept;
    await page.selectOption('#document', '02');
    release();
    assert.equal(await page.locator('#decision').count(), 0);
    await page.click('#check');
    await page.waitForSelector('[data-status="ready"]');
    assert.match(await page.innerText('#result'), /25-У/);
    assert.equal(await page.locator('[data-code]').count(), 0);
    for (const width of [320, 390, 768, 1366, 1920]) {
      await page.setViewportSize({width, height: 850});
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), String(width));
    }
    assert.deepEqual(errors, []);
    console.log('Смена договора во время запроса и пять ширин экрана · OK');
  } finally {
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode = 1; });
