import { chromium } from 'playwright';

const PAGES = [
  ['walmart', 'https://www.walmart.com/ip/Welch-s-Gluten-Free-Fruit-Snacks-Mixed-Fruit-0-9oz-80-Count/132070516'],
  ['walmart', 'https://www.walmart.com/ip/Cheetos-Crunchy-Cheese-Flavored-Snacks-1-oz-Bags-40-Count/976604432'],
  ['costco',  'https://www.costco.com/cheetos-crunchy,-original,-1-oz,-50-count.product.100415919.html'],
  ['sams',    'https://www.samsclub.com/p/cheetos-crunchy-50ct/prod14220233'],
  ['target',  'https://www.target.com/p/-/A-13040330'],
];

const PRICE = /\$\s?\d{1,4}(?:,\d{3})*\.\d{2}/g;
const BLOCK = /robot or human|let us know you'?re human|captcha|enter the characters/i;

const browser = await chromium.launch({ headless: true });
const ctx = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  locale: 'en-US',
  timezoneId: 'America/Chicago',
  userAgent:
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
});

console.log('\nPRODUCT pages (not search) via headless Chromium\n');
console.log('site      status  blocked  prices  sample / title');
console.log('-'.repeat(80));

for (const [name, url] of PAGES) {
  const page = await ctx.newPage();
  try {
    const res = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 35000 });
    await page.waitForTimeout(4000);
    const text = await page.evaluate(() => document.body.innerText);
    const hits = [...new Set(text.match(PRICE) || [])];
    const title = (await page.title()).slice(0, 34);
    console.log(
      `${name.padEnd(9)} ${String(res ? res.status() : '?').padEnd(7)} ` +
      `${String(BLOCK.test(text)).padEnd(8)} ${String(hits.length).padEnd(7)} ` +
      `${hits.length ? hits.slice(0, 3).join('  ') : title}`
    );
  } catch (err) {
    console.log(`${name.padEnd(9)} ERR     -        0       ${err.message.slice(0, 36)}`);
  } finally {
    await page.close();
  }
}

console.log('');
await browser.close();
