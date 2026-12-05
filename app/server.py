"""Local or private staging HTTP server. Use HTTPS reverse proxy before public deployment."""
import argparse
import getpass
import json
import os
import re
import sqlite3
from http import cookies
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from app.store import Store, APIError, require
from app.mail import reset_mail_config, send_reset

ROOT=Path(__file__).resolve().parent
MAX_BODY=7100000

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(ROOT/"web"),**kwargs)

    def log_request(self, code="-", size="-"):
        # Never include reset tokens, webhook bodies, or request query strings in logs.
        self.log_message("%s %s %s",self.command,urlsplit(self.path).path,code)

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def end_headers(self):
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","same-origin")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if self.path.startswith("/api/"):
            self.send_header("Cache-Control","no-store")
        super().end_headers()

    def token(self):
        try:
            jar=cookies.SimpleCookie(self.headers.get("Cookie",""))
            return jar["steelmate"].value if "steelmate" in jar else None
        except cookies.CookieError:
            return None

    def respond(self,value,status=200,token=None,clear=False):
        body=json.dumps(value,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        if token is not None or clear:
            secure="; Secure" if self.server.secure_cookie else ""
            self.send_header("Set-Cookie","steelmate="+(token or "")+
                             "; HttpOnly; SameSite=Strict; Path=/; Max-Age="+("0" if clear else "43200")+secure)
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        require(self.headers.get("X-Steelmate")=="1","Invalid request",403)
        origin=self.headers.get("Origin")
        if origin:
            require(urlsplit(origin).netloc==self.headers.get("Host"),"Invalid origin",403)
        require(self.headers.get_content_type()=="application/json","JSON required",415)
        try:
            length=int(self.headers.get("Content-Length","0"))
            require(0<=length<=MAX_BODY,"Request too large",413)
            data=json.loads(self.rfile.read(length) or b"{}")
        except (ValueError,UnicodeError):
            raise APIError(400,"Invalid JSON")
        require(isinstance(data,dict),"JSON object required")
        return data

    def do_GET(self):
        if urlsplit(self.path).path.startswith("/api/"):
            self.dispatch("GET")
        else:
            super().do_GET()

    def do_POST(self): self.dispatch("POST")
    def do_PUT(self): self.dispatch("PUT")
    def do_DELETE(self): self.dispatch("DELETE")

    def dispatch(self,method):
        path=urlsplit(self.path).path
        store=self.server.store
        try:
            if path=="/api/payments/webhook" and method=="POST":
                try:
                    length=int(self.headers.get("Content-Length","0"))
                except ValueError:
                    raise APIError(400,"Invalid content length")
                require(0<length<=65536,"Invalid webhook size",413)
                return self.respond(store.payments.webhook(self.rfile.read(length),self.headers.get("X-Payment-Signature","")))
            data=self.body() if method!="GET" else {}
            token=self.token()
            user=store.user(token)
            if path=="/api/session" and method=="GET":
                return self.respond({"user":user})
            if path=="/api/catalog" and method=="GET":
                return self.respond(store.catalog())
            if path=="/api/payments/config" and method=="GET":
                return self.respond(store.payments.available())
            if path=="/api/payments/sessions" and method=="POST":
                require(user,"Sign in required",401)
                store.throttle("payment:"+str(user["id"]),60,60)
                return self.respond(store.payments.create(user,data,self.headers.get("Idempotency-Key")),201)
            payment=re.fullmatch(r"/api/payments/sessions/([a-f0-9]{32})(/simulate|/retry)?",path)
            if payment:
                require(user,"Sign in required",401)
                store.throttle("payment:"+str(user["id"]),60,60)
                if method=="GET" and not payment[2]:
                    return self.respond(store.payments.poll(payment[1],user))
                if method=="POST" and payment[2]:
                    if payment[2]=="/retry":
                        with store.db() as db:
                            row=store.payments.owned(db,payment[1],user)
                        require(row["user_id"]==user["id"],"Session owner required",403)
                        return self.respond(store.payments.create(user,{"order_id":row["order_id"]},row["idem_key"]))
                    return self.respond(store.payments.simulate(payment[1],user,data.get("status")))
            if path=="/api/quote" and method=="POST":
                return self.respond(store.quote_public(data))
            if path in ("/api/register","/api/login") and method=="POST":
                store.throttle("auth:"+self.client_address[0])
                if path.endswith("register"):
                    require(data.get("accepted") is True,"Accept the account terms")
                    return self.respond(store.create_user(data),201)
                result,new_token=store.login(data)
                return self.respond(result,token=new_token)
            if path=="/api/password/request" and method=="POST":
                store.throttle("reset:"+self.client_address[0],5)
                config=reset_mail_config()
                result=store.request_reset(data.get("email"))
                if result:
                    try:
                        send_reset(config,result)
                    except Exception as error:
                        self.log_error("Password reset mail failure: %s",type(error).__name__)
                return self.respond({"ok":True})
            if path=="/api/password/reset" and method=="POST":
                store.throttle("reset-use:"+self.client_address[0],10)
                store.reset_password(data)
                return self.respond({"ok":True},clear=True)
            if path=="/api/logout" and method=="POST":
                store.logout(token)
                return self.respond({"ok":True},clear=True)
            media=re.fullmatch(r"/api/media/([0-9]+)",path)
            if media and method=="GET":
                result=store.media(int(media[1]), bool(user and user["role"]=="admin"))
                self.send_response(200)
                self.send_header("Content-Type",result["mime"])
                self.send_header("Content-Length",str(len(result["data"])))
                if result["mime"]=="application/pdf":
                    self.send_header("Content-Disposition","attachment; filename=manual.pdf")
                self.end_headers()
                self.wfile.write(result["data"])
                return
            if path.startswith("/api/admin/"):
                require(user and user["role"]=="admin","Administrator required",403)
                if path=="/api/admin/payments":
                    if method=="GET": return self.respond(store.payments.settings())
                    if method=="PUT": return self.respond(store.payments.save_settings(data))
                if path=="/api/admin/payments/test" and method=="POST":
                    store.throttle("payment-test:"+str(user["id"]),10,60)
                    return self.respond(store.payments.adapter().test())
                media_edit=re.fullmatch(r"/api/admin/media/([0-9]+)",path)
                if media_edit and method in ("PUT","DELETE"):
                    return self.respond(store.edit_media(int(media_edit[1]),data if method=="PUT" else None))
                if path=="/api/admin/catalog" and method=="GET":
                    return self.respond(store.catalog(True))
                if path=="/api/admin/categories" and method=="POST":
                    return self.respond(store.save_category(data),201)
                match=re.fullmatch(r"/api/admin/categories/([0-9]+)",path)
                if match and method=="PUT":
                    return self.respond(store.save_category(data,int(match[1])))
                if match and method=="DELETE":
                    store.delete_category(int(match[1]))
                    return self.respond({"ok":True})
                if path=="/api/admin/products" and method=="POST":
                    return self.respond(store.save_product(data),201)
                match=re.fullmatch(r"/api/admin/products/([0-9]+)",path)
                if match and method=="PUT":
                    return self.respond(store.save_product(data,int(match[1])))
                if match and method=="DELETE":
                    store.delete_product(int(match[1]))
                    return self.respond({"ok":True})
                if path=="/api/admin/media" and method=="POST":
                    return self.respond(store.upload(data),201)
                match=re.fullmatch(r"/api/admin/config/([a-z_]+)",path)
                if match and method=="PUT":
                    return self.respond(store.save_config(match[1],data))
                if path=="/api/admin/customers" and method=="GET":
                    return self.respond(store.customers())
                if path=="/api/admin/orders" and method=="GET":
                    return self.respond(store.orders(user,True))
                match=re.fullmatch(r"/api/admin/orders/([0-9]+)/cancel",path)
                if match and method=="POST":
                    store.cancel_order(int(match[1]))
                    return self.respond({"ok":True})
                raise APIError(404,"Unknown admin endpoint")
            if path=="/api/account" and method=="PUT":
                require(user,"Sign in required",401)
                return self.respond(store.update_account(user,data))
            if path=="/api/orders":
                require(user,"Sign in required",401)
                if method=="GET":
                    return self.respond(store.orders(user))
                if method=="POST":
                    return self.respond(store.create_order(user,data),201)
            raise APIError(404,"Endpoint not found")
        except APIError as error:
            self.respond({"error":error.message},error.status)
        except (sqlite3.Error,TypeError,KeyError,ValueError) as error:
            self.log_error("Request failed: %s",type(error).__name__)
            self.respond({"error":"Unable to complete request"},500)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--db",default=os.environ.get("STEELMATE_DB","data/steelmate.sqlite3"))
    parser.add_argument("--host",default="127.0.0.1")
    parser.add_argument("--port",type=int,default=8000)
    parser.add_argument("--secure-cookie",action="store_true",default=os.environ.get("STEELMATE_SECURE_COOKIE")=="1")
    parser.add_argument("--create-admin",metavar="EMAIL")
    parser.add_argument("--seed-demo",action="store_true",help="Seed sample catalogue, preserving existing content")
    args=parser.parse_args()
    store=Store(args.db)
    if args.seed_demo:
        from app.seed import seed_demo
        print(seed_demo(store))
        return
    if args.create_admin:
        store.create_user({"name":"Administrator","email":args.create_admin,
                           "password":getpass.getpass("Administrator password: ")},"admin")
        print("Administrator created")
        return
    server=ThreadingHTTPServer((args.host,args.port),Handler)
    server.store,server.secure_cookie=store,args.secure_cookie
    print("Steelmate listening on",server.server_address,flush=True)
    server.serve_forever()

if __name__=="__main__":
    main()
