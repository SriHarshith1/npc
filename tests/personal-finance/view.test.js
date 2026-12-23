// Fills view.html with the expected rows and checks it in a phone-sized browser.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const page_ = path.join(__dirname, '../../personal-finance/assets/view.html');
const evil = '<img src=x onerror="window.hacked=1">';
const rows = JSON.parse(fs.readFileSync(path.join(__dirname, 'expected.json'), 'utf8'));
rows.push({ id: 'x', date: '2026-12-10', amount: 1, dir: 'out', raw: evil, name: evil, category: 'Transfer', account: 'HDFC 1234' });

(async () => {
  const html = fs.readFileSync(page_, 'utf8');
  const marker = '/*ROWS*/[]/*END*/';
  assert.equal(html.split(marker).length, 2, 'one ROWS marker');
  const fill = r => html.replace(marker, () => JSON.stringify(r).replace(/</g, '\\u003c'));
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    const text = s => page.textContent(s);
    const count = s => page.locator(s).count();
    await page.setContent(fill(rows));

    assert.equal(await text('#spend'), '₹1,568.50');
    assert.equal(await text('#transfer'), '₹4,501.00');
    assert.equal(await text('#income'), '₹25,000.00');
    assert.equal(await text('#refund'), '₹350.00');
    assert.equal(await text('#review'), '₹7,800.00');
    assert.equal(await count('.tx'), 10);
    if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT, fullPage: true });
    await page.fill('#q', 'tobox');
    assert.equal(await count('.tx'), 1);
    await page.fill('#q', 'gokhana');
    assert.equal(await count('.tx'), 1);
    await page.fill('#q', '');
    await page.click('[data-cat="Groceries"]');
    assert.equal(await count('.tx'), 1);
    await page.click('[data-cat="Groceries"]');
    assert.equal(await count('.tx'), 10, 'second tap clears the filter');
    assert.equal(await page.evaluate(() => window.hacked), undefined);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));

    await page.setContent(fill([]));
    assert.equal(await count('.tx'), 0);
    assert.match(await text('#list'), /No transactions/);
    assert.deepEqual(errors, []);
    console.log('PASS');
  } finally { await browser.close(); }
})().catch(e => { console.error(e.message); process.exit(1); });
