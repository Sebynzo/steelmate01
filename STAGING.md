# Staging setup and company testing

## Build and run

Requires Python 3.10+ (CI/container: 3.12). Node 22/npm are only needed for tests.
Install the pinned requirements.txt for credential encryption.

```sh
python scripts/build_staging.py
cd build/staging
cp .env.example .env
docker compose up -d --build
docker compose exec steelmate python -m pip install -r requirements.txt
python -m app.server --seed-demo
docker compose exec steelmate python -m app.server --create-admin admin@example.com
```

Expected build output:

```text
Staging build ready: build/staging/
Entrypoint: python -m app.server (Python 3.10+; install requirements.txt)
Payment mode: TEST ONLY; no live charges or fulfilment
```

Docker runs from /opt/steelmate with a persistent /data volume and a localhost-only
published port 8000. Shop: http://localhost:8000/. Admin: /#cms-dashboard. Admin is desktop
only; the customer shop supports mobile/tablet/desktop. Optional ?review=1 adds numbered
navigation around the real application. The built application does not use dist/.

Without Docker, run from the repository root:

```sh
python -m pip install -r requirements.txt
python -m app.server --seed-demo
python -m app.server --create-admin admin@example.com
python -m app.server
```

Python uses data/steelmate.sqlite3 unless STEELMATE_DB or --db is supplied. It reads
environment variables, not .env automatically. Compose injects .env through env_file;
for Python-only configuration export the variables or use your process supervisor.

## Host setup

Use a private company staging host behind an HTTPS reverse proxy. Set the public origin
and secure-cookie flag before inviting remote testers. Store the database outside the
web root. Back it up with SQLite's online backup API, or stop the app for a consistent
volume snapshot including WAL files. Verify restoration to a separate staging database.
Do not copy only an active .sqlite3 file while WAL writes are running. This HTTP server
is for private staging behind a proxy. Public staging hosting is not created by a build
or Git push. Final company policies, production hardening and cutover remain acceptance work.

## Environment variables

The local simulator needs no credentials. Defaults are local-only. .env.example contains
no credentials; all company secrets belong in the host environment or ignored .env.
Restart after changing credentials.

| Variable | Requirement / purpose |
| --- | --- |
| STEELMATE_DB | Persistent SQLite path. Docker: /data/steelmate.sqlite3; Python default: data/steelmate.sqlite3. |
| STEELMATE_PUBLIC_ORIGIN | Required for remote staging, recovery links and callbacks. HTTPS origin with no path/query/fragment. Local default: http://localhost:8000. |
| STEELMATE_SECURE_COOKIE | Set 1 behind HTTPS; 0 for local HTTP only. Or pass --secure-cookie. |
| STEELMATE_SMTP_HOST | Required for recovery; company SMTP hostname. |
| STEELMATE_SMTP_PORT | Default 587 (STARTTLS); 465 uses implicit TLS. |
| STEELMATE_SMTP_FROM | Required for recovery; sender address. |
| STEELMATE_SMTP_USER | Required when SMTP authentication is required. |
| STEELMATE_SMTP_PASSWORD | SMTP credential; environment only. |
| STEELMATE_PAYMENT_SANDBOX_URL | External adapter only: exact trusted HTTPS sandbox base URL; admin URL must match. Never set a live gateway here. |
| STEELMATE_PAYMENT_PUBLIC_KEY | Optional sandbox public key; nonempty environment value overrides saved setting. |
| STEELMATE_PAYMENT_SECRET_KEY | Optional environment override for the sandbox secret; otherwise enter it in admin. |
| STEELMATE_PAYMENT_WEBHOOK_SECRET | Optional environment override for webhook HMAC; otherwise enter it in admin. Required in either form for external enablement. |
| STEELMATE_CONFIG_ENCRYPTION_KEY | Required to save secrets through admin. Host-owned Fernet key; keep outside the database/Git and retain for restoring backups. |
| PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH | Optional local test override for an actual Chromium binary. Leave unset in CI. |

There is no environment switch enabling live payments.

## Catalogue and CMS

--seed-demo adds six fictional products, three categories, PNG sample illustrations,
support copy and navigation. Five products are published; one is a draft. Fixtures include
sale pricing, an out-of-stock item and two SKU-specific variants. Repeating the command
adds no duplicates. Existing fixture SKUs, company records and supplied content are preserved.
No shared customer/admin passwords are seeded.

Admin can create/edit/delete products/categories, publish/unpublish products,
upload/rename/delete unreferenced media, edit homepage text and final image/Ad, save drafts,
publish changes, arrange navigation, edit company/support/policy content, inspect customers
and orders, cancel orders and export CSV. Referenced media and occupied categories cannot
be removed until their references are removed. Historical order snapshots survive catalogue
changes. Draft media is private until referenced by published content. Shop registration
creates persistent customer accounts.

## Recovery

With company SMTP and an HTTPS public origin, Forgot password emails a 30-minute link.
Tokens are hashed, single-use, expiring; resets revoke existing sessions too. Passwords
require 12–256 characters. Requests are throttled. Tokens are never returned by API or
written to request logs. The token is in a browser fragment and removed from the address
bar after loading. The response does not disclose whether an email exists. SMTP failures
are logged without credentials, returning the same generic response. Missing mail setup
returns a clear 503 error.

Company test: request a link, reset, check the old password fails and new password works,
then retry the same link and an expired link. Automated tests exercise SMTP/TLS calls via
a mocked mail transport. Real delivery must be tested after company credentials arrive.

## Sandbox testing

In Payment API integration select Local sandbox simulator, enable/save, then Test
connection. Checkout offers Create order and test payment; simulate succeeded/failed/
cancelled and verify customer/admin history after reload. History resumes pending or
interrupted sessions. Retry session creation preserves the gateway idempotency key.
Failed/cancelled sessions may start a fresh attempt. Cancelling an order prevents its
pending sessions from becoming successful. Terminal outcomes never regress.

Outcomes update payment_state (for example test_paid); the legacy payment field stays
pending to prevent accidental treatment as real paid sales. No outcome reserves stock,
creates a shipment or enables fulfilment. For the company payment system in development,
implement PAYMENT_API.md and configure the exact sandbox URL and environment credentials.
Test connection checks /health, not webhook delivery or a real charge.

## Verification and browser CI

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
npm ci
npm run test:views
npx playwright install --with-deps chromium
npm run test:browser
python scripts/build_staging.py
```

Playwright is pinned in package-lock.json. CI runs on main, functional-build, staging/**
and PRs to main. It installs matching browsers/OS dependencies after npm ci. The prior
missing-executable issue came from globally installed Playwright without its matching
browser, plus a system Chromium launcher pointing at a missing binary. Do not mix package
and browser versions or use that launcher. If the first download mirror is blocked,
Playwright uses its official fallback; CI needs access to those downloads. Missing browsers
are failures, never skipped tests. An executable override must name the real browser binary.

Failure screenshots go to test-results/ (Git-ignored) and failed CI artifacts for seven
days. Successful CI publishes build/staging/ as steelmate-staging. The portable build
contains .env.example, never .env, databases, test credentials or dependency caches.
Company host testing and cutover approval remain separate from source release.

## Admin-entered payment credentials

Secret and webhook fields accept write-only values. Blank means retain the saved secret.
Values supplied by environment variables override stored ones and lock the corresponding
admin fields. Otherwise, admin-entered values are encrypted in SQLite with Fernet; the
host encryption key is never saved there or returned by the API. Generate one locally:

```sh
python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

Set that output as STEELMATE_CONFIG_ENCRYPTION_KEY in the company host environment before
saving credentials. Keep the key separately from database backups. Losing/changing it
without re-encrypting credentials prevents decryption; disable the integration and
re-enter both secrets with the new key if replacing it. Runtime database/backup data
contains encrypted credentials and customer information and stays outside Git/artifacts.
Use sandbox secrets only. No live key or encryption key is included in this repository.
