# Functional build (staging)

The approved static 20-screen review remains unchanged in dist/index.html and on main.
This branch adds a separate server-backed application in app/. It reuses the approved CSS and screen numbering, replacing sample data and simulated controls with real persistent operations. The functional site intentionally starts with an empty catalogue; no unverified Steelmate products, addresses, or reviews are imported.

## Run locally

Requires Python 3.10+ and optionally Node.js for the view tests. No runtime third-party packages.

    python -m app.server --create-admin admin@example.com
    python -m app.server

Open http://127.0.0.1:8000 for the public storefront, or append ?review=1 for the 20-screen review navigation and device tools. Sign in as the administrator to access CMS.
Use a strong password at the prompt. SQLite data is stored in data/steelmate.sqlite3 by default; back it up and keep it outside the web directory.
Use --db to select a persistent path. Use --secure-cookie behind a correctly configured HTTPS reverse proxy.

## Verify

    python -m unittest discover -s tests -v
    node --check app/web/api.js
    node --check app/web/views.js
    node --check app/web/main.js
    node tests/views.test.cjs

The API suite exercises authentication, admin role isolation, category creation, product creation/publishing, upload validation, homepage draft/publication, configuration, price/stock validation, customer orders, cancellation, logout, restart persistence, and static asset delivery. The view suite renders all 20 views with representative records. These are not a substitute for actual browser tests.

## Deployment and remaining limitations

- The existing Sites manifest is static-only. It cannot run the Python process or persistent database. A persistent server/volume, HTTPS, backups, production logging and monitoring, mail service, and actual catalogue/legal/support content are not configured here.
- Payment integration is excluded. Unpaid orders never become paid, reserve stock, or trigger fulfilment.
- Password recovery is implemented with expiring, single-use tokens and optional SMTP delivery. Configure STEELMATE_SMTP_HOST, STEELMATE_SMTP_PORT, STEELMATE_SMTP_FROM, optional STEELMATE_SMTP_USER and STEELMATE_SMTP_PASSWORD, and STEELMATE_PUBLIC_ORIGIN (HTTPS). Mail delivery and email verification are not configured; no real shipment tracking is possible before fulfilment.
- The product editor supports up to 12 gallery images, one PDF manual, and optional SKU-specific variants with their own pricing and stock. Navigation uses up/down controls rather than drag-and-drop. Support pages require administrator-supplied content.
- The review shell and CSS are preserved, but functional view HTML has been reworked; pixel-level parity must be checked in a browser.
- This is a staging implementation, not a production-ready acceptance claim. Do not expose the development HTTP server directly to the internet.

## Persistent local container

    docker compose up -d --build
    docker compose exec steelmate python -m app.server --create-admin admin@example.com

The container listens on localhost through port 8000 and retains SQLite data in a named volume. Configure SMTP and HTTPS through the eventual staging or production host. Do not use the static Sites manifest for the server-backed app.
