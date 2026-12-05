"""Repeatable staging fixtures. No copied commercial claims or shared passwords."""
import base64
import struct
import zlib
from app.store import json_dump


def demo_png(kind, colour):
    width, height = 480, 300
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            pixel = (240, 242, 246)
            if 75 < x < 405 and 65 < y < 235:
                pixel = (28, 32, 40)
            if kind == "camera" and (x-240)**2 + (y-150)**2 < 65**2:
                pixel = colour if (x-240)**2 + (y-150)**2 > 45**2 else (35, 60, 80)
            if kind == "sensors" and any((x-c)**2+(y-150)**2 < 30**2 for c in (120,200,280,360)):
                pixel = colour
            if kind == "display" and 100 < x < 380 and 85 < y < 215:
                pixel = colour if abs((x-240)/2) < y-85 else (35, 60, 80)
            rows.extend(pixel)
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind+data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB",width,height,8,2,0,0,0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def seed_demo(store):
    fixtures = [
        ("DEMO-CAM-01", "Sample front dash camera", "Dash cameras", "camera", 8995, 10995, 15),
        ("DEMO-CAM-02", "Sample dual dash camera", "Dash cameras", "camera", 14995, None, 8),
        ("DEMO-SENSOR-01", "Sample parking sensor kit", "Parking assistance", "sensors", 4995, None, 20),
        ("DEMO-SENSOR-02", "Sample sensor kit — out of stock", "Parking assistance", "sensors", 3995, None, 0),
        ("DEMO-MON-01", "Sample reversing monitor", "Monitors", "display", 11995, 13995, 6),
        ("DEMO-DRAFT-01", "Sample draft monitor", "Monitors", "display", 9995, None, 5),
    ]
    added = 0
    for sku, name, category, kind, price, old, stock in fixtures:
        with store.db() as db:
            if store.row(db,"SELECT id FROM products WHERE sku=?",(sku,)):
                continue
            cat = store.row(db,"SELECT id FROM categories WHERE name=?",(category,))
        cid = cat["id"] if cat else store.save_category({"name":category,"parent_id":None})["id"]
        mid = store.upload({"name":name+" (sample illustration).png",
                            "data":base64.b64encode(demo_png(kind,(255,180,40))).decode()})["id"]
        variants = []
        if sku == "DEMO-CAM-02":
            variants = [{"sku":"DEMO-DUAL-32","label":"32 GB sample","price":14995,"stock":8},
                        {"sku":"DEMO-DUAL-64","label":"64 GB sample","price":16995,"stock":4}]
        store.save_product({"sku":sku,"name":name,"category_id":cid,"price":price,"old_price":old,
                            "stock":stock,"threshold":3,"published":int(sku!="DEMO-DRAFT-01"),
                            "description":"STAGING SAMPLE — fictional product for testing only. Not a sale offer.",
                            "specs":{"Purpose":"Staging test fixture","Illustration":"Sample artwork"},
                            "image_id":mid,"manual_id":None,"variants":variants})
        added += 1
    with store.db() as db:
        # Seed navigation and sample copy only when no company content has been supplied.
        if not store.config(db,"navigation"):
            ids=[c["id"] for c in store.rows(db,"SELECT id FROM categories ORDER BY id")]
            db.execute("UPDATE config SET value=? WHERE key='navigation'",(json_dump(ids),))
        if not store.config(db,"support"):
            labels=["About us","Contact us","Returns & warranty","Delivery information","Technical support",
                    "Product manuals","Installation guides","Privacy policy","Terms and conditions"]
            content={label:"Staging sample content. No real purchases, shipping or support commitments. The company will provide approved "+label.lower()+" content before production." for label in labels}
            db.execute("UPDATE config SET value=? WHERE key='support'",(json_dump(content),))
    return f"Demo seed complete: {added} sample products added. Existing records preserved."
