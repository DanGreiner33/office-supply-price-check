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
   so 190 usable), 80 searches per UTC day, 6 per minute. Each Serper Shopping search costs
   **2 credits**, so a lookup costs 2 to 8 credits and 190 credits is 95 searches. It writes
   the 2 credits to the ledger **before** sending, so a timeout or crash can never leave
   credits uncounted.
7. Each store takes the top-ranked usable result whose title contains at least half of the
   search words (numbers and filler words such as "pack" or "count" are ignored). A short
   synonym list in `lookup.py` counts words like printer/copy/multipurpose paper,
   ballpoint/pen and trash/garbage as the same. The paper words only match when "paper" is
   in the same text.
   - **Paper size:** if the search names a size (letter, legal, 8.5 x 14, tabloid, A4), a
     result naming a different size is skipped. If it names none, letter-size results rank
     above other sizes. Any size a title states is shown as a tag.
   - **Quantity:** when the search says "10 ream" and a title states a ream count, a matching
     count ranks higher and a different one lower.
   - The store's best-scoring result is shown; Google's order breaks ties.
   - A count stated in the title ("10 Reams", "60-Count", "Pack of 12") is offered as a
     button. Count is only filled when the person clicks it. Titles that
   don't match are skipped and listed in that store's row, and the store gets its own search
   if it still has nothing. Costco and Sam's Club results are
   thrown away, even if they claim membership pricing.
8. The page fills price, shipping (only when the text is exactly "Free delivery" or
   "$X delivery", optionally with a date such as "by Fri"; anything with a threshold such as
   "Free delivery on $35+" stays unknown),
   the retailer link (only if it's an https URL on that retailer's domain), the Google
   listing link and the product title. Count and ounces are kept from what the person typed.

## Fail closed

Lookups pause, and stay paused until a person fixes the cause, when any of these happen:
- there is no data volume, so credit use can't be recorded
- the ledger file can't be read, has the wrong shape, or can't be written
- the provider rejects the key (401/403) or reports no quota (402/429)
- the provider reports a credit charge it can't explain (not a number, or more than 2 per
  search). Any extra credits are added to the count first.

The pause reason is written to the ledger, so it survives restarts and redeploys. To resume,
inspect `<volume>/office-price-check/serper-credit-usage.json`, fix the cause, set
`paused_reason` to `null`, and restart. An unreadable ledger is never overwritten.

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
