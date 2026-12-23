# Railway readiness

Status: **production runs the new app with live lookup and shared member prices. The Orders
section and checkout requests were taken off the page on 23 Dec 2026; saved orders and the
order limits ($250 per order, $1,000 a month) are kept. Staging is live with lookup off.**

- **Production:** Railway project "Office Supply Price Check", deploys `main`, at
  https://office-supply-price-check-production.up.railway.app. The new app went live on
  15 Dec 2026 when pull request #1 was merged (`ef6ba12`). The old Caddy app is retired; its
  page is kept at `/legacy/`.
- **Staging:** Railway project `price-check-staging`, environment `staging`, service
  `price-check`. Deploys branch `claude/magical-gates-l7us4k` on every push, at
  https://price-check-staging.up.railway.app. Live lookup is off; its Serper key is still
  saved, so it can be switched back on with `PRICE_LOOKUP_ENABLED=1`.

## Checked in a cloud dev container (15 Dec 2026)

- 87 offline tests pass (Python 3.13 locally; the image uses 3.12).
- `docker build` succeeds (`python:3.12-slim`).
- The container refuses to start when the login variables are missing or the password is
  too short.
- With good settings: `/healthz` returns 200 without a login, `/` returns 401 without a login
  and 200 with one, and the process runs as UID/GID 10001 with no extra groups.
- The ledger folder is created on the volume and owned by 10001. An existing ledger is kept
  across a restart.

## Checked on staging (15 Dec 2026, deploy of `652836a`)

- The first deploy (`c36b9db`) refused to start because the password was under the then
  24-character minimum. The minimum was lowered to 12 and the next deploy succeeded.
- Deploy log: volume ready, running as UID 10001, live lookup off, listening on port 8080.
- `/healthz` returns 200 without a login. `/`, `/legacy/`, `/api/status` and `/app.js` return
  401 without one.
- Security headers are present (CSP, HSTS, `X-Frame-Options: DENY`). A lookup POST from
  another origin is refused.
- The user logged in and confirmed the page works.
- First live lookup (18:32 UTC): Serper charged 2 credits for one Shopping search, not the
  assumed 1. The app paused lookups as designed. It now counts 2 credits per search, and a
  pause is saved in the ledger so it survives restarts.

- Second live lookup: all three stores returned, but Walmart and Target were the wrong
  products (cardstock, colour paper), and "Free delivery on $35+" was shown as $0 shipping.
  Fixed: titles must match the search, thresholds leave shipping unknown, and the lookup
  summary no longer gets overwritten.
- Third live lookup: the filter skipped Target's "Letter Printer Paper", which was the right
  product. Added a short synonym list (printer/copy/multipurpose paper and a few others).
- Fourth live lookup: Quill showed legal-size (8.5 x 14) paper for a search with no size.
  Added size detection, quantity matching, best-match picking and count suggestions.

- Later staging changes (at the user's request): the table now shows only Retailer, Price
  and a larger "Search <store>" link; count, ounces, shipping, totals, per-unit prices,
  pasted links, Google listing links and Check link were removed from the page.

## Production launch (15 Dec 2026)

1. Claude staged a 500 MB volume `price-check-data` at `/data` and the variables
   `PRICE_CHECK_ORIGIN`, `PORT=8080` and `PRICE_LOOKUP_ENABLED=0` on the production service.
2. The user added `PRICE_CHECK_USERNAME`, `PRICE_CHECK_PASSWORD` and `SERPER_API_KEY`, and
   applied the staged changes. The old app restarted with them unchanged.
3. Claude opened pull request #1 into `main`; the user merged it. The deploy of `ef6ba12`
   succeeded: volume ready, running as UID 10001, listening on port 8080.
4. Checked: `/healthz` 200 without a login; `/`, `/legacy/`, `/api/status` and `/app.js` 401
   without one; CSP, HSTS and `X-Frame-Options: DENY` present.
5. Claude set `PRICE_LOOKUP_ENABLED=1` on production and `0` on staging. The user logged in
   and confirmed a live lookup works.

The credit-budget setting was skipped by decision. Production's credit count started at 0,
but staging had already spent part of the shared Serper balance, so production may think it
has more credits than Serper does. If Serper runs out first it refuses the search and the
app pauses lookups (fail closed); the search links still work.

## Shared member prices (15 Dec 2026)

- Built on staging (`7bf7401`): a Costco or Sam's Club price typed into its row is saved in
  `<volume>/office-price-check/member-prices.json` under the searched item and shown to
  everyone on the shared login, with the entry date. After 30 days it is tagged "may be out
  of date". It can be replaced or removed. Lookup still never fills these rows.
- Checked: 93 offline tests; a two-browser test locally; staging deploy succeeded. Staging
  lookup was turned on briefly for the user's testing, then off again (22:17 UTC).
- Production: pull request #3 merged by the user; the deploy of `5e511e2` succeeded (volume
  ready, UID 10001, lookup on). `/healthz` 200; `/` and `/api/member-prices` 401 without a
  login. No new Railway resources or variables were needed.

## Order requests (17 Dec 2026)

- Phase 1 of the ordering agent, built on staging (`0d38529`): request an order from the
  lowest price; approve, mark ordered (with the final total) and received; cancel. Stored in
  `<volume>/office-price-check/orders.json`. The app never buys anything and holds no store
  logins or card details. Names are typed, not verified (one shared login).
- Checked: 102 offline tests; a two-browser test locally with limits of $150 / $200 (an
  over-limit approval was refused, another went through to received); staging deploy
  succeeded.
- Production: pull request #5 merged by the user; the deploy of `a82e2a8` succeeded.
  `/healthz` 200; `/`, `/api/orders` and `/api/member-prices` 401 without a login. The deploy
  log could not be read this time (Railway's log tool was unavailable in this session).
- The user chose limits of $250 per order and $1,000 a month; Claude set
  `ORDER_LIMIT_PER_ORDER=250` and `ORDER_LIMIT_MONTHLY=1000` on production. The redeploy
  succeeded and `/healthz` returns 200. Staging has no order limits.

## Checkout requests, ordering Phase 2 (17 Dec 2026)

- Built on staging (`930d98b`): approved orders get **Copy checkout request**, which copies the
  order, a ceiling 10% above the approved total, the steps and the rules, to paste into
  Claude in Chrome on the user's own computer. Claude fills the cart and stops; the user
  places the order. `CHECKOUT-HELPER.md` has the steps, rules and limits. Page and docs only;
  no server changes.
- Checked: 102 offline tests; a local browser test of request, approve and copy (the copied
  text had the right details and a $129.67 ceiling for a $117.88 order); staging deploy
  succeeded.
- Production: pull request #7. Two merge attempts in the GitHub page did not go through; at
  the user's request Claude merged it through the GitHub API. The deploy of `165f9f0`
  succeeded; `/healthz` 200, `/` 401 without a login.
- Not yet tried end to end with Claude in Chrome on a real store.

## Dry run checklist (22 Dec 2026)

- `CHECKOUT-HELPER.md` now has a "First dry run checklist": two runs on staging with a cheap
  Walmart item. Run 1 checks a normal checkout stops before payment; run 2 requests the item at
  $1.00 to check the price ceiling makes it stop and ask. Nothing is bought.
- Pull request #11, merged by Claude at the user's request; production deploy of `935fb72`
  succeeded, `/healthz` 200.
- A second checklist for Quill was added (pull request #13, merged by Claude at the user's
  request; production deploy of `1bec9a9` succeeded, `/healthz` 200). It adds checks for
  Quill's saved account cart, business fields at checkout (PO number, cost center, approver:
  left empty and reported), shipping (reported, never adding items for free shipping) and an
  account price that differs from the typed one.
- The 10% ceiling now checks the full total, including shipping and tax, at the user's
  request (22 Dec 2026). Because the approved total is item price only, sales tax alone can use
  most of the 10%, so stops on taxed orders are expected. Pull request #15, merged by Claude at
  the user's request; production deploy of `8412988` succeeded, `/healthz` 200. When offered
  the choice to leave tax out, the user decided to keep tax in the ceiling (23 Dec 2026).
- Neither dry run has been done yet. They need the user's own computer and Chrome.

## Orders section removed (23 Dec 2026)

- At the user's request the page no longer shows the Orders section: the order list, "Your
  name", the monthly spend line, **Request order from …** and **Copy checkout request**.
- Kept: the server's order endpoints, `orders.json` on the volume and the `ORDER_LIMIT_*`
  variables, so it can be brought back by restoring the page code.
- Checked: local browser shows the page ending at the lowest-price box and footer, no page
  errors; 102 tests pass; staging deploy of `b4699a6` succeeded. Pull request #19, merged by
  Claude at the user's request; production deploy of `cb1c924` succeeded, `/healthz` 200.
- `CHECKOUT-HELPER.md`, `QUILL-QUESTIONS.md`, `FLOWS.md` and `README.md` are marked as not in use
  or on hold (pull request #20, merged by Claude at the user's request; production deploy of
  `7c4d7d1` succeeded, `/healthz` 200).

## Store order (23 Dec 2026)

- At the user's request the table now lists Walmart, Target, Quill, Costco, Sam's Club (Quill
  moved up under Target), in the page and the server's store list. The lookup fallback order
  (Quill, Target, Walmart) is unchanged.
- Checked: local browser shows the new order with no page errors; 102 tests pass; staging
  deploy of `d3cd6c5` succeeded. Pull request #17, merged by Claude at the user's request;
  production deploy of `bae2727` succeeded, `/healthz` 200.

## Ordering Phase 3 research (22 Dec 2026)

- Phase 3 would send approved orders straight to a store through a business-account connection
  (punchout, electronic purchase orders or an API). Nothing is built.
- Public research found no documentation that Quill, Walmart, Target, Costco or Sam's Club
  offers such a connection to business customers. One third-party vendor note (about 18 months
  old) says Costco, Walmart and Sam's Club don't support punchout. Stores that do offer punchout
  usually connect only to established purchasing systems such as Coupa or SAP Ariba.
- Decision: don't build Phase 3 yet. Ask Quill first. `QUILL-QUESTIONS.md` has the message
  (pull request #9, merged by Claude at the user's request; production deploy of `92db8b8`
  succeeded, `/healthz` 200).

## Production setup (as built)

| Item | Value |
|---|---|
| Volume | `price-check-data`, 500 MB, mounted at `/data` |
| Domain | `office-supply-price-check-production.up.railway.app`, port 8080 |
| Variables set by Claude | `PRICE_CHECK_ORIGIN`, `PORT=8080`, `PRICE_LOOKUP_ENABLED=1`, `ORDER_LIMIT_PER_ORDER=250`, `ORDER_LIMIT_MONTHLY=1000` |
| Variables set by the user | `PRICE_CHECK_USERNAME`, `PRICE_CHECK_PASSWORD`, `SERPER_API_KEY` |
| Replicas | 1 (from `railway.json`) |

Rollback: Railway Rollback to an earlier deployment (fast), or revert the merge on `main`.

## Staging setup (as built)

| Item | Value |
|---|---|
| Volume | `price-check-data`, 500 MB, mounted at `/data` |
| Domain | `price-check-staging.up.railway.app`, port 8080 |
| Variables set by Claude | `PRICE_CHECK_ORIGIN`, `PRICE_LOOKUP_ENABLED=0`, `PORT=8080` |
| Variables set by the user | `PRICE_CHECK_USERNAME`, `PRICE_CHECK_PASSWORD`, `SERPER_API_KEY` |
| Replicas | 1 (from `railway.json`) |

## Variables (names only, values set in Railway)

| Name | Value |
|---|---|
| `PRICE_CHECK_USERNAME` | shared username |
| `PRICE_CHECK_PASSWORD` | 12+ characters; longer and random is safer (Railway secret) |
| `PRICE_CHECK_ORIGIN` | the service's public https origin, exactly |
| `PRICE_LOOKUP_ENABLED` | `0` until lookup is approved, then `1` |
| `SERPER_API_KEY` | entered by the user directly in Railway. Never in chat, git or logs |
| `ORDER_LIMIT_PER_ORDER` | optional, dollars; an order above it can't be approved. Blank = no limit |
| `ORDER_LIMIT_MONTHLY` | optional, dollars; approvals stop above it for the month. Blank = no limit |
| `PORT`, `RAILWAY_VOLUME_MOUNT_PATH` | injected by Railway |

## Next steps (each needs the user's go-ahead)

1. Watch production's credit use in `/api/status` against the real balance on serper.dev.
2. Try changes on staging (turn its lookup on only while testing) before merging to `main`.
3. Costco and Sam's Club prices are typed by hand and shared; smarter item matching (different
   wording for the same item) is not built.
4. Ordering (on hold): the Orders section is off the page, so the Claude in Chrome dry runs
   and Phase 3 (`QUILL-QUESTIONS.md`) wait until the user decides to bring it back.

## Not built (by decision)

- SSO. Both sites use a shared password.
- Real Costco or Sam's Club member login. These rows stay manual.
- Automatic ordering. People place orders on the stores' own sites.
