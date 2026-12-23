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
   - The server still reads a count stated in the title (`count_hint`), but the page no
     longer shows it (the table has no Count column). Titles that
   don't match are skipped and listed in that store's row, and the store gets its own search
   if it still has nothing. Costco and Sam's Club results are
   thrown away, even if they claim membership pricing.
8. The page fills the price, the retailer link (only if it's an https URL on that
   retailer's domain), the Google listing link and the product title. The server still
   returns shipping (only exact "Free delivery" or "$X delivery", optionally with a date;
   anything with a threshold stays unknown), but the page doesn't show it.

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

The table has three columns: Retailer, Price and Product link. The Product link column
shows only a "Search <store> →" link for the typed item; retailer links, Google listing
links and Check link are no longer shown on the page. The lowest price is green.
Shipping and pack size are not part of the comparison, so the winner always carries the
caveat "shipping and pack size not included", plus "variant not confirmed" for a looked-up
price.

## Member prices (Costco, Sam's Club)

- Typed by a person, never looked up. Saved when the person finishes typing (leaves the box),
  under the item in the search box. A price typed before the item is named is saved when Go
  is pressed.
- `GET /api/member-prices?q=...` returns the saved price, entry time and a `stale` flag for each
  store. `POST /api/member-prices {"q", "retailer": "costco"|"sams", "price"}` saves one;
  `price: null` removes it. POSTs need the login and the same-origin check like other POSTs.
- Items match on the same words, ignoring case and extra spaces ("Copy Paper  10 Ream" =
  "copy paper 10 ream"). Different wording is a different item.
- Older than 30 days: still shown and ranked, tagged "may be out of date".
- Stored in `<volume>/office-price-check/member-prices.json` (at most 2000 items). No volume, or a
  file that can't be read, makes member prices unavailable; an unreadable file is never
  overwritten. Typed prices still work on the page; they just aren't shared.

## Orders (requests and approvals)

**Not on the page since 23 Dec 2026** (pull request #19). The server endpoints and saved orders
below are unchanged, so the section can be restored; the page steps describe how it worked.

Nothing is bought by the app. It keeps a shared list of order requests; people place the
orders on the stores' own sites.

1. With a price on the page, the lowest-price box has **Request order from <store>**. The
   person enters a quantity and an optional note. Their name comes from the "Your name" box
   next to Orders (remembered in that browser). The item is the search-box text.
2. Status moves requested → approved → ordered → received; requested or approved orders can be
   cancelled. Every step records who (the typed name) and when.
3. **Approve** is refused when the order total is above `ORDER_LIMIT_PER_ORDER`, or when it would
   bring this calendar month's (UTC) spend above `ORDER_LIMIT_MONTHLY`. Month spend counts
   approved, ordered and received orders approved this month, using the final total if one
   was entered. Both limits are Railway variables in dollars; blank means no limit.
4. An approved order shows a store search link. After placing the order on the store's site,
   someone clicks **Mark ordered** and can enter the final total paid.
5. Everyone shares one login, so names are typed, not verified. Anyone can approve any order,
   including their own.

`GET /api/orders`, `POST /api/orders` (create) and `POST /api/orders/update`
`{"id", "action": "approve"|"ordered"|"received"|"cancel", "by", "final_total"?}`. Stored in
`<volume>/office-price-check/orders.json` (at most 5000 orders); an unreadable file is never
overwritten.

## Checkout help (ordering Phase 2)

**Not on the page since 23 Dec 2026**, removed with the Orders section (pull request #19).

An approved order has **Copy checkout request**. It copies plain text: order number, approver,
store and its domain, item, quantity, approved total, a ceiling 10% above it (checked against the full total, including shipping and tax), the steps (fill
the cart, report it, stop) and the rules (never complete the purchase, never type passwords,
card numbers or codes, stay on the store's site, stop on any mismatch). If the browser blocks
the clipboard, the text is shown to copy by hand. The person pastes it into Claude in Chrome
on their own computer and places the order themselves. See `CHECKOUT-HELPER.md`.

