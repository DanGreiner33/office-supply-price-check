import { chromium } from 'playwright';

const TERM = process.argv[2] || 'facial tissue bulk';
const e = encodeURIComponent(TERM);

const TARGETS = [
  ['target',  `https://www.target.com/s?searchTerm=${e}`],
  ['costco',  `https://www.costco.com/CatalogSearch?keyword=${e}`],
  ['sams',    `https://www.samsclub.com/s/${e}`],
  ['amazon',  `https://www.amazon.com/s?k=${e}`],
];

const PRICE = /\$\s?\d{1,4}(?:,\d{3})*\.\d{2}/g;

const browser = await chromium.launch({ headless: true });
const ctx = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  locale: 'en-US',
  timezoneId: 'America/Chicago',
  userAgent:
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
});

async function probe([name, url]) {
  const page = await ctx.newPage();
  const t0 = Date.now();
  try {
    const res = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 40000 });
    for (let i = 0; i < 6; i++) {
      await page.mouse.wheel(0, 1200);
      await page.waitForTimeout(900);
    }
    try { await page.waitForLoadState('networkidle', { timeout: 8000 }); } catch {}
    const text = await page.evaluate(() => document.body.innerText);
    const hits = [...new Set(text.match(PRICE) || [])];
    const title = await page.title();
    return { name, status: res ? res.status() : '?', ms: Date.now() - t0, count: hits.length, title: title.slice(0, 44), sample: hits.slice(0, 4).join('  ') };
  } catch (err) {
    return { name, status: 'ERR', ms: Date.now() - t0, count: 0, title: '', sample: err.message.slice(0, 50) };
  } finally {
    await page.close();
  }
}

const out = [];
for (const t of TARGETS) out.push(await probe(t));

console.log(`\nterm: "${TERM}"  (with scrolling)\n`);
console.log('retailer  status  time      prices  title / sample');
console.log('-'.repeat(84));
for (const r of out) {
  console.log(
    `${r.name.padEnd(9)} ${String(r.status).padEnd(7)} ${String(r.ms + 'ms').padEnd(9)} ` +
    `${String(r.count).padEnd(7)} ${r.count ? r.sample : r.title}`
  );
}
console.log('');

await browser.close();
