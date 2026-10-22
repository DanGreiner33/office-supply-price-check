# Office Supply Price Check

A single-page tool for comparing office supply prices across Amazon, Walmart, Target, Costco,
Sam's Club and Quill — ranked on **landed cost**, not sticker price.

No build step, no dependencies, no server. It is one HTML file.

---

## How to use it

1. Type what you need (`facial tissue bulk`, `Cheetos 50 count`) and press **Enter**.
2. The first retailer opens **in a single reusable tab** — you never have more than one shop tab.
3. On that page, click the **Grab price** bookmarklet (see below). Come back and press
   <kbd>Ctrl</kbd>+<kbd>V</kbd>. The row fills in, tagged `captured`, with a link to the listing.
4. Click **Open next →** and repeat. The counter tracks progress, skipping anything already priced.
5. The ranking updates live as you go.

Enter the **quantity in the pack** too — that is what makes per-unit comparison meaningful.
Shipping and ounces are optional.

### The bookmarklet

Drag **Grab price** from the tool to your bookmarks bar once. On any of the six retailers it
reads the price, product title and URL from the page you are looking at.

If it can't find the price automatically, highlight the price on the page and click it again.
Failing that it prompts you to type it. It will never silently report a wrong number.

> Drag it from the **hosted page**, not from a local copy — a bookmarklet saved from `file://`
> can behave differently.

---

## Why prices aren't fetched automatically

This is the obvious first question, so here is the evidence rather than an assertion.

Tested 22 Oct 2026, two ways: a plain server-side `fetch`, and a real headless Chromium browser
via Playwright.

**Plain server fetch — zero prices from all five big retailers:**

| Retailer | Status | Result |
|---|---|---|
| Amazon | 503 | blocked |
| Target | 200 | 0 prices |
| Walmart | 200 | 15 KB CAPTCHA page |
| Costco | 200 | 2.4 MB, no price |
| Sam's Club | 200 | 16 KB CAPTCHA page |

**Real headless browser — barely better:**

| Retailer | Search page | Product page |
|---|---|---|
| **Quill** | ✅ 46 prices | — |
| **Amazon** | 503 | ✅ works with a pinned ASIN |
| Target | 0 prices | 0 prices (page loads, price suppressed) |
| Walmart | CAPTCHA | CAPTCHA |
| Costco | no price | membership-gated |
| Sam's Club | CAPTCHA | CAPTCHA |

Two distinct problems:

- **Amazon, Walmart, Target** publish prices publicly but block bots. Solvable with a paid
  aggregator (SerpApi ≈ $25/mo, or 250 searches/month free), not worth it here.
- **Costco and Sam's Club** don't publish member prices at all. No amount of money fixes that —
  which is exactly why the bookmarklet approach wins: it runs in *your* logged-in browser, so
  there is no bot to detect.

Re-run the probes any time to check whether anything has opened up:

```bash
npm install playwright && npx playwright install chromium
node probe.mjs                      # plain fetch, all five
node probe-browser.mjs "tissues"    # headless browser, search pages
node probe-asin.mjs                 # Amazon product pages
node probe-product.mjs              # product pages across retailers
```

---

## Why landed cost

Sticker price is misleading, and the tool exists mostly to catch this.

Costco lists a 50-count Cheetos box at **$22.99** and displays **$0.46/per ounce** right beneath
it. That figure excludes the **$3.00** 2-day delivery fee charged below a $75 basket. True cost
is $25.99 — **$0.52/unit**, not $0.46.

So the tool applies known fees automatically and says so in the cell. Where a fee is genuinely
unknown it flags `shipping unknown — check` rather than inventing a number.

Verified thresholds (read from the live pages):

- **Quill** — free shipping over $25
- **Costco** — free 2-day over $75, otherwise $3.00

Amazon, Walmart and Target thresholds are approximate (~$35) and marked as such. Sam's Club adds
**10% for non-members**, so its displayed price may not be the price you pay.

### Normalization changes the winner

Switch between **per unit / per ounce / per pack**. This is not cosmetic — on a real fruit snack
comparison, per-ounce ranking picked Good & Gather while per-pouch picked Welch's, from identical
data. For office supplies **per unit** is usually right: people take one box, not one ounce.

---

## Editing

Everything configurable is a plain array near the top of the `<script>` block in `index.html`:

```js
const RETAILERS = [
  { id:'quill', name:'Quill', note:'free ship over $25', thr:25, fee:null, url:q=>`https://www.quill.com/search?keywords=${q}` },
];
```

- `thr` — free-shipping threshold, triggers the "under free ship" flag
- `fee` — known fee applied automatically below the threshold; `null` means flag instead of guess
- Reorder the array to change the order **Open next →** steps through

Edit on github.com directly, or clone and edit locally. There is no build — the file you commit
is the file that runs.

---

## Known limitations

- **Selectors will rot.** Retailers change page structure; the bookmarklet will eventually miss a
  price on some site. It degrades to highlight-then-click, then to a prompt. It fails loudly.
- **Nothing validates a pasted price.** Captured rows carry their listing URL so any figure is
  one click from its source — check it when a number looks surprising.
- **Costco prices vary by warehouse**, and the online price differs from the in-warehouse price.
  Compare only the channel you will actually order from.
- Seasonal and holiday SKUs are often the cheapest option and disappear days later. Fine for a
  one-off buy, bad as a standing assumption.

---

## Scope

Price comparison only. No ordering, no approvals, no integrations.

Automated ordering was considered and deliberately left out. The retailers that matter most here
either have no ordering API for business use, or gate it behind account types we don't have — and
the two warehouse stores can't even be read without a membership session. A human follows the
link and buys. That constraint is the reason this tool is a comparison aid rather than a bot.
