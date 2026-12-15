const UA =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36';

const HEADERS = {
  'User-Agent': UA,
  'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
  'Accept-Language': 'en-US,en;q=0.9',
  'Accept-Encoding': 'gzip, deflate, br',
  'Upgrade-Insecure-Requests': '1',
  'Sec-Fetch-Dest': 'document',
  'Sec-Fetch-Mode': 'navigate',
  'Sec-Fetch-Site': 'none',
};

const TARGETS = [
  ['amazon',  'https://www.amazon.com/s?k=facial+tissue+bulk'],
  ['target',  'https://www.target.com/s?searchTerm=facial+tissue'],
  ['walmart', 'https://www.walmart.com/search?q=facial+tissue+bulk'],
  ['costco',  'https://www.costco.com/CatalogSearch?keyword=facial+tissue'],
  ['sams',    'https://www.samsclub.com/s/facial%20tissue'],
];

const PRICE = /\$\s?\d{1,4}(?:,\d{3})*\.\d{2}/g;
const BLOCK = /captcha|robot or human|are you a human|let us know you're human|access denied|bot detect/i;

async function probe([name, url]) {
  const t0 = Date.now();
  try {
    const res = await fetch(url, {
      headers: HEADERS,
      redirect: 'follow',
      signal: AbortSignal.timeout(20000),
    });
    const body = await res.text();
    const ms = Date.now() - t0;
    const hits = [...new Set(body.match(PRICE) || [])];
    return {
      name,
      status: res.status,
      ms,
      bytes: body.length,
      blocked: BLOCK.test(body),
      priceCount: hits.length,
      sample: hits.slice(0, 5).join(' '),
    };
  } catch (err) {
    return { name, status: 'ERR', ms: Date.now() - t0, error: err.message };
  }
}

const results = await Promise.all(TARGETS.map(probe));

console.log('\nretailer  status  time     bytes     blocked  prices  sample');
console.log('-'.repeat(78));
for (const r of results) {
  if (r.status === 'ERR') {
    console.log(`${r.name.padEnd(9)} ERR     ${String(r.ms + 'ms').padEnd(8)} -         -        -       ${r.error}`);
    continue;
  }
  console.log(
    `${r.name.padEnd(9)} ${String(r.status).padEnd(7)} ${String(r.ms + 'ms').padEnd(8)} ` +
    `${String(r.bytes).padEnd(9)} ${String(r.blocked).padEnd(8)} ${String(r.priceCount).padEnd(7)} ${r.sample}`
  );
}
console.log('');
