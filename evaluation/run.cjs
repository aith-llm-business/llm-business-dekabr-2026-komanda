// Изолированный контекст для каждого задания. Сценарий задаёт ввод и решение,
// оценку по expected делает отдельный процесс без сервера и без браузера.
const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const { performance } = require('node:perf_hooks');
const [url, out] = process.argv.slice(2);
if (!url || !out) throw Error('node evaluation/run.cjs <URL> <новый каталог>');
const cases = JSON.parse(fs.readFileSync(path.join(__dirname, 'cases.json'), 'utf8'));
const actions = cases.map(({ id, document, deal, decision }) => ({ id, document, deal, decision }));
fs.mkdirSync(out); // Не затереть прошлые результаты.
const save = (file, data) => fs.writeFileSync(path.join(out, file), JSON.stringify(data, null, 2) + '\n');

async function run(browser, action) {
  const started = performance.now();
  const log = { id: action.id, stage: 'открытие', errors: [], requests: [], download: null };
  let context;
  try {
    context = await browser.newContext({ locale: 'ru-RU', acceptDownloads: true, reducedMotion: 'reduce' });
    const page = await context.newPage();
    page.setDefaultTimeout(35000);
    page.on('pageerror', err => log.errors.push(err.message));
    let received;
    page.on('request', req => {
      if (req.method() === 'POST' && new URL(req.url()).pathname === '/api/review') {
        log.requests.push(req.postDataJSON());
      }
    });
    page.on('response', res => {
      if (res.request().method() === 'POST' && new URL(res.url()).pathname === '/api/review') {
        log.http = res.status();
        received = res.text().catch(() => '');
      }
    });
    const opened = await page.goto(url);
    log.page = opened?.status();
    await page.locator('#document:enabled').waitFor();
    log.initiallyEmpty = await page.locator('#result').isHidden() && !await page.locator('#decision').count();
    log.stage = 'ввод';
    await page.selectOption('#document', action.document);
    for (const [field, value] of Object.entries(action.deal)) {
      await page.fill('#' + field, value === null ? '' : String(value));
    }
    log.input = await page.evaluate(() => ({
      document: document.querySelector('#document').value,
      deal: Object.fromEntries([...document.querySelectorAll('input[type=number]')].map(e => [e.id, e.valueAsNumber]))
    }));
    log.stage = 'проверка';
    await page.click('#check');
    await page.locator('#result:visible, #error:visible').first().waitFor();
    if (received) {
      const text = await received;
      try { log.response = JSON.parse(text); }
      catch { log.errors.push('Ответ не является JSON'); }
    }
    log.screen = await page.evaluate(() => {
      const box = document.querySelector('#result');
      const select = document.querySelector('#decision');
      return {
        status: box.querySelector('[data-status]')?.dataset.status || null,
        error: document.querySelector('#error').innerText,
        resultVisible: Boolean(box.getClientRects().length),
        heading: box.querySelector('[data-status]')?.innerText || '',
        cards: [...box.querySelectorAll('[data-code]')].map(c => ({ code: c.dataset.code, text: c.innerText })),
        options: select ? [...select.options].filter(o => !o.disabled).map(o => o.value) : [],
        selected: select?.value || '',
        exportBlocked: !document.querySelector('#export:enabled')
      };
    });
    if (action.decision && log.screen.options.includes(action.decision)) {
      log.stage = 'выбор сотрудника';
      await page.selectOption('#decision', action.decision);
      log.decision = await page.inputValue('#decision');
      log.stage = 'скачивание';
      const [download] = await Promise.all([page.waitForEvent('download'), page.click('#export')]);
      const file = action.id + '.txt';
      await download.saveAs(path.join(out, file));
      log.download = file;
    }
    log.stage = 'завершено';
  } catch (error) {
    log.errors.push(error.message.split('\n')[0]);
  } finally {
    if (context) await context.close().catch(e => log.errors.push(e.message));
    log.elapsedMs = Math.round(performance.now() - started);
    save(action.id + '.json', log);
    console.log(action.id, log.screen?.status ?? log.screen?.error ?? log.errors, log.elapsedMs);
  }
}

(async () => {
  const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined });
  try {
    save('run.json', { url, started: new Date().toISOString(), browser: browser.version(),
      channel: process.env.BROWSER_CHANNEL || 'chromium', node: process.version,
      playwright: require('playwright/package.json').version, cases: actions.map(a => a.id) });
    for (const action of actions) await run(browser, action);
  } finally {
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode = 1; });
