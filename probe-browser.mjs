import { chromium } from 'playwright';

const TERM = process.argv[2] || 'facial tissue bulk';
const e = encodeURIComponent(TERM);

const TARGETS = [
  ['amazon',  `https://www.amazon.com/s?k=${e}`],
  ['target',  `https://www.target.com/s?searchTerm=${e}`],
  ['walmart', `https://www.walmart.com/search?q=${e}`],
  ['costco',  `https://www.costco.com/CatalogSearch?keyword=${e}`],
  ['sams',    `https://www.samsclub.com/s/${e}`],
  ['quill',   `https://www.quill.com/search?keywords=${e}`],
];

const PRICE = /\$\s?\d{1,4}(?:,\d{3})*\.\d{2}/g;
const BLOCK = /captcha|robot or human|are you a human|let us know you'?re human|access denied|enter the characters/i;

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
    const res = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.waitForTimeout(3500);
    const text = await page.evaluate(() => document.body.innerText);
    const hits = [...new Set(text.match(PRICE) || [])];
    return {
      name,
      status: res ? res.status() : '?',
      ms: Date.now() - t0,
      blocked: BLOCK.test(text),
      count: hits.length,
      sample: hits.slice(0, 4).join('  '),
    };
  } catch (err) {
    return { name, status: 'ERR', ms: Date.now() - t0, count: 0, sample: err.message.slice(0, 60) };
  } finally {
    await page.close();
  }
}

const out = [];
for (const t of TARGETS) out.push(await probe(t));

console.log(`\nterm: "${TERM}"\n`);
console.log('retailer  status  time     blocked  prices  sample');
console.log('-'.repeat(76));
for (const r of out) {
  console.log(
    `${r.name.padEnd(9)} ${String(r.status).padEnd(7)} ${String(r.ms + 'ms').padEnd(8)} ` +
    `${String(r.blocked ?? '-').padEnd(8)} ${String(r.count).padEnd(7)} ${r.sample}`
  );
}
console.log('');

await browser.close();
