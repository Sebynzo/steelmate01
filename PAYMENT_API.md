# Provider-neutral sandbox contract v1

The local mock is usable immediately. The external HTTP adapter targets the company-built
sandbox implementing this protocol, not an arbitrary named payment provider. Future
provider-specific code can map the contract behind SandboxAdapter. No live route exists.

## Admin

GET/PUT /api/admin/payments requires admin login. PUT accepts provider, adapter (mock/http),
base_url, public_key, enabled (boolean), mode (test only), and optional write-only secret_key/webhook_secret. Handcrafted live mode requests
are rejected (403). Secret/webhook keys are write-only and masked in UI, never returned by API or saved in
public catalogue configuration. Admin-entered values are Fernet-encrypted in a separate
credential table using STEELMATE_CONFIG_ENCRYPTION_KEY. Blank inputs retain existing
values; environment-supplied secrets override stored ones and lock those fields. A nonempty environment
public key overrides the saved public key. Callback/webhook URLs derive from
STEELMATE_PUBLIC_ORIGIN, never from a browser-supplied Host header.

POST /api/admin/payments/test uses the saved configuration. Mock makes no network call.
HTTP calls GET BASE/health, requiring {"ok":true,"mode":"test"}. It may run while
disabled but never creates a session. Enabling HTTP requires secret and webhook credentials.

## Shop API

Browser mutations require JSON, X-Steelmate: 1 and same-origin cookies. Only the signed
webhook bypasses browser CSRF headers. Cookies are HttpOnly/SameSite=Strict; set Secure
for HTTPS staging.

| Endpoint | Behavior |
| --- | --- |
| GET /api/payments/config | Public enabled/provider/test-mode metadata, no credentials. |
| POST /api/orders | Checkout plus optional idempotency_key (16–120 safe characters). Same payload/key returns same order; changed payload conflicts. Browser sandbox checkout always sends one. |
| POST /api/payments/sessions | Owner login; body {"order_id":123}; Idempotency-Key header required. Server reads amount from stored order, ignoring browser amounts. Returns 201 with session. |
| GET /api/payments/sessions/ID | Owner/admin polling. External pending sessions query gateway; terminal states use durable records. |
| POST /api/payments/sessions/ID/retry | Owner only; retries ambiguous creation with original durable gateway key. |
| POST /api/payments/sessions/ID/simulate | Enabled mock only; body {"status":"succeeded"}, "failed" or "cancelled". Forbidden for external sessions. |
| POST /api/payments/webhook | Raw-body HMAC/timestamp verification, mode/amount/currency checks, event deduplication, atomic state updates. |

Session response: id (local 32-character hex), order_id, amount (integer GBP pence),
currency, status (creating/pending/succeeded/failed/cancelled), adapter, mode=test.
No response contains secrets or card data. Orders expose payment_state
(unpaid/test_pending/test_paid/test_failed/test_cancelled) and payment_session_id for
resume. Legacy payment remains pending: test success is never a paid sale.

No sandbox result changes stock or schedules fulfilment. Admin cancellation cancels
creating/pending sessions. Terminal outcomes never regress. Failed/cancelled attempts
need a new key to create a new session. Order/session idempotency survives restart;
another order or changed order payload with the same key returns 409. Only one active
or successful session per order is allowed. Concurrent retries may reach the gateway,
which MUST implement durable idempotency. Timeouts leave local status creating and return
502; retry uses the SAME merchant session/key. Never change keys to bypass an uncertain
gateway response. This release cannot issue real charges.

## External gateway transport

BASE must exactly match STEELMATE_PAYMENT_SANDBOX_URL and use HTTPS without embedded
credentials, query or fragment. Only the host administrator sets this trusted allowlist.
Use a dedicated sandbox. Redirects are rejected; timeout is 10 seconds; response limit
64 KiB. Calls send Authorization: Bearer ENV_SECRET, X-Payment-Mode: test and JSON headers.
Every response MUST attest mode=test.

POST BASE/sessions receives the following plus Idempotency-Key=merchant_session_id:

```json
{
  "merchant_session_id": "32-character-local-hex-session-id",
  "order_id": 123,
  "amount": 9490,
  "currency": "GBP",
  "mode": "test",
  "callback_url": "https://staging.example/#payment-return?session=local-id",
  "webhook_url": "https://staging.example/api/payments/webhook",
  "public_key": "company-sandbox-public-key"
}
```

Return:

```json
{"id":"gateway_test_123","mode":"test","status":"pending","amount":9490,"currency":"GBP"}
```

Gateway ID: 1–150 letters/digits/underscores/hyphens. GET BASE/sessions/gateway_test_123
returns the same id/amount/currency and current pending/succeeded/failed/cancelled status.
There is no hosted-checkout redirect/card data contract: the company sandbox resolves
its session and reports by polling/webhook. The shop remains in its own checkout/status
pages. A callback only displays verified backend state; URL parameters cannot mark paid.

## Webhook verification

Send exact UTF-8 JSON bytes to /api/payments/webhook:

```json
{"event_id":"evt_unique_123","session_id":"32-character-local-hex-session-id","mode":"test","status":"succeeded","amount":9490,"currency":"GBP"}
```

X-Payment-Signature: t=UNIX_SECONDS,v1=HEX_HMAC_SHA256. Sign timestamp + literal period +
raw bytes using STEELMATE_PAYMENT_WEBHOOK_SECRET. Tolerance: five minutes. Retry with a
fresh timestamp/signature and identical event body. Event IDs/digests are saved atomically
with state transitions: exact duplicates return 200; changed body with same event ID
returns 409. Invalid/stale signatures return 401. Wrong mode/amount/currency is rejected
without mutation. Terminal/regressive events are acknowledged without changing the result.
Inflight signed external events remain accepted after disablement to avoid losing a
previous session result; polling/creation require the original adapter/base URL enabled.

Gateway signing example:

```python
import hashlib, hmac, json, os, time
body = json.dumps(event, separators=(",", ":")).encode()
timestamp = str(int(time.time()))
digest = hmac.new(os.environ["STEELMATE_PAYMENT_WEBHOOK_SECRET"].encode(),
                  timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
headers = {"Content-Type": "application/json",
           "X-Payment-Signature": "t=" + timestamp + ",v1=" + digest}
```

Keep event/session IDs stable through retries. Never put credentials in callback URLs,
JavaScript, Git, exported orders or request logs.
