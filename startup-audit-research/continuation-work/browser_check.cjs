// Isolated headless browser; localhost fixture only, no real account/provider.
const {chromium} = require('C:/Users/ajorg/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright-core');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const OUT = __dirname;
(async () => {
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  const evidence = [];
  for (const width of [1280, 375]) {
    const ctx = await browser.newContext({viewport: {width, height: 850}, reducedMotion: 'reduce'});
    await ctx.route('**/*', route => route.request().url().startsWith('http://127.0.0.1:5097/') ? route.continue() : route.abort());
    const page = await ctx.newPage();
    page.setDefaultTimeout(10000);
    const errors = []; const requests = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', req => {if (req.url().includes('/sol/')) requests.push(new URL(req.url()).pathname);});
    await page.goto('http://127.0.0.1:5097/');
    await page.getByRole('button', {name: 'Open Sol, your helper'}).click();
    assert.equal(await page.locator('#sol').count(), 1);
    await page.locator('#sol-input').fill('What is net revenue?');
    await page.locator('#sol-form').getByRole('button', {name: 'Ask', exact: true}).click();
    await page.waitForFunction(() => document.querySelector('#sol-log').textContent.includes('revenue'));
    assert.equal(requests.length, 0, 'signed-out guide must not fetch private Sol state');
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('#sol-panel').isVisible(), false);
    await page.goto('http://127.0.0.1:5097/login');
    await page.locator('input[name=email]').fill('owner' + width + '@accuracy.test');
    await page.locator('input[name=password]').fill('longenough');
    await page.locator('button[type=submit]').first().click();
    await page.waitForURL('**/workspace');
    const reportLink = await page.locator('a[href^="/financials/reports/"]').first().getAttribute('href');
    await page.goto('http://127.0.0.1:5097' + reportLink);
    assert.equal(requests.length, 0, 'page load must not fetch chat history');
    await page.locator('#sol-open').click();
    await page.locator('#sol-consent').waitFor({state: 'visible'});
    await page.locator('#sol-input').fill('Payroll and rent together in 2025?');
    await page.locator('#sol-form').getByRole('button', {name: 'Ask', exact: true}).click();
    assert.equal(requests.filter(r => r === '/sol/ask').length, 0, 'no AI before consent');
    await page.locator('#sol-consent-yes').click();
    await page.locator('#sol-log').getByText('$79,000.00', {exact: false}).first().waitFor();
    await page.locator('#sol-log details summary').last().click();
    const combined = await page.locator('#sol-log').textContent();
    assert.ok(combined.includes('Payroll') && combined.includes('Rent') && combined.includes('$61,000.00') && combined.includes('$18,000.00'));
    await page.screenshot({path: path.join(OUT, 'sol-' + width + '.png')});
    await page.locator('#sol-input').fill('Payroll as a share of net revenue in 2025?');
    await page.locator('#sol-form').getByRole('button', {name: 'Ask', exact: true}).click();
    await page.locator('#sol-log').getByText('25.15%', {exact: false}).first().waitFor();
    // Force a local transport failure and prove question/controls recover.
    await page.route('**/sol/ask', route => route.abort());
    await page.locator('#sol-input').fill('A failure question');
    await page.locator('#sol-form').getByRole('button', {name: 'Ask', exact: true}).click();
    await page.getByText('Your question is still in the box', {exact: false}).waitFor();
    assert.equal(await page.locator('#sol-input').inputValue(), 'A failure question');
    assert.equal(await page.locator('#sol-form button').isEnabled(), true);
    await page.unroute('**/sol/ask');
    await page.locator('#sol-clear').click();
    await page.waitForFunction(() => !document.querySelector('#sol-log').textContent.includes('$79,000.00'));
    await page.keyboard.press('Escape');
    for (const route of ['/help', '/privacy', '/account', '/areas', '/financials', '/does-not-exist']) {
      await page.goto('http://127.0.0.1:5097' + route);
      assert.equal(await page.locator('#sol').count(), 1, route);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth), false, route);
    }
    assert.deepEqual(errors, []);
    evidence.push({width, signed_out_guide: 'pass', explicit_consent: 'pass', sum: '$79,000.00', share: '25.15%',
      source_figures: 'pass', transport_recovery: 'pass', clear: 'pass', escape: 'pass', shared_pages: 'pass', horizontal_overflow: false, page_errors: errors});
    await ctx.close();
  }
  await browser.close();
  fs.writeFileSync(path.join(OUT, 'browser-results.json'), JSON.stringify(evidence, null, 2));
  console.log(JSON.stringify(evidence));
})().catch(error => {console.error(error); process.exit(1);});
