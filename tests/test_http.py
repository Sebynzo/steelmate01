import base64
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from app.server import Handler
from app.store import Store

class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"test.sqlite3"
        self.store=Store(self.path)
        self.store.create_user({"email":"admin@example.test","name":"Admin","password":"test-admin-password"},"admin")
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.server.store=self.store
        self.server.secure_cookie=False
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.port=self.server.server_port

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self,method,path,data=None,cookie=None,status=200,csrf=True):
        conn=http.client.HTTPConnection("127.0.0.1",self.port,timeout=10)
        headers={"Content-Type":"application/json"}
        if csrf:
            headers["X-Steelmate"]="1"
        if cookie:
            headers["Cookie"]=cookie
        try:
            conn.request(method,path,body=json.dumps(data or {}) if method!="GET" else None,headers=headers)
            response=conn.getresponse()
            body=response.read()
            self.assertEqual(response.status,status,body[:500])
            token=response.getheader("Set-Cookie")
            return json.loads(body),token.split(";")[0] if token else None
        finally:
            conn.close()

    def post(self,path,data=None,cookie=None,status=200):
        return self.request("POST",path,data,cookie,status)[0]

    def login(self,email,password):
        return self.request("POST","/api/login",{"email":email,"password":password})[1]

    def test_complete_unpaid_journey(self):
        admin=self.login("admin@example.test","test-admin-password")
        self.request("GET","/api/admin/catalog",status=403)
        self.request("POST","/api/admin/categories",{"name":"Cameras"},admin,403,False)
        parent=self.post("/api/admin/categories",{"name":"Automotive"},admin,201)["id"]
        cat=self.post("/api/admin/categories",{"name":"Cameras","parent_id":parent},admin,201)["id"]
        self.post("/api/admin/categories",{"name":"Cameras"},admin,409)
        self.request("PUT",f"/api/admin/categories/{parent}",{"name":"Automotive","parent_id":cat},admin,400)
        self.request("PUT",f"/api/admin/categories/{cat}",{"name":"Cameras","parent_id":parent},admin)
        pdf=base64.b64encode(b"%PDF-1.4\n%%EOF").decode()
        manual=self.post("/api/admin/media",{"name":"manual.pdf","data":pdf},admin,201)["id"]
        self.post("/api/admin/media",{"name":"script.svg","data":base64.b64encode(b"<svg/>").decode()},admin,400)
        product={"sku":"TEST-001","name":"Test Camera","category_id":cat,"price":12345,"old_price":15000,
                 "stock":3,"threshold":1,"published":0,"description":"Test only","specs":{"Resolution":"4K"},
                 "image_id":None,"manual_id":manual}
        pid=self.post("/api/admin/products",product,admin,201)["id"]
        self.assertEqual(self.request("GET","/api/catalog")[0]["products"],[])
        product["published"]=1
        self.request("PUT",f"/api/admin/products/{pid}",product,admin)
        self.request("DELETE",f"/api/admin/categories/{cat}",{},admin,409)
        draft={"title":"Draft headline","copy":"Draft text","button":"Browse","image":None}
        self.request("PUT","/api/admin/config/homepage_draft",draft,admin)
        self.assertNotEqual(self.request("GET","/api/catalog")[0]["homepage"]["title"],draft["title"])
        self.request("PUT","/api/admin/config/homepage",draft,admin)
        self.request("PUT","/api/admin/config/navigation",{"categories":[cat]},admin)
        self.request("PUT","/api/admin/config/settings",{"company":"Steelmate","phone":"","email":"","address":"",
                     "tax":20,"standard":499,"express":899},admin)
        self.request("PUT","/api/admin/config/support",{"Contact us":"Contact information"},admin)
        catalog=self.request("GET","/api/catalog")[0]
        self.assertEqual(catalog["homepage"]["title"],"Draft headline")
        self.assertEqual(catalog["navigation"],[cat])
        self.assertEqual(catalog["support"]["Contact us"],"Contact information")
        self.assertEqual(catalog["products"][0]["price"],12345)
        account={"name":"Customer","email":"customer@example.test","password":"test-customer-password","accepted":True}
        self.post("/api/register",account,status=201)
        customer=self.login(account["email"],account["password"])
        self.request("GET","/api/admin/catalog",cookie=customer,status=403)
        self.request("PUT","/api/admin/products/"+str(pid),product,customer,403)
        self.request("PUT","/api/account",{"name":"Customer","address":{"address":"1 Test Road","city":"Test City","postcode":"AB1 2CD"}},customer)
        self.assertEqual(self.request("GET","/api/session",cookie=customer)[0]["user"]["address"]["city"],"Test City")
        cart=[{"id":pid,"qty":2,"price":1}]
        quote=self.post("/api/quote",{"cart":cart,"method":"standard"})
        self.assertEqual(quote["total"],25189)
        self.post("/api/quote",{"cart":[{"id":pid,"qty":4}]},status=409)
        delivery={"name":"Customer","phone":"123456","address":"1 Test Road","city":"Test City","postcode":"AB1 2CD"}
        order=self.post("/api/orders",{"cart":cart,"delivery":delivery,"method":"standard","payment":"paid","total":1},customer,201)
        self.assertEqual(order["payment"],"pending")
        self.assertEqual(order["total"],25189)
        self.assertEqual(order["fulfilment"],"not_fulfilled")
        self.assertEqual(self.request("GET","/api/orders",cookie=customer)[0][0]["id"],order["id"])
        self.assertEqual(self.request("GET","/api/admin/orders",cookie=admin)[0][0]["id"],order["id"])
        self.post("/api/register",{"name":"Other","email":"other@example.test","password":"other-account-password","accepted":True},status=201)
        other=self.login("other@example.test","other-account-password")
        self.assertEqual(self.request("GET","/api/orders",cookie=other)[0],[])
        self.post(f"/api/admin/orders/{order['id']}/cancel",{},admin)
        self.assertEqual(self.request("GET","/api/orders",cookie=customer)[0][0]["fulfilment"],"cancelled")
        self.post("/api/logout",cookie=customer)
        self.request("GET","/api/orders",cookie=customer,status=401)
        self.assertEqual(len(self.request("GET","/api/admin/customers",cookie=admin)[0]),2)
        reset=self.store.request_reset(account["email"])
        self.post("/api/password/reset",{"token":reset["token"],"password":"new-test-customer-password"})
        self.post("/api/password/reset",{"token":reset["token"],"password":"other-test-password"},status=400)
        self.request("POST","/api/login",{"email":account["email"],"password":account["password"]},status=401)
        self.login(account["email"],"new-test-customer-password")
        reopened=Store(self.path)
        self.assertEqual(reopened.catalog()["products"][0]["sku"],"TEST-001")
        self.assertEqual(reopened.catalog()["products"][0]["stock"],3)
        self.assertEqual(reopened.catalog()["settings"]["standard"],499)

    def test_variants_and_gallery(self):
        admin=self.login("admin@example.test","test-admin-password")
        cat=self.post("/api/admin/categories",{"name":"Options"},admin,201)["id"]
        png="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+W5ioAAAAASUVORK5CYII="
        mid=self.post("/api/admin/media",{"name":"one.png","data":png},admin,201)["id"]
        mid2=self.post("/api/admin/media",{"name":"two.png","data":png},admin,201)["id"]
        p={"sku":"PARENT","name":"Variant item","category_id":cat,"price":1000,"stock":0,"published":0,
           "image_id":mid,"image_ids":[mid2],"variants":[{"sku":"RED","label":"Red","price":1500,"stock":2},{"sku":"BLUE","label":"Blue","price":1700,"stock":4}]}
        pid=self.post("/api/admin/products",p,admin,201)["id"]
        from app.store import APIError
        with self.assertRaises(APIError):
            self.store.media(mid2)
        p["published"]=1
        self.request("PUT",f"/api/admin/products/{pid}",p,admin)
        product=self.request("GET","/api/catalog")[0]["products"][0]
        self.assertEqual(product["image_ids"],[mid,mid2])
        self.assertEqual(product["available_stock"],6)
        self.assertEqual(product["display_price"],1500)
        self.assertEqual(self.store.media(mid2)["mime"],"image/png")
        self.post("/api/quote",{"cart":[{"id":pid,"qty":1}]},status=409)
        vid=product["variants"][0]["id"]
        quote=self.post("/api/quote",{"cart":[{"id":pid,"variant_id":vid,"qty":2}]})
        self.assertEqual(quote["subtotal"],3000)
        self.assertEqual(quote["items"][0]["sku"],"RED")
        self.post("/api/quote",{"cart":[{"id":pid,"variant_id":vid,"qty":3}]},status=409)
        self.request("PUT",f"/api/admin/products/{pid}",p,admin)
        self.assertEqual(self.request("GET","/api/catalog")[0]["products"][0]["variants"][0]["id"],vid)

    def test_static_assets(self):
        for path in ("/","/styles.css","/api.js","/views.js","/main.js"):
            conn=http.client.HTTPConnection("127.0.0.1",self.port,timeout=10)
            try:
                conn.request("GET",path)
                response=conn.getresponse()
                self.assertEqual(response.status,200,path)
                self.assertGreater(len(response.read()),100)
                self.assertIn("script-src 'self'",response.getheader("Content-Security-Policy"))
            finally:
                conn.close()

if __name__=="__main__":
    unittest.main()
