# Flows

## Go (lookup)

1. The page calls `GET /api/status`. If lookup is not available (turned off, no key, or
   credit metering paused), pressing Go says so and points to each row's search link.
   No search is made.
2. `POST /api/lookup {"q": "..."}` (JSON only, same origin only, login when hosted).
3. The server refuses a lookup when it is off, has no key, has a bad query, or another
   lookup is already running.
4. A cached answer (same query within 15 minutes, up to 100 queries kept) costs nothing.
5. Otherwise it runs at most **4 searches**:
   - one general search: `q`
   - then, only for stores still missing, in this order: `q Quill`, `q Target`, `q Walmart`.
     A store-specific search fills only its own store.
6. Before each search it checks the limits: trial credits (200, with 10 always kept back,
   so 190 usable), 80 per UTC day, 6 per minute. It writes one spent credit to the ledger
   **before** sending, so a timeout or crash can never leave a credit uncounted.
7. Each store takes the top-ranked usable result. Costco and Sam's Club results are
   thrown away, even if they claim membership pricing.
8. The page fills price, shipping (only for explicit "Free delivery" or "$X delivery"),
   the retailer link (only if it's an https URL on that retailer's domain), the Google
   listing link and the product title. Count and ounces are kept from what the person typed.

## Fail closed

Lookups pause, and stay paused until a person fixes the cause, when any of these happen:
- there is no data volume, so credit use can't be recorded
- the ledger file can't be read, has the wrong shape, or can't be written
- the provider rejects the key (401/403) or reports no quota (402/429)
- the provider reports a credit charge it can't explain (not a number, or more than 1 per search)

A paused ledger is never overwritten. To resume, inspect
`<volume>/office-price-check/serper-credit-usage.json`, fix it, and restart.

## Check link

`POST /api/check-link {"url": "..."}` only accepts https links on the five retailer
domains. It follows at most 3 redirects and only within that retailer. Possible answers:
`loads` (the page loads; product not confirmed), `not_found`, `redirected_offsite`,
or `unknown` (blocked, timed out, or an unexpected status).

## Ranking

Total = price + shipping. If shipping is unknown, the total leaves it out and is flagged
"+ shipping unknown". Per unit needs a count, and per ounce needs a count and ounces each.
Rows missing these show "need count" or "need oz" and aren't ranked. The lowest
per-unit (or per-ounce, or per-pack) price is green. Caveats such as unknown shipping,
an unconfirmed variant or an unchecked link are listed next to the winner.
