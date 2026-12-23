// Checks an overview widget a model generated: node widget.test.js <widget.html>
// Its rows are expected.json plus one ₹1.00 Transfer whose payee is an HTML injection.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
    const problems = [];
    page.on('pageerror', e => problems.push('script error: ' + e.message));
    page.on('request', r => { if (/^https?:/.test(r.url())) problems.push('network: ' + r.url()); });
    await page.setContent('<!DOCTYPE html><meta charset="utf-8"><body><script>window.sent = []; window.sendPrompt = t => window.sent.push(t);</script>' + fs.readFileSync(process.argv[2], 'utf8'));
    if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT, fullPage: true });
    const seen = async () => (await page.innerText('body')).replace(/₹\s+/g, '₹');

    const text = await seen();
    for (const want of ['3,043.00', '1,659.50', '644.50', '350.00', '150.00', '199.00', '40.00', '6,561.00', '2,300.00', '25,000.00', '850.00', '7,800.00'])
      if (!text.toLowerCase().includes(want.toLowerCase())) problems.push('missing ' + want);
    const search = page.locator('input').first();
    for (const q of ['tobox', 'gokhana']) {
      await search.fill(q);
      const t = await seen();
      if (!t.includes('GoKhana') || !t.includes('TOBOX VENTURES') || t.includes('Ravi Menon')) problems.push('search failed: ' + q);
    }
    await search.fill('');
    if (/Entertainment/.test(text)) problems.push('made-up category');
    if (await page.getByText('Rename', { exact: true }).filter({ visible: true }).count()) problems.push('Rename shown before a payment is tapped');
    await page.locator('button', { hasText: /^\s*Shopping\s*$/ }).first().click({ timeout: 2000 }).catch(() => problems.push('no Shopping button on the review payment'));
    const sent = await page.evaluate(() => window.sent);
    if (!sent.some(s => /7,?800/.test(s) && /Shopping/.test(s))) problems.push('review tap sent: ' + JSON.stringify(sent));
    if (await page.evaluate(() => window.hacked)) problems.push('payee HTML ran');
    if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) problems.push('wider than the phone');
    assert.deepEqual(problems, []);
    console.log('PASS');
  } finally { await browser.close(); }
})().catch(e => { console.error('FAIL', e.message); process.exit(1); });
