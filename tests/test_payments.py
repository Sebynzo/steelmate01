import hashlib
import hmac
import http.client
import json
import os
import time
import unittest
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from cryptography.fernet import Fernet

import test_http
from app.payments import SandboxAdapter
from app.seed import seed_demo
from app.store import APIError, Store, SCHEMA as STORE_SCHEMA


class PaymentsHTTP(unittest.TestCase):
    setUp = test_http.EndToEnd.setUp
    tearDown = test_http.EndToEnd.tearDown
    request = test_http.EndToEnd.request
    post = test_http.EndToEnd.post

    def api(self, method, path, data=None, cookie=None, status=200, headers=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            body = raw if raw is not None else json.dumps(data or {}).encode()
            conn.request(method, path, body if method != "GET" else None,
                         {"Content-Type":"application/json","X-Steelmate":"1","Cookie":cookie or "",**(headers or {})})
            response = conn.getresponse()
            result = response.read()
            self.assertEqual(response.status, status, result[:500])
            return json.loads(result)
        finally:
            conn.close()

    def customer(self, name="one"):
        email = name+"@example.test"
        self.store.create_user({"email":email,"name":name,"password":"test-customer-password"})
        return self.request("POST","/api/login",{"email":email,"password":"test-customer-password"})[1]

    def setup_order(self, cookie):
        seed_demo(self.store)
        p = next(p for p in self.store.catalog()["products"] if p["sku"]=="DEMO-CAM-01")
        data = {"cart":[{"id":p["id"],"qty":1}],"method":"standard",
                "delivery":{"name":"Sample","phone":"0123","address":"1 Test Road","city":"Test","postcode":"AB1"},
                "idempotency_key":"test-order-key-000001"}
        order = self.api("POST","/api/orders",data,cookie,201)
        return order, data

    def admin(self):
        return self.request("POST","/api/login",{"email":"admin@example.test","password":"test-admin-password"})[1]

    def enable(self, admin, adapter="mock"):
        return self.api("PUT","/api/admin/payments",{"provider":"Test gateway","mode":"test","enabled":True,
                        "adapter":adapter,"base_url":"https://sandbox.example.test" if adapter=="http" else "","public_key":"test-public"},admin)

    def session(self, cookie, order, key="test-payment-key-0001", status=201):
        return self.api("POST","/api/payments/sessions",{"order_id":order["id"],"amount":1},cookie,status,
                        {"Idempotency-Key":key})

    def test_mock_idempotency_ownership_and_restart(self):
        admin, cookie = self.admin(), self.customer()
        self.enable(admin)
        self.api("POST","/api/admin/payments/test",{},admin)
        order, data = self.setup_order(cookie)
        duplicate = self.api("POST","/api/orders",data,cookie,201)
        self.assertEqual(order["id"], duplicate["id"])
        changed = dict(data, delivery={**data["delivery"],"city":"Other"})
        self.api("POST","/api/orders",changed,cookie,409)
        first = self.session(cookie,order)
        self.assertEqual(first["amount"],order["total"])
        self.assertEqual(first,self.session(cookie,order))
        self.session(cookie,order,"another-payment-key-0001",409)
        other = self.customer("two")
        self.api("GET","/api/payments/sessions/"+first["id"],cookie=other,status=404)
        self.api("POST","/api/payments/sessions/"+first["id"]+"/simulate",{"status":"succeeded"},other,404)
        success = self.api("POST","/api/payments/sessions/"+first["id"]+"/simulate",{"status":"succeeded"},cookie)
        self.assertEqual(success["status"],"succeeded")
        self.server.store = Store(self.path)
        self.assertEqual(self.api("GET","/api/payments/sessions/"+first["id"],cookie=cookie)["status"],"succeeded")
        self.api("POST","/api/payments/sessions/"+first["id"]+"/simulate",{"status":"failed"},cookie)
        orders = self.api("GET","/api/orders",cookie=cookie)
        self.assertEqual(orders[0]["payment_state"],"test_paid")
        self.assertEqual(orders[0]["payment"],"pending")  # Never a real paid order.
        self.assertEqual(orders[0]["fulfilment"],"not_fulfilled")
        self.assertEqual(next(p for p in self.store.catalog()["products"] if p["sku"]=="DEMO-CAM-01")["stock"],15)
        self.assertEqual(len(self.api("GET","/api/orders",cookie=cookie)),1)

    def test_disabled_live_and_secrets(self):
        admin, cookie = self.admin(), self.customer()
        order,_ = self.setup_order(cookie)
        self.session(cookie,order,status=409)
        self.api("GET","/api/admin/payments",cookie=cookie,status=403)
        self.api("PUT","/api/admin/payments",{"mode":"live"},admin,403)
        self.api("PUT","/api/admin/payments",{"mode":"test","secret_key":"unit-test-secret"},admin,503)
        with patch.dict(os.environ,{"STEELMATE_PAYMENT_SECRET_KEY":"unit-test-secret","STEELMATE_PAYMENT_WEBHOOK_SECRET":"unit-webhook-secret"}):
            result = self.api("GET","/api/admin/payments",cookie=admin)
            self.assertTrue(result["secret_key_configured"])
            self.assertNotIn("unit-test-secret",json.dumps(result))
            self.assertNotIn("unit-webhook-secret",json.dumps(result))
            self.assertNotIn("secret_key",self.api("GET","/api/payments/config"))

    def test_signed_webhook_and_ambiguous_network_retry(self):
        admin, cookie = self.admin(), self.customer()
        order,_ = self.setup_order(cookie)
        env={"STEELMATE_PAYMENT_SANDBOX_URL":"https://sandbox.example.test",
             "STEELMATE_PAYMENT_SECRET_KEY":"unit-api-secret","STEELMATE_PAYMENT_WEBHOOK_SECRET":"unit-webhook-secret"}
        with patch.dict(os.environ,env):
            self.enable(admin,"http")
            result={"id":"remote_test_1","mode":"test","status":"pending","amount":order["total"],"currency":"GBP"}
            with patch.object(SandboxAdapter,"create",side_effect=APIError(502,"Gateway unavailable")):
                self.session(cookie,order,status=502)
            session=self.api("GET","/api/orders",cookie=cookie)[0]["payment_session_id"]
            self.assertEqual(self.api("GET","/api/payments/sessions/"+session,cookie=cookie)["status"],"creating")
            with patch.object(SandboxAdapter,"create",return_value=result) as create:
                retried=self.api("POST","/api/payments/sessions/"+session+"/retry",{},cookie)
                self.assertEqual(retried["id"],session)
                self.assertEqual(create.call_args.args[0]["id"],session)
            event={"event_id":"evt_1","session_id":session,"mode":"test","amount":order["total"],"currency":"GBP","status":"succeeded"}
            raw=json.dumps(event).encode()
            def sign(body, timestamp=None):
                stamp=str(int(time.time()) if timestamp is None else timestamp)
                return "t="+stamp+",v1="+hmac.new(env["STEELMATE_PAYMENT_WEBHOOK_SECRET"].encode(),stamp.encode()+b"."+body,hashlib.sha256).hexdigest()
            self.api("POST","/api/payments/webhook",raw=raw,status=401)
            self.api("POST","/api/payments/webhook",raw=raw,headers={"X-Payment-Signature":sign(raw,1)},status=401)
            headers={"X-Payment-Signature":sign(raw)}
            self.api("POST","/api/payments/webhook",raw=raw,headers=headers)
            self.api("POST","/api/payments/webhook",raw=raw,headers=headers)
            other_raw=json.dumps(dict(event,status="failed")).encode()
            self.api("POST","/api/payments/webhook",raw=other_raw,headers={"X-Payment-Signature":sign(other_raw)},status=409)
            bad=json.dumps(dict(event,event_id="evt_bad",amount=1)).encode()
            self.api("POST","/api/payments/webhook",raw=bad,headers={"X-Payment-Signature":sign(bad)},status=502)
            self.assertEqual(self.api("GET","/api/orders",cookie=cookie)[0]["payment_state"],"test_paid")
            self.assertEqual(self.api("GET","/api/payments/sessions/"+session,cookie=cookie)["status"],"succeeded")

    def test_failed_retry_and_cancelled_order(self):
        admin, cookie = self.admin(), self.customer()
        self.enable(admin)
        order,_ = self.setup_order(cookie)
        first=self.session(cookie,order)
        self.api("POST","/api/payments/sessions/"+first["id"]+"/simulate",{"status":"failed"},cookie)
        second=self.session(cookie,order,"retry-payment-key-0001")
        self.assertNotEqual(first["id"],second["id"])
        self.api("POST",f"/api/admin/orders/{order['id']}/cancel",{},admin)
        self.api("POST","/api/payments/sessions/"+second["id"]+"/simulate",{"status":"succeeded"},cookie)
        self.assertEqual(self.api("GET","/api/orders",cookie=cookie)[0]["payment_state"],"test_cancelled")
        self.session(cookie,order,"cancelled-payment-key-01",409)

    def test_seed_and_media_crud(self):
        self.assertIn("6 sample products",seed_demo(self.store))
        self.assertIn("0 sample products",seed_demo(self.store))
        self.assertEqual(len(self.store.catalog()["products"]),5)
        self.assertEqual(len(self.store.catalog(True)["products"]),6)
        p=self.store.catalog()["products"][0]
        with self.assertRaises(APIError):
            self.store.edit_media(p["image_id"])
        self.store.edit_media(p["image_id"],{"name":"Renamed fixture.png"})
        self.assertEqual(self.store.media(p["image_id"])["name"],"Renamed fixture.png")
        mid=self.store.upload({"name":"unreferenced.png","data":"iVBORw0KGgo="})["id"]
        self.store.edit_media(mid)
        with self.assertRaises(APIError): self.store.media(mid,True)

    def test_encrypted_admin_secrets(self):
        admin=self.admin()
        payload={"provider":"Test gateway","adapter":"http","mode":"test","enabled":True,
                 "base_url":"https://sandbox.example.test","public_key":"unit-public",
                 "secret_key":"unit-admin-secret","webhook_secret":"unit-admin-webhook"}
        key=Fernet.generate_key().decode()
        with patch.dict(os.environ,{"STEELMATE_CONFIG_ENCRYPTION_KEY":key,"STEELMATE_PAYMENT_SANDBOX_URL":payload["base_url"]}):
            result=self.api("PUT","/api/admin/payments",payload,admin)
            self.assertTrue(result["secret_key_configured"])
            self.assertNotIn("unit-admin-secret",json.dumps(result))
            with self.store.db() as db:
                encrypted=db.execute("SELECT encrypted FROM payment_credentials WHERE name='secret_key'").fetchone()[0]
            self.assertNotIn("unit-admin-secret",encrypted)
            self.assertEqual(Fernet(key.encode()).decrypt(encrypted.encode()).decode(),"unit-admin-secret")
            self.assertEqual(Store(self.path).payments.credentials.get("secret_key"),"unit-admin-secret")
            keep=dict(payload,secret_key="",webhook_secret="")
            self.api("PUT","/api/admin/payments",keep,admin)
            self.assertEqual(self.store.payments.credentials.get("webhook_secret"),"unit-admin-webhook")
            with patch.dict(os.environ,{"STEELMATE_CONFIG_ENCRYPTION_KEY":Fernet.generate_key().decode()}):
                with self.assertRaises(APIError): self.store.payments.credentials.get("secret_key")
            with patch.dict(os.environ,{"STEELMATE_PAYMENT_SECRET_KEY":"unit-env-override"}):
                self.assertEqual(self.store.payments.credentials.get("secret_key"),"unit-env-override")
                self.assertTrue(self.api("GET","/api/admin/payments",cookie=admin)["secret_key_locked"])

    def test_concurrent_session_retries(self):
        admin, cookie = self.admin(), self.customer()
        self.enable(admin)
        order,_=self.setup_order(cookie)
        with ThreadPoolExecutor(max_workers=4) as pool:
            sessions=list(pool.map(lambda _:self.session(cookie,order),range(4)))
        self.assertEqual(len({s["id"] for s in sessions}),1)
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM payment_sessions").fetchone()[0],1)

    def test_external_polling(self):
        admin, cookie=self.admin(),self.customer()
        order,_=self.setup_order(cookie)
        env={"STEELMATE_PAYMENT_SANDBOX_URL":"https://sandbox.example.test",
             "STEELMATE_PAYMENT_SECRET_KEY":"unit-api-secret","STEELMATE_PAYMENT_WEBHOOK_SECRET":"unit-webhook-secret"}
        result={"id":"remote_poll_1","mode":"test","status":"pending","amount":order["total"],"currency":"GBP"}
        with patch.dict(os.environ,env):
            self.enable(admin,"http")
            with patch.object(SandboxAdapter,"create",return_value=result):
                first=self.session(cookie,order)
            url="/api/payments/sessions/"+first["id"]
            with patch.object(SandboxAdapter,"poll",return_value=dict(result,mode="live")):
                self.api("GET",url,cookie=cookie,status=502)
            self.assertEqual(self.api("GET","/api/orders",cookie=cookie)[0]["payment_state"],"test_pending")
            with patch.object(SandboxAdapter,"poll",return_value=dict(result,status="succeeded")):
                self.assertEqual(self.api("GET",url,cookie=cookie)["status"],"succeeded")
            self.assertEqual(self.api("GET","/api/orders",cookie=cookie)[0]["payment_state"],"test_paid")

    def test_legacy_database_migration(self):
        path=self.path.parent/"legacy.sqlite3"
        with sqlite3.connect(path) as db:
            db.executescript(STORE_SCHEMA)
            db.execute("INSERT INTO users VALUES(1,'legacy@example.test','Legacy','unused','customer','{}')")
            db.execute("INSERT INTO orders(user_id,items,delivery,subtotal,shipping,total) VALUES(1,'[]','{}',100,20,120)")
        migrated=Store(path)
        rows=migrated.orders({"id":1})
        self.assertEqual((rows[0]["total"],rows[0]["payment"],rows[0]["payment_state"]),(120,"pending","unpaid"))

    def test_recovery_smtp_reset_and_expiry(self):
        cookie=self.customer()
        env={"STEELMATE_SMTP_HOST":"smtp.example.test","STEELMATE_SMTP_FROM":"sender@example.test",
             "STEELMATE_PUBLIC_ORIGIN":"https://staging.example.test"}
        self.api("POST","/api/password/request",{"email":"one@example.test"},status=503)
        with patch.dict(os.environ,env), patch("app.mail.smtplib.SMTP") as smtp:
            self.api("POST","/api/password/request",{"email":"one@example.test"})
            client=smtp.return_value.__enter__.return_value
            client.starttls.assert_called_once()
            message=client.send_message.call_args.args[0]
            token=message.get_content().split("token=",1)[1].split()[0]
            payload={"token":token,"password":"new-test-customer-password"}
            self.api("POST","/api/password/reset",payload)
            self.api("POST","/api/password/reset",payload,status=400)
            self.assertIsNone(self.api("GET","/api/session",cookie=cookie)["user"])
            result=self.store.request_reset("one@example.test")
            with self.store.db() as db:
                db.execute("UPDATE password_resets SET expires=1")
            self.api("POST","/api/password/reset",dict(payload,token=result["token"]),status=400)


class AdapterContract(unittest.TestCase):
    def test_gateway_transport_and_sandbox_attestation(self):
        config={"adapter":"http","base_url":"https://sandbox.example.test","mode":"test","public_key":"test-public"}
        row={"id":"unit_session","order_id":1,"amount":1234,"currency":"GBP","adapter":"http"}
        env={"STEELMATE_PAYMENT_SANDBOX_URL":config["base_url"],"STEELMATE_PAYMENT_SECRET_KEY":"unit-secret"}
        with patch.dict(os.environ,env), patch("app.payments.urllib.request.build_opener") as opener:
            response=opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value=json.dumps({"mode":"test","status":"pending"}).encode()
            SandboxAdapter(config).create(row)
            request=opener.return_value.open.call_args.args[0]
            self.assertEqual(request.get_header("Idempotency-key"),"unit_session")
            self.assertEqual(request.get_header("X-payment-mode"),"test")
            self.assertEqual(json.loads(request.data)["amount"],1234)
            response.read.return_value=b'{"mode":"live"}'
            with self.assertRaises(APIError): SandboxAdapter(config).test()
            with self.assertRaises(APIError): SandboxAdapter(dict(config,base_url="https://other.example.test")).test()
            with self.assertRaises(APIError): SandboxAdapter(dict(config,mode="live"))

if __name__=="__main__":
    unittest.main()
