# Office Supply Price Check

Type an office supply item, press **Go**, and get one row per retailer: price, shipping,
count, ounces, total, a per-unit price and a product link. Green marks the lowest
calculated price. It does **not** mean the link, product or variant has been checked.

Retailers: Walmart, Target, Costco, Sam's Club, Quill.

- **Walmart, Target, Quill** can be filled by live lookup (Serper Google Shopping) when it is
  turned on. Lookup results are marked "variant not confirmed".
- **Costco, Sam's Club** are member-price rows, entered by hand. Lookup never fills them. A typed
  member price is saved on the server for that item (same words, any case or spacing) and shown
  to everyone on the shared login, with the date it was entered. After 30 days it is flagged
  "may be out of date". It can be replaced or removed from the row.
- The table shows only price and product link. Green is the lowest listed price; shipping
  and pack size are not included. Prices are never guessed. Blank means unknown.
- The Product link column shows only a store search link for the typed item.
- **Orders:** request an order from the lowest price, approve it (within optional per-order and
  monthly limits), then mark it ordered and received. The app never buys anything; people
  place orders on the stores' own sites.
- **Checkout help:** an approved order can be copied as a checkout request for Claude in Chrome,
  which fills the cart in your own browser and stops before payment. See `CHECKOUT-HELPER.md`.

The original manual-entry tool is kept at **`/legacy/`**, unchanged apart from a one-line
"legacy" note, so data saved in the browser (key `osc-v2`) still loads. The new page saves
under its own key, `osc-v3`.

## Run locally

```bash
python3 server.py
```

Open http://127.0.0.1:8000. There's no login and live lookup is off. Credit use is recorded
in `./data/` (git-ignored).

## Tests

```bash
python3 -m unittest discover -s tests -t tests
```

These are offline tests. They use a fake provider and never touch the network or a real key.

## Files

| File | What it does |
|---|---|
| `provider_config.py` | Spend limits, retailer list, environment settings |
| `lookup.py` | Serper search, credit ledger, cache, rate limit, result parsing |
| `server.py` | Standard-library HTTP server: pages, `/api/*`, `/healthz`, link check |
| `railway_app.py` | Hosted settings: shared login, exact-origin check, HSTS |
| `railway_start.py` | Container entry: reads `PORT`, prepares the volume, drops root, serves |
| `Dockerfile`, `railway.json` | Railway build and deploy settings |
| `public/` | New page (`index.html`, `app.js`, `styles.css`) and `legacy/` |
| `research/` | October 2026 scraping probes, kept for reference. Not part of the app. |

See `FLOWS.md` for how a lookup runs and `RAILWAY-READINESS.md` before any deploy.
