# Railway readiness

Status: **staging is live, production is unchanged.**

- **Production:** Railway project "Office Supply Price Check", deploys `main`. It still runs
  the old Caddy static app at https://office-supply-price-check-production.up.railway.app.
  Merging this branch into `main` would replace it.
- **Staging:** Railway project `price-check-staging`, environment `staging`, service
  `price-check`. Deploys branch `claude/magical-gates-l7us4k` on every push, at
  https://price-check-staging.up.railway.app. Live lookup is off.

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

## Staging setup (as built)

| Item | Value |
|---|---|
| Volume | `price-check-data`, 500 MB, mounted at `/data` |
| Domain | `price-check-staging.up.railway.app`, port 8080 |
| Variables set by Claude | `PRICE_CHECK_ORIGIN`, `PRICE_LOOKUP_ENABLED=0`, `PORT=8080` |
| Variables set by the user | `PRICE_CHECK_USERNAME`, `PRICE_CHECK_PASSWORD` |
| Replicas | 1 (from `railway.json`) |

## Variables (names only, values set in Railway)

| Name | Value |
|---|---|
| `PRICE_CHECK_USERNAME` | shared username |
| `PRICE_CHECK_PASSWORD` | 12+ characters; longer and random is safer (Railway secret) |
| `PRICE_CHECK_ORIGIN` | the service's public https origin, exactly |
| `PRICE_LOOKUP_ENABLED` | `0` until lookup is approved, then `1` |
| `SERPER_API_KEY` | entered by the user directly in Railway. Never in chat, git or logs |
| `PORT`, `RAILWAY_VOLUME_MOUNT_PATH` | injected by Railway |

## Next steps (each needs the user's go-ahead)

1. **Live lookup on staging:** the user enters `SERPER_API_KEY` in Railway, sets
   `PRICE_LOOKUP_ENABLED=1`, and runs one or two test lookups while watching the credit counts
   in `/api/status`. Each search costs 2 credits and a lookup makes up to 4 searches, so a
   lookup costs 2 to 8 of the 200 trial credits. Lookups stop at 190.
2. **Replace production:** give the production service a volume and the variables above,
   then merge this branch into `main`. Check that saved data still loads at `/legacy/`.

## Not built (by decision)

- SSO. Staging uses the shared password; production does not have the new app yet.
- Real Costco or Sam's Club member login. These rows stay manual.
- An ordering agent.
