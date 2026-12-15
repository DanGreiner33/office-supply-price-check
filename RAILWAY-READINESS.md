# Railway readiness

Status: **not deployed.** Production (`main`) still runs the old Caddy static app.
Pushing this work to `main` would replace production, so use a separate staging service first.

## Checked so far (15 Dec 2026, in a cloud dev container)

- 72 offline tests pass (Python 3.13 locally; the image uses 3.12).
- `docker build` succeeds (`python:3.12-slim`).
- The container refuses to start when the login variables are missing or the password is
  too short (the minimum was 24 when tested; it is now 12).
- With good settings: `/healthz` returns 200 without a login, `/` returns 401 without a login
  and 200 with one, and the process runs as UID/GID 10001 with no extra groups.
- The ledger folder is created on the volume and owned by 10001. An existing ledger is kept
  across a restart.
- Live lookup was **not** tested against Serper. That needs a real key and the user's approval.

## Variables (names only, values set in Railway)

| Name | Value |
|---|---|
| `PRICE_CHECK_USERNAME` | shared username |
| `PRICE_CHECK_PASSWORD` | 12+ characters; longer and random is safer (Railway secret) |
| `PRICE_CHECK_ORIGIN` | the service's public https origin, exactly |
| `PRICE_LOOKUP_ENABLED` | `0` until lookup is approved, then `1` |
| `SERPER_API_KEY` | entered by the user directly in Railway. Never in chat, git or logs |
| `PORT`, `RAILWAY_VOLUME_MOUNT_PATH` | injected by Railway |

## Staging steps (each needs the user's go-ahead)

1. Create a **separate** Railway service from this branch (not `main`).
2. Attach a volume (for example at `/data`). Keep one replica.
3. Set the variables above, with `PRICE_LOOKUP_ENABLED=0`.
4. Deploy. Check `/healthz`, the login prompt, `/`, `/legacy/`, and that Go says lookup is off.
5. Only then, if approved: the user enters `SERPER_API_KEY`, sets `PRICE_LOOKUP_ENABLED=1`,
   and runs one or two test lookups while watching the credit counts in `/api/status`.

## Not built (by decision)

- SSO. The shared password is built but not yet in use.
- Real Costco or Sam's Club member login. These rows stay manual.
- An ordering agent.
