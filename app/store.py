"""Persistent catalogue, accounts, media and unpaid orders."""
import base64
import binascii
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path

class APIError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message
        super().__init__(message)

def require(condition, message, status=400):
    if not condition:
        raise APIError(status, message)

def text(value, maximum=500, required=True):
    require(isinstance(value, str), "Expected text")
    value = value.strip()
    require(len(value) <= maximum and (value or not required), "Invalid text length")
    return value

def integer(value, minimum=0, maximum=100000000):
    require(type(value) is int and minimum <= value <= maximum, "Invalid number")
    return value

def email(value):
    value = text(value, 254).lower()
    require(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value), "Invalid email")
    return value

def password_hash(password, salt=None):
    require(isinstance(password, str) and 12 <= len(password) <= 256,
            "Password must be 12–256 characters")
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600000)
    return salt + ":" + digest.hex()

def verify_password(password, encoded):
    try:
        return hmac.compare_digest(password_hash(password, encoded.split(":")[0]), encoded)
    except (APIError, ValueError):
        return False

def json_load(value):
    return json.loads(value)

def json_dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

DEFAULTS = {
    "settings": {"company":"Steelmate","phone":"","email":"","address":"",
                 "currency":"GBP","tax":20,"standard":495,"express":795},
    "homepage": {"title":"Drive smarter. Travel safer.",
                 "copy":"Dash cameras, parking assistance and essential vehicle technology selected for everyday confidence.",
                 "button":"Shop products","image":None},
    "navigation": [],
    "support": {}
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
 id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
 password TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('customer','admin')),
 address TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS sessions(
 token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS categories(
 id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE,
 parent_id INTEGER REFERENCES categories(id) ON DELETE RESTRICT);
CREATE TABLE IF NOT EXISTS media(
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, mime TEXT NOT NULL, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS products(
 id INTEGER PRIMARY KEY, sku TEXT NOT NULL COLLATE NOCASE UNIQUE, name TEXT NOT NULL,
 category_id INTEGER NOT NULL REFERENCES categories(id),
 price INTEGER NOT NULL CHECK(price>=0), old_price INTEGER,
 stock INTEGER NOT NULL CHECK(stock>=0), threshold INTEGER NOT NULL DEFAULT 5,
 published INTEGER NOT NULL CHECK(published IN (0,1)), description TEXT NOT NULL,
 specs TEXT NOT NULL, image_id INTEGER REFERENCES media(id),
 manual_id INTEGER REFERENCES media(id));
CREATE TABLE IF NOT EXISTS product_images(
 product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
 media_id INTEGER NOT NULL REFERENCES media(id), position INTEGER NOT NULL,
 PRIMARY KEY(product_id,media_id));
CREATE TABLE IF NOT EXISTS product_variants(
 id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
 sku TEXT NOT NULL COLLATE NOCASE UNIQUE, label TEXT NOT NULL,
 price INTEGER NOT NULL CHECK(price>=0), stock INTEGER NOT NULL CHECK(stock>=0));
CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders(
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
 created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, items TEXT NOT NULL, delivery TEXT NOT NULL,
 subtotal INTEGER NOT NULL, shipping INTEGER NOT NULL, total INTEGER NOT NULL,
 payment TEXT NOT NULL DEFAULT 'pending' CHECK(payment='pending'),
 fulfilment TEXT NOT NULL DEFAULT 'not_fulfilled'
 CHECK(fulfilment IN ('not_fulfilled','cancelled')));
CREATE TABLE IF NOT EXISTS password_resets(
 token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS attempts(
 bucket TEXT PRIMARY KEY, count INTEGER NOT NULL, expires INTEGER NOT NULL);
"""

class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript(SCHEMA)
            db.execute("PRAGMA journal_mode=WAL")
            for key, value in DEFAULTS.items():
                db.execute("INSERT OR IGNORE INTO config VALUES(?,?)", (key, json_dump(value)))
            db.execute("INSERT OR IGNORE INTO config VALUES('homepage_draft',?)",
                       (json_dump(DEFAULTS["homepage"]),))
        from app.payments import Payments
        self.payments = Payments(self)

    @contextlib.contextmanager
    def db(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def row(db, query, params=()):
        row = db.execute(query, params).fetchone()
        return dict(row) if row else None

    @staticmethod
    def rows(db, query, params=()):
        return [dict(row) for row in db.execute(query, params)]

    def throttle(self, bucket, limit=12, window=900):
        now = int(time.time())
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM attempts WHERE expires<=?", (now,))
            row = self.row(db,"SELECT * FROM attempts WHERE bucket=?", (bucket,))
            if row and row["count"] >= limit:
                raise APIError(429,"Too many attempts; try again later")
            db.execute("""INSERT INTO attempts VALUES(?,1,?)
                          ON CONFLICT(bucket) DO UPDATE SET count=count+1""",
                       (bucket,now+window))

    def create_user(self, data, role="customer"):
        name, addr = text(data.get("name"),120), email(data.get("email"))
        hashed = password_hash(data.get("password"))
        try:
            with self.db() as db:
                uid = db.execute("INSERT INTO users(email,name,password,role) VALUES(?,?,?,?)",
                                 (addr,name,hashed,role)).lastrowid
                return self.public_user(self.row(db,"SELECT * FROM users WHERE id=?", (uid,)))
        except sqlite3.IntegrityError:
            raise APIError(409,"Account already exists")

    @staticmethod
    def public_user(user):
        return {k: user[k] for k in ("id","name","email","role")} | {"address":json_load(user["address"])}

    def login(self, data):
        addr = email(data.get("email"))
        with self.db() as db:
            user = self.row(db,"SELECT * FROM users WHERE email=?", (addr,))
            # Always perform a password verification even when the account is absent.
            encoded = user["password"] if user else "0"*32 + ":" + "0"*64
            valid = verify_password(data.get("password"),encoded)
            require(user and valid,"Invalid email or password",401)
            token = secrets.token_urlsafe(32)
            now = int(time.time())
            db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
            db.execute("INSERT INTO sessions VALUES(?,?,?)",
                       (hashlib.sha256(token.encode()).hexdigest(),user["id"],now+43200))
            return self.public_user(user), token

    def user(self, token):
        if not token:
            return None
        with self.db() as db:
            row = self.row(db,"""SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id
                                 WHERE s.token=? AND s.expires>?""",
                           (hashlib.sha256(token.encode()).hexdigest(),int(time.time())))
            return self.public_user(row) if row else None

    def logout(self, token):
        if token:
            with self.db() as db:
                db.execute("DELETE FROM sessions WHERE token=?",(hashlib.sha256(token.encode()).hexdigest(),))

    def request_reset(self, address):
        address=email(address)
        with self.db() as db:
            user=self.row(db,"SELECT id,email FROM users WHERE email=?",(address,))
            if not user:
                return None
            now=int(time.time())
            token=secrets.token_urlsafe(32)
            db.execute("DELETE FROM password_resets WHERE expires<=? OR user_id=?",(now,user["id"]))
            db.execute("INSERT INTO password_resets VALUES(?,?,?)",
                       (hashlib.sha256(token.encode()).hexdigest(),user["id"],now+1800))
            return {"email":user["email"],"token":token}

    def reset_password(self,data):
        token=text(data.get("token"),200)
        hashed=password_hash(data.get("password"))
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=self.row(db,"SELECT user_id FROM password_resets WHERE token=? AND expires>?",
                         (hashlib.sha256(token.encode()).hexdigest(),int(time.time())))
            require(row,"Reset link is invalid or expired")
            db.execute("UPDATE users SET password=? WHERE id=?",(hashed,row["user_id"]))
            db.execute("DELETE FROM password_resets WHERE user_id=?",(row["user_id"],))
            db.execute("DELETE FROM sessions WHERE user_id=?",(row["user_id"],))

    def customers(self):
        with self.db() as db:
            return self.rows(db,"""SELECT u.id,u.name,u.email,count(o.id) AS orders
                 FROM users u LEFT JOIN orders o ON o.user_id=u.id
                 WHERE u.role='customer' GROUP BY u.id ORDER BY u.name""")

    def update_account(self, user, data):
        name = text(data.get("name"),120)
        address = data.get("address",{})
        require(isinstance(address,dict),"Invalid address")
        address = {k:text(address.get(k,""),200,False) for k in ("phone","address","city","postcode")}
        with self.db() as db:
            db.execute("UPDATE users SET name=?,address=? WHERE id=?",(name,json_dump(address),user["id"]))
            return self.public_user(self.row(db,"SELECT * FROM users WHERE id=?",(user["id"],)))

    def config(self, db, key):
        return json_load(self.row(db,"SELECT value FROM config WHERE key=?",(key,))["value"])

    def catalog(self, admin=False):
        with self.db() as db:
            products = self.rows(db,"SELECT * FROM products" + ("" if admin else " WHERE published=1") + " ORDER BY name")
            for p in products:
                p["specs"] = json_load(p["specs"])
                p["image_ids"] = [r["media_id"] for r in self.rows(db,"SELECT media_id FROM product_images WHERE product_id=? ORDER BY position",(p["id"],))]
                if not p["image_ids"] and p["image_id"]:
                    p["image_ids"]=[p["image_id"]]
                p["variants"]=self.rows(db,"SELECT * FROM product_variants WHERE product_id=? ORDER BY id",(p["id"],))
                p["available_stock"]=sum(v["stock"] for v in p["variants"]) if p["variants"] else p["stock"]
                p["display_price"]=min(v["price"] for v in p["variants"]) if p["variants"] else p["price"]
            result = {"products":products,"categories":self.rows(db,"SELECT * FROM categories ORDER BY name")}
            for key in ("settings","homepage","navigation","support"):
                result[key] = self.config(db,key)
            if admin:
                result["homepage_draft"] = self.config(db,"homepage_draft")
                result["media"] = self.rows(db,"SELECT id,name,mime,length(data) AS size FROM media ORDER BY id DESC")
            return result

    def save_category(self, data, cid=None):
        name = text(data.get("name"),120)
        parent = data.get("parent_id")
        if parent is not None:
            parent = integer(parent,1)
        try:
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                if cid is None:
                    cid = db.execute("INSERT INTO categories(name,parent_id) VALUES(?,?)",(name,parent)).lastrowid
                else:
                    require(self.row(db,"SELECT id FROM categories WHERE id=?",(cid,)),"Category not found",404)
                    if parent is not None:
                        descendants=self.rows(db,"""WITH RECURSIVE tree(id) AS (
                           SELECT ? UNION SELECT c.id FROM categories c JOIN tree t ON c.parent_id=t.id)
                           SELECT id FROM tree""",(cid,))
                        require(parent not in {r["id"] for r in descendants},"Category cannot be its own ancestor")
                    db.execute("UPDATE categories SET name=?,parent_id=? WHERE id=?",(name,parent,cid))
                return {"id":cid,"name":name,"parent_id":parent}
        except sqlite3.IntegrityError:
            raise APIError(409,"Duplicate category or invalid parent")

    def delete_category(self, cid):
        try:
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                require(db.execute("DELETE FROM categories WHERE id=?",(cid,)).rowcount,
                        "Category not found",404)
                nav=[i for i in self.config(db,"navigation") if i!=cid]
                db.execute("UPDATE config SET value=? WHERE key='navigation'",(json_dump(nav),))
        except sqlite3.IntegrityError:
            raise APIError(409,"Category is in use")

    def save_product(self, data, pid=None):
        sku, name = text(data.get("sku"),80), text(data.get("name"),200)
        cat = integer(data.get("category_id"),1)
        price, stock = integer(data.get("price")), integer(data.get("stock"),0,1000000)
        old = data.get("old_price")
        if old is not None:
            old = integer(old)
            require(old >= price,"Regular price must not be below sale price")
        threshold = integer(data.get("threshold",5),0,1000000)
        published = integer(data.get("published",0),0,1)
        description = text(data.get("description",""),20000,False)
        specs = data.get("specs",{})
        require(isinstance(specs,dict) and len(specs)<=30,"Invalid specifications")
        specs = {text(k,80):text(v,500,False) for k,v in specs.items()}
        image, manual = data.get("image_id"),data.get("manual_id")
        images=data.get("image_ids",[])
        require(isinstance(images,list) and len(images)<=12,"Choose up to 12 product images")
        images=[integer(i,1) for i in images]
        if image is not None:
            image=integer(image,1)
            images=[image]+[i for i in images if i!=image]
        require(len(images)<=12 and len(set(images))==len(images),"Duplicate or too many images")
        image=images[0] if images else None
        variants=data.get("variants",[])
        require(isinstance(variants,list) and len(variants)<=100,"Invalid variants")
        cleaned=[]
        for v in variants:
            require(isinstance(v,dict),"Invalid variant")
            cleaned.append((text(v.get("sku"),80),text(v.get("label"),200),integer(v.get("price")),integer(v.get("stock"),0,1000000)))
        codes=[sku.casefold()]+[v[0].casefold() for v in cleaned]
        require(len(set(codes))==len(codes),"Product and variant SKUs must be unique")
        values=(sku,name,cat,price,old,stock,threshold,published,description,json_dump(specs),image,manual)
        try:
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                for code in codes:
                    existing=self.row(db,"SELECT id FROM products WHERE sku=? COLLATE NOCASE",(code,))
                    require(not existing or existing["id"]==pid,"SKU already in use",409)
                    existing=self.row(db,"SELECT product_id FROM product_variants WHERE sku=? COLLATE NOCASE",(code,))
                    require(not existing or existing["product_id"]==pid,"SKU already in use",409)
                for mid, prefix in [(i,"image/") for i in images]+[(manual,"application/pdf")]:
                    if mid is not None:
                        mid=integer(mid,1)
                        media=self.row(db,"SELECT mime FROM media WHERE id=?",(mid,))
                        require(media and media["mime"].startswith(prefix),"Invalid media selection")
                if pid is None:
                    pid=db.execute("""INSERT INTO products(sku,name,category_id,price,old_price,stock,threshold,
                                      published,description,specs,image_id,manual_id)
                                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",values).lastrowid
                else:
                    require(db.execute("""UPDATE products SET sku=?,name=?,category_id=?,price=?,old_price=?,
                         stock=?,threshold=?,published=?,description=?,specs=?,image_id=?,manual_id=? WHERE id=?""",
                         values+(pid,)).rowcount,"Product not found",404)
                db.execute("DELETE FROM product_images WHERE product_id=?",(pid,))
                db.executemany("INSERT INTO product_images VALUES(?,?,?)",[(pid,i,n) for n,i in enumerate(images)])
                existing=self.rows(db,"SELECT id,sku FROM product_variants WHERE product_id=?",(pid,))
                remaining={v[0].casefold() for v in cleaned}
                for v in existing:
                    if v["sku"].casefold() not in remaining:
                        db.execute("DELETE FROM product_variants WHERE id=?",(v["id"],))
                for v in cleaned:
                    db.execute("""INSERT INTO product_variants(product_id,sku,label,price,stock) VALUES(?,?,?,?,?)
                        ON CONFLICT(sku) DO UPDATE SET label=excluded.label,price=excluded.price,stock=excluded.stock""",(pid,*v))
                return {"id":pid}
        except sqlite3.IntegrityError:
            raise APIError(409,"Duplicate SKU or invalid category/media")

    def delete_product(self,pid):
        with self.db() as db:
            require(db.execute("DELETE FROM products WHERE id=?",(pid,)).rowcount,"Product not found",404)

    def upload(self,data):
        name=text(data.get("name"),200)
        encoded=data.get("data")
        require(isinstance(encoded,str) and len(encoded)<=7000000,"File too large")
        try:
            raw=base64.b64decode(encoded,validate=True)
        except (ValueError,binascii.Error):
            raise APIError(400,"Invalid file encoding")
        require(0<len(raw)<=5*1024*1024,"File must be under 5 MiB")
        mime = ("image/png" if raw.startswith(b"\x89PNG\r\n\x1a\n") else
                "image/jpeg" if raw.startswith(b"\xff\xd8\xff") else
                "image/webp" if raw[:4]==b"RIFF" and raw[8:12]==b"WEBP" else
                "application/pdf" if raw.startswith(b"%PDF-") else None)
        require(mime,"Only PNG, JPEG, WebP and PDF are accepted")
        with self.db() as db:
            mid=db.execute("INSERT INTO media(name,mime,data) VALUES(?,?,?)",(name,mime,raw)).lastrowid
            return {"id":mid,"name":name,"mime":mime}

    def media(self,mid,admin=False):
        with self.db() as db:
            if not admin:
                referenced=self.row(db,"""SELECT p.id FROM products p WHERE p.published=1 AND
                    (p.image_id=? OR p.manual_id=? OR EXISTS(SELECT 1 FROM product_images i WHERE i.product_id=p.id AND i.media_id=?))""",(mid,mid,mid))
                require(referenced or self.config(db,"homepage").get("image")==mid,"File not found",404)
            result=self.row(db,"SELECT * FROM media WHERE id=?",(mid,))
            require(result,"File not found",404)
            return result

    def save_config(self,key,data):
        require(isinstance(data,dict),"Invalid configuration")
        with self.db() as db:
            if key in ("homepage","homepage_draft"):
                value={k:text(data.get(k),2000 if k=="copy" else 160) for k in ("title","copy","button")}
                mid=data.get("image")
                if mid is not None:
                    media=self.row(db,"SELECT mime FROM media WHERE id=?",(integer(mid,1),))
                    require(media and media["mime"].startswith("image/"),"Invalid homepage image")
                value["image"]=mid
            elif key=="settings":
                value={k:text(data.get(k,""),500,k=="company") for k in ("company","phone","email","address")}
                if value["email"]:
                    value["email"]=email(value["email"])
                value.update(currency="GBP",tax=integer(data.get("tax"),0,100),
                             standard=integer(data.get("standard")),express=integer(data.get("express")))
            elif key=="navigation":
                ids=data.get("categories")
                require(isinstance(ids,list) and len(ids)<=200,"Invalid navigation")
                value=[integer(i,1) for i in ids]
                require(len(set(value))==len(value),"Duplicate navigation category")
                for i in value:
                    require(self.row(db,"SELECT id FROM categories WHERE id=?",(i,)),"Unknown category")
            elif key=="support":
                value={text(k,100):text(v,20000,False) for k,v in data.items()}
                require(len(value)<=30,"Too many support pages")
            else:
                raise APIError(404,"Unknown configuration")
            db.execute("UPDATE config SET value=? WHERE key=?",(json_dump(value),key))
            if key=="homepage":
                db.execute("UPDATE config SET value=? WHERE key='homepage_draft'",(json_dump(value),))
            return value

    def quote(self,db,cart,method):
        require(isinstance(cart,list) and 0<len(cart)<=100,"Basket is empty or invalid")
        require(method in ("standard","express"),"Invalid delivery method")
        seen=set()
        items=[]
        subtotal=0
        for line in cart:
            require(isinstance(line,dict),"Invalid basket item")
            pid, qty=integer(line.get("id"),1),integer(line.get("qty"),1,10000)
            vid=line.get("variant_id")
            if vid is not None:
                vid=integer(vid,1)
            require((pid,vid) not in seen,"Duplicate basket item")
            seen.add((pid,vid))
            p=self.row(db,"SELECT * FROM products WHERE id=? AND published=1",(pid,))
            require(p,"Product unavailable",409)
            variants=self.rows(db,"SELECT * FROM product_variants WHERE product_id=?",(pid,))
            v=next((x for x in variants if x["id"]==vid),None)
            require((not variants and vid is None) or v,"Choose an available product variant",409)
            item=v or p
            require(item["stock"]>=qty,"Product unavailable or insufficient stock",409)
            amount=item["price"]*qty
            items.append({"id":pid,"variant_id":vid,"sku":item["sku"],"name":p["name"]+(" — "+v["label"] if v else ""),"qty":qty,
                          "price":item["price"],"total":amount})
            subtotal+=amount
        settings=self.config(db,"settings")
        shipping=settings[method]
        return {"items":items,"subtotal":subtotal,"shipping":shipping,"total":subtotal+shipping}

    def quote_public(self,data):
        with self.db() as db:
            return self.quote(db,data.get("cart"),data.get("method","standard"))

    def create_order(self,user,data):
        delivery=data.get("delivery")
        require(isinstance(delivery,dict),"Delivery details required")
        delivery={k:text(delivery.get(k),200) for k in ("name","phone","address","city","postcode")}
        delivery["email"]=user["email"]
        method=data.get("method","standard")
        delivery["method"]=method
        key = data.get("idempotency_key")
        if key is not None:
            require(isinstance(key,str) and re.fullmatch(r"[A-Za-z0-9_-]{16,120}",key),"Invalid order idempotency key")
        digest=hashlib.sha256(json.dumps({"cart":data.get("cart"),"delivery":delivery},sort_keys=True,separators=(",",":")).encode()).hexdigest()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if key:
                prior=self.row(db,"SELECT * FROM order_requests WHERE user_id=? AND idem_key=?",(user["id"],key))
                if prior:
                    require(prior["digest"]==digest,"Idempotency key reused with different order details",409)
                    order=self.row(db,"SELECT * FROM orders WHERE id=?",(prior["order_id"],))
                    order["items"],order["delivery"]=json_load(order["items"]),json_load(order["delivery"])
                    return order
            quote=self.quote(db,data.get("cart"),method)
            oid=db.execute("""INSERT INTO orders(user_id,items,delivery,subtotal,shipping,total)
                              VALUES(?,?,?,?,?,?)""",
                           (user["id"],json_dump(quote["items"]),json_dump(delivery),
                            quote["subtotal"],quote["shipping"],quote["total"])).lastrowid
            if key:
                db.execute("INSERT INTO order_requests VALUES(?,?,?,?)",(user["id"],key,digest,oid))
            return {"id":oid,**quote,"payment":"pending","payment_state":"unpaid","fulfilment":"not_fulfilled"}

    def orders(self,user,admin=False):
        with self.db() as db:
            result=self.rows(db,"SELECT * FROM orders"+("" if admin else " WHERE user_id=?")+" ORDER BY id DESC",
                             () if admin else (user["id"],))
            for row in result:
                row["items"],row["delivery"]=json_load(row["items"]),json_load(row["delivery"])
                session=self.row(db,"SELECT id FROM payment_sessions WHERE order_id=? ORDER BY created DESC,rowid DESC LIMIT 1",(row["id"],))
                row["payment_session_id"]=session["id"] if session else None
            return result

    def cancel_order(self,oid):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            require(db.execute("UPDATE orders SET fulfilment='cancelled' WHERE id=? AND fulfilment='not_fulfilled'",
                               (oid,)).rowcount,"Order not found or already cancelled",404)

            db.execute("UPDATE payment_sessions SET status='cancelled',updated=? WHERE order_id=? AND status IN ('creating','pending')",(int(time.time()),oid))
            db.execute("UPDATE orders SET payment_state=CASE WHEN payment_state='test_pending' THEN 'test_cancelled' ELSE payment_state END WHERE id=?",(oid,))

    def edit_media(self,mid,data=None):
        with self.db() as db:
            require(self.row(db,"SELECT id FROM media WHERE id=?",(mid,)),"Media not found",404)
            if data is not None:
                db.execute("UPDATE media SET name=? WHERE id=?",(text(data.get("name"),200),mid))
                return {"ok":True}
            for key in ("homepage","homepage_draft"):
                require(self.config(db,key).get("image")!=mid,"Remove this media from homepage content first",409)
            try:
                db.execute("DELETE FROM media WHERE id=?",(mid,))
            except sqlite3.IntegrityError:
                raise APIError(409,"Media is referenced by a product; remove the reference first")
            return {"ok":True}
