# Steelmate functional staging shop and CMS

The application is **app/**: a Python server with a persistent SQLite catalogue,
accounts, cart/checkout, CMS CRUD, media, recovery and sandbox payments. The original
**dist/index.html** is an archived design reference, not the application or deployment
output. The static hosting manifest has been removed to prevent publishing that review
as a working shop.

Setup: [STAGING.md](STAGING.md). Gateway contract: [PAYMENT_API.md](PAYMENT_API.md).
Environment template: [.env.example](.env.example).

```sh
python scripts/build_staging.py
```

Output: **build/staging/**, containing the complete server and web assets. Requires
Python 3.10+; install requirements.txt (credential encryption); no frontend compilation. It needs server hosting,
not a static directory deployment.

Quick local test:

```sh
python -m pip install -r requirements.txt
python -m app.server --seed-demo
python -m app.server --create-admin admin@example.com
python -m app.server
```

Shop: http://localhost:8000/ — admin sign-in: http://localhost:8000/#cms-dashboard.
Create the admin password at the prompt (12+ characters). Fixtures never erase existing
company records. No shared passwords are seeded.

Enable the Local sandbox simulator under **Payment API integration** to test success,
failure and cancellation. Secrets are write-only/masked in admin, using environment values or encrypted storage. No real
funds, stock reservation or fulfilment are triggered. Live mode is unavailable and
rejected by backend. Production acceptance awaits company testing and cutover approval.
