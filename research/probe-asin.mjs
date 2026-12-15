import { chromium } from 'playwright';

const ASINS = [
  ['B0088W8HKC', "Welch's Fruit Snacks 80ct"],
  ['B0723H1H5S', 'Cheetos Crunchy 40ct'],
  ['B0BWSKYV63', "Welch's 40ct"],
];

const browser = await chromium.launch({ headless: true });
const ctx = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  locale: 'en-US',
  timezoneId: 'America/Chicago',
  userAgent:
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
});

console.log('\nAmazon PRODUCT pages (not search) via headless Chromium\n');
console.log('asin         status  price            title');
console.log('-'.repeat(82));

for (const [asin, label] of ASINS) {
  const page = await ctx.newPage();
  try {
    const res = await page.goto(`https://www.amazon.com/dp/${asin}`, {
      waitUntil: 'domcontentloaded',
      timeout: 30000,
    });
    await page.waitForTimeout(3000);
    const data = await page.evaluate(() => {
      const sel = [
        '.a-price .a-offscreen',
        '#corePrice_feature_div .a-offscreen',
        '#priceblock_ourprice',
        '#corePriceDisplay_desktop_feature_div .a-offscreen',
      ];
      for (const s of sel) {
        const el = document.querySelector(s);
        if (el && el.textContent.trim()) return { price: el.textContent.trim(), via: s };
      }
      const m = document.body.innerText.match(/\$\s?\d{1,4}\.\d{2}/);
      return { price: m ? m[0] + ' (text scan)' : null, via: 'none' };
    });
    const title = (await page.title()).slice(0, 38);
    console.log(
      `${asin.padEnd(12)} ${String(res ? res.status() : '?').padEnd(7)} ` +
      `${String(data.price || '—').padEnd(16)} ${title}`
    );
  } catch (err) {
    console.log(`${asin.padEnd(12)} ERR     ${'—'.padEnd(16)} ${err.message.slice(0, 38)}`);
  } finally {
    await page.close();
  }
}

console.log('');
await browser.close();
