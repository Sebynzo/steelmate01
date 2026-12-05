"""Provider-neutral sandbox protocol. This release cannot initiate live payments."""
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from app.store import APIError, require, text, integer, json_dump
from app.credentials import Credentials

DEFAULT_CONFIG = {"provider": "Local sandbox", "adapter": "mock", "base_url": "",
                  "public_key": "", "enabled": False, "mode": "test"}
STATES = ("pending", "succeeded", "failed", "cancelled")
SCHEMA = """
CREATE TABLE IF NOT EXISTS payment_sessions(
 id TEXT PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id),
 user_id INTEGER NOT NULL REFERENCES users(id), idem_key TEXT NOT NULL,
 amount INTEGER NOT NULL, currency TEXT NOT NULL DEFAULT 'GBP',
 provider TEXT NOT NULL, adapter TEXT NOT NULL, base_url TEXT NOT NULL,
 provider_id TEXT, status TEXT NOT NULL DEFAULT 'creating'
 CHECK(status IN ('creating','pending','succeeded','failed','cancelled')),
 created INTEGER NOT NULL, updated INTEGER NOT NULL,
 UNIQUE(user_id,idem_key));
CREATE INDEX IF NOT EXISTS payment_order ON payment_sessions(order_id);
CREATE TABLE IF NOT EXISTS payment_events(
 event_id TEXT PRIMARY KEY, digest TEXT NOT NULL, session_id TEXT NOT NULL,
 received INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS order_requests(
 user_id INTEGER NOT NULL, idem_key TEXT NOT NULL, digest TEXT NOT NULL,
 order_id INTEGER NOT NULL REFERENCES orders(id), PRIMARY KEY(user_id,idem_key));
"""


def public_origin():
    origin = os.environ.get("STEELMATE_PUBLIC_ORIGIN", "http://localhost:8000").rstrip("/")
    parts = urlsplit(origin)
    require(parts.scheme in ("http", "https") and parts.netloc and not parts.path
            and not parts.query and not parts.fragment and not parts.username,
            "Set a valid STEELMATE_PUBLIC_ORIGIN", 503)
    require(parts.scheme == "https" or parts.hostname in ("localhost", "127.0.0.1"),
            "Staging public origin requires HTTPS", 503)
    return origin


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class SandboxAdapter:
    """External gateway must implement the documented /health and /sessions contract."""
    def __init__(self, config, secret=None):
        self.config = config
        self.secret = secret if secret is not None else os.environ.get("STEELMATE_PAYMENT_SECRET_KEY", "")
        require(config["mode"] == "test", "Live payments are disabled in this release", 403)

    def call(self, method, path, payload=None, key=None):
        base = self.config["base_url"]
        allowed = os.environ.get("STEELMATE_PAYMENT_SANDBOX_URL", "").rstrip("/")
        require(allowed and base == allowed, "Base URL must match the environment sandbox allowlist", 400)
        parts = urlsplit(base)
        require(parts.scheme == "https" and parts.hostname and not parts.username
                and not parts.query and not parts.fragment,
                "Sandbox gateway must use HTTPS without credentials or query parameters")
        secret = self.secret
        require(secret, "Sandbox secret key is not configured", 503)
        headers = {"Authorization": "Bearer " + secret, "X-Payment-Mode": "test",
                   "Content-Type": "application/json", "Accept": "application/json"}
        if key:
            headers["Idempotency-Key"] = key
        req = urllib.request.Request(base + path, method=method, headers=headers,
                                     data=json_dump(payload).encode() if payload is not None else None)
        try:
            with urllib.request.build_opener(NoRedirect).open(req, timeout=10) as response:
                raw = response.read(65537)
                require(len(raw) <= 65536, "Sandbox response too large", 502)
                result = json.loads(raw)
        except (urllib.error.URLError, OSError, ValueError):
            raise APIError(502, "Sandbox gateway unavailable; retry with the same idempotency key")
        require(isinstance(result, dict) and result.get("mode") == "test",
                "Gateway did not confirm test mode", 502)
        return result

    def test(self):
        if self.config["adapter"] == "mock":
            return {"ok": True, "mode": "test", "message": "Local sandbox ready. No network or charges."}
        result = self.call("GET", "/health")
        require(result.get("ok") is True, "Sandbox health check failed", 502)
        return {"ok": True, "mode": "test", "message": "Sandbox protocol connection verified."}

    def create(self, session):
        if session["adapter"] == "mock":
            return {"id": "mock_" + session["id"], "mode": "test", "status": "pending",
                    "amount": session["amount"], "currency": session["currency"]}
        return self.call("POST", "/sessions", {
            "merchant_session_id": session["id"], "order_id": session["order_id"],
            "amount": session["amount"], "currency": session["currency"], "mode": "test",
            "callback_url": public_origin() + "/#payment-return?session=" + session["id"],
            "webhook_url": public_origin() + "/api/payments/webhook",
            "public_key": self.config["public_key"]}, session["id"])

    def poll(self, session):
        if session["adapter"] == "mock":
            return None
        require(session["provider_id"], "Session creation is incomplete; retry creation", 409)
        return self.call("GET", "/sessions/" + session["provider_id"])


class Payments:
    def __init__(self, store):
        self.store = store
        self.credentials = Credentials(store)
        with store.db() as db:
            db.executescript(SCHEMA)
            # Additive migration preserves the original unpaid-order contract.
            columns = {r["name"] for r in db.execute("PRAGMA table_info(orders)")}
            if "payment_state" not in columns:
                db.execute("ALTER TABLE orders ADD COLUMN payment_state TEXT NOT NULL DEFAULT 'unpaid'")
            db.execute("INSERT OR IGNORE INTO config VALUES('payments',?)", (json_dump(DEFAULT_CONFIG),))

    def config(self):
        with self.store.db() as db:
            return self.store.config(db, "payments")

    def settings(self):
        cfg = self.config()
        cfg["public_key"] = os.environ.get("STEELMATE_PAYMENT_PUBLIC_KEY") or cfg["public_key"]
        return {**cfg, "live_available": False,
                "secret_key_configured": self.credentials.configured("secret_key"),
                "webhook_secret_configured": self.credentials.configured("webhook_secret"),
                "secret_key_locked": bool(os.environ.get("STEELMATE_PAYMENT_SECRET_KEY")),
                "webhook_secret_locked": bool(os.environ.get("STEELMATE_PAYMENT_WEBHOOK_SECRET")),
                "callback_url": public_origin() + "/#payment-return",
                "webhook_url": public_origin() + "/api/payments/webhook"}

    def save_settings(self, data):
        require(data.get("mode") == "test", "Live payments are disabled in this release", 403)
        encrypted = self.credentials.prepare(data)
        cfg = {"provider": text(data.get("provider"), 120), "mode": "test",
               "adapter": data.get("adapter"), "enabled": data.get("enabled"),
               "base_url": text(data.get("base_url", ""), 500, False).rstrip("/"),
               "public_key": text(data.get("public_key", ""), 500, False)}
        require(cfg["adapter"] in ("mock", "http"), "Unknown sandbox adapter")
        require(type(cfg["enabled"]) is bool, "Invalid enabled setting")
        if cfg["adapter"] == "http":
            allowed = os.environ.get("STEELMATE_PAYMENT_SANDBOX_URL", "").rstrip("/")
            require(allowed and cfg["base_url"] == allowed, "Set the sandbox URL environment allowlist first")
            parts = urlsplit(allowed)
            require(parts.scheme == "https" and parts.hostname and not parts.username
                    and not parts.query and not parts.fragment, "Sandbox gateway requires an HTTPS base URL")
            if cfg["enabled"]:
                require((data.get("secret_key") or self.credentials.get("secret_key")) and
                        (data.get("webhook_secret") or self.credentials.get("webhook_secret")),
                        "Set sandbox secret and webhook environment variables before enabling")
        with self.store.db() as db:
            for name, value in encrypted.items():
                db.execute("INSERT INTO payment_credentials VALUES(?,?) ON CONFLICT(name) DO UPDATE SET encrypted=excluded.encrypted", (name,value))
            db.execute("UPDATE config SET value=? WHERE key='payments'", (json_dump(cfg),))
        return self.settings()

    def adapter(self, config=None):
        cfg = config or self.settings()
        return SandboxAdapter(cfg, self.credentials.get("secret_key") if cfg["adapter"] == "http" else "")

    def available(self):
        cfg = self.config()
        return {"enabled": cfg["enabled"], "mode": "test", "provider": cfg["provider"]}

    @staticmethod
    def view(row):
        return {k: row[k] for k in ("id", "order_id", "amount", "currency", "status", "adapter")} | {"mode": "test"}

    def owned(self, db, sid, user):
        row = self.store.row(db, "SELECT * FROM payment_sessions WHERE id=?", (sid,))
        require(row and (row["user_id"] == user["id"] or user["role"] == "admin"), "Payment session not found", 404)
        return row

    def create(self, user, data, key):
        require(isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_-]{16,120}", key),
                "Supply an Idempotency-Key of 16–120 letters, numbers, underscores or hyphens")
        oid = integer(data.get("order_id"), 1)
        cfg = self.settings()
        require(cfg["enabled"], "Sandbox payments are disabled", 409)
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            order = self.store.row(db, "SELECT * FROM orders WHERE id=? AND user_id=?", (oid, user["id"]))
            require(order, "Order not found", 404)
            row = self.store.row(db, "SELECT * FROM payment_sessions WHERE user_id=? AND idem_key=?", (user["id"], key))
            if row:
                require(row["order_id"] == oid, "Idempotency key belongs to another order", 409)
                if row["status"] != "creating":
                    return self.view(row)
            require(order["fulfilment"] != "cancelled", "Order is cancelled", 409)
            if not row:
                existing = self.store.row(db, "SELECT * FROM payment_sessions WHERE order_id=? AND status IN ('creating','pending','succeeded')", (oid,))
                require(not existing, "Order already has an active or successful sandbox session; resume it from order history", 409)
                sid = secrets.token_hex(16)
                now = int(time.time())
                db.execute("""INSERT INTO payment_sessions(id,order_id,user_id,idem_key,amount,provider,adapter,base_url,created,updated)
                              VALUES(?,?,?,?,?,?,?,?,?,?)""",
                           (sid, oid, user["id"], key, order["total"], cfg["provider"], cfg["adapter"], cfg["base_url"], now, now))
                row = self.store.row(db, "SELECT * FROM payment_sessions WHERE id=?", (sid,))
                db.execute("UPDATE orders SET payment_state='test_pending' WHERE id=?", (oid,))
        # Retrying an ambiguous network result reuses the gateway's idempotency key.
        require(row["adapter"] == cfg["adapter"] and row["base_url"] == cfg["base_url"],
                "Restore the original sandbox adapter settings to retry this session", 409)
        result = self.adapter(cfg).create(row)
        self.validate_result(row, result)
        provider_id = result.get("id")
        require(isinstance(provider_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,150}", provider_id), "Invalid gateway session ID", 502)
        with self.store.db() as db:
            db.execute("UPDATE payment_sessions SET provider_id=?, status=CASE WHEN status='creating' THEN 'pending' ELSE status END WHERE id=?", (provider_id, row["id"]))
        self.transition(row["id"], result["status"])
        with self.store.db() as db:
            return self.view(self.owned(db, row["id"], user))

    @staticmethod
    def validate_result(row, result):
        require(result.get("mode") == "test" and result.get("status") in STATES
                and type(result.get("amount")) is int and result["amount"] == row["amount"]
                and result.get("currency") == row["currency"], "Invalid sandbox status, mode, amount or currency", 502)

    def transition(self, sid, state, event=None):
        require(state in STATES, "Invalid sandbox payment state")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self.store.row(db, "SELECT * FROM payment_sessions WHERE id=?", (sid,))
            require(row, "Payment session not found", 404)
            if event:
                eid, digest = event
                prior = self.store.row(db, "SELECT * FROM payment_events WHERE event_id=?", (eid,))
                if prior:
                    require(prior["digest"] == digest, "Webhook event ID reused with different content", 409)
                    return
                db.execute("INSERT INTO payment_events VALUES(?,?,?,?)", (eid, digest, sid, int(time.time())))
            order = self.store.row(db, "SELECT fulfilment FROM orders WHERE id=?", (row["order_id"],))
            # Terminal states never regress; cancelled orders cannot become paid.
            if row["status"] in ("succeeded", "failed", "cancelled"):
                return
            if order["fulfilment"] == "cancelled":
                state = "cancelled"
            db.execute("UPDATE payment_sessions SET status=?,updated=? WHERE id=?", (state, int(time.time()), sid))
            labels = {"pending": "test_pending", "succeeded": "test_paid", "failed": "test_failed", "cancelled": "test_cancelled"}
            db.execute("UPDATE orders SET payment_state=? WHERE id=?", (labels[state], row["order_id"]))

    def poll(self, sid, user):
        with self.store.db() as db:
            row = self.owned(db, sid, user)
        if row["status"] == "pending" and row["adapter"] == "http":
            cfg = self.settings()
            require(cfg["enabled"] and cfg["adapter"] == "http" and cfg["base_url"] == row["base_url"],
                    "Original sandbox provider is disabled or changed", 409)
            result = self.adapter(cfg).poll(row)
            self.validate_result(row, result)
            require(result.get("id") == row["provider_id"], "Sandbox session identity mismatch", 502)
            self.transition(sid, result["status"])
        with self.store.db() as db:
            return self.view(self.owned(db, sid, user))

    def simulate(self, sid, user, state):
        cfg = self.config()
        require(cfg["enabled"] and cfg["adapter"] == "mock", "Local sandbox is disabled", 409)
        with self.store.db() as db:
            row = self.owned(db, sid, user)
        require(row["adapter"] == "mock", "Simulation is only available for local sandbox sessions", 403)
        require(state in ("succeeded", "failed", "cancelled"), "Choose a sandbox outcome")
        self.transition(sid, state)
        return self.poll(sid, user)

    def webhook(self, raw, signature):
        secret = self.credentials.get("webhook_secret")
        require(secret, "Webhook secret is not configured", 503)
        try:
            require(re.fullmatch(r"t=[0-9]{1,12},v1=[a-f0-9]{64}", signature or ""), "Invalid webhook signature", 401)
            parts = dict(item.split("=", 1) for item in signature.split(","))
            stamp = parts["t"]
            require(abs(int(time.time()) - int(stamp)) <= 300, "Expired webhook", 401)
            expected = hmac.new(secret.encode(), stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
            require(hmac.compare_digest(expected, parts["v1"]), "Invalid webhook signature", 401)
        except (ValueError, KeyError, AttributeError):
            raise APIError(401, "Invalid webhook signature")
        try:
            event = json.loads(raw)
            require(isinstance(event, dict), "Invalid webhook")
            eid = text(event.get("event_id"), 150)
            sid = text(event.get("session_id"), 150)
        except (ValueError, UnicodeError):
            raise APIError(400, "Invalid webhook JSON")
        with self.store.db() as db:
            row = self.store.row(db, "SELECT * FROM payment_sessions WHERE id=?", (sid,))
        require(row, "Payment session not found", 404)
        require(row["adapter"] == "http", "Webhooks are only accepted for external sandbox sessions", 403)
        self.validate_result(row, event)
        self.transition(sid, event["status"], (eid, hashlib.sha256(raw).hexdigest()))
        return {"ok": True}
