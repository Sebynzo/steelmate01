"""Write-only payment credentials, encrypted with a host-owned key."""
import os
from cryptography.fernet import Fernet, InvalidToken
from app.store import APIError, require, text

ENV = {"secret_key":"STEELMATE_PAYMENT_SECRET_KEY", "webhook_secret":"STEELMATE_PAYMENT_WEBHOOK_SECRET"}

def cipher():
    key = os.environ.get("STEELMATE_CONFIG_ENCRYPTION_KEY", "")
    try:
        require(key, "Set STEELMATE_CONFIG_ENCRYPTION_KEY to save payment secrets", 503)
        return Fernet(key.encode())
    except (ValueError, TypeError):
        raise APIError(503, "Invalid host configuration encryption key")

class Credentials:
    def __init__(self, store):
        self.store = store
        with store.db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS payment_credentials(name TEXT PRIMARY KEY, encrypted TEXT NOT NULL)")

    def configured(self, name):
        with self.store.db() as db:
            row = self.store.row(db,"SELECT name FROM payment_credentials WHERE name=?",(name,))
        return bool(os.environ.get(ENV[name]) or row)

    def get(self, name):
        value = os.environ.get(ENV[name])
        if value:
            return value
        with self.store.db() as db:
            row = self.store.row(db,"SELECT encrypted FROM payment_credentials WHERE name=?",(name,))
        if not row:
            return ""
        try:
            return cipher().decrypt(row["encrypted"].encode()).decode()
        except (InvalidToken, UnicodeError):
            raise APIError(503, "Stored payment secrets cannot be decrypted with the host key")

    def prepare(self, data):
        updates = {}
        for name, variable in ENV.items():
            value = text(data.get(name, ""), 2000, False)
            if value:
                require(not os.environ.get(variable), "This credential is managed by the server environment")
                updates[name] = cipher().encrypt(value.encode()).decode()
        return updates
