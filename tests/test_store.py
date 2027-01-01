import json, tempfile, unittest, uuid
from pathlib import Path
from store import Store, now, minutes

class StoreTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.config=json.loads((Path(__file__).resolve().parents[1]/"cafe.json").read_text())
        self.db=Store(Path(self.temp.name)/"db.sqlite3")
        self.db.init(self.config)
        self.owner=str(uuid.uuid4())
    def tearDown(self): self.temp.cleanup()
    def submit(self,cart=None,tid="T01",oid=None,service="Dine-in",book=True):
        if service=="Dine-in" and book: self.db.book(tid,self.owner)
        return self.db.submit(tid,cart or {"V2001":2},"",now(),oid or str(uuid.uuid4()),service,self.owner)
    def test_simultaneous_map_taps(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        gate=Barrier(2)
        def tap(owner):
            gate.wait()
            try:
                return self.db.book("T17",owner)["hold_owner"]
            except ValueError:
                return None
        with ThreadPoolExecutor(2) as pool:
            winners=list(filter(None,pool.map(tap,[str(uuid.uuid4()),str(uuid.uuid4())])))
        self.assertEqual(winners,[self.db.tables()[-1]["hold_owner"]])
        self.db.release(winners[0])
        self.assertEqual(self.db.tables()[-1]["status"],"Available")

    def test_initial_config(self):
        self.assertEqual(len(self.db.tables()),17)
        self.assertEqual(len(self.db.menu_items()),134)
        self.assertEqual(len(self.db.orders()),0)
    def test_booking_collision_release(self):
        self.db.book("T01",self.owner,2)
        other=str(uuid.uuid4())
        self.assertEqual(self.db.tables()[0]["status"],"Reserved")
        with self.assertRaises(ValueError): self.db.book("T01",other)
        self.db.release(other)
        self.assertEqual(self.db.tables()[0]["status"],"Reserved")
        self.db.release(self.owner)
        self.db.book("T01",other)
        self.assertEqual(self.db.tables()[0]["hold_owner"],other)
    def test_booking_capacity_and_expiry(self):
        with self.assertRaises(ValueError): self.db.book("T01",self.owner,3)
        self.db.book("T01",self.owner)
        with self.db.conn(True) as conn:
            self.db.execute(conn,"UPDATE cafe_tables SET hold_until=? WHERE id=?",("2000-01-01T00:00:00+00:00","T01"))
        self.assertEqual(self.db.tables()[0]["status"],"Available")
        with self.assertRaises(ValueError): self.submit(book=False)
    def test_booking_change_and_staff_override(self):
        self.db.book("T01",self.owner)
        self.db.book("T02",self.owner)
        self.assertEqual(self.db.tables()[0]["status"],"Available")
        self.db.set_table("T02","Cleaning")
        self.assertIsNone(self.db.tables()[1]["hold_owner"])
        with self.assertRaises(ValueError): self.submit(tid="T02",book=False)
        self.db.init(self.config)
        self.assertEqual(self.db.tables()[1]["status"],"Cleaning")
    def test_order_idempotence(self):
        oid=str(uuid.uuid4())
        a=self.submit(oid=oid); b=self.submit(oid=oid,book=False)
        self.assertEqual(a["id"],b["id"])
        self.assertEqual(len(self.db.orders()),1)
        self.assertEqual(a["total_cents"],3000)
        self.assertEqual(self.db.tables()[0]["status"],"Occupied")
        self.assertIsNone(a["paid_at"])
    def test_validation(self):
        with self.assertRaises(ValueError): self.submit(book=False)
        self.db.book("T01",self.owner)
        with self.assertRaises(ValueError): self.submit({"V2001":21},book=False)
        self.db.set_menu_availability("V2002",False)
        with self.assertRaises(ValueError): self.submit({"V2002":1},book=False)
        # Wrong browser cannot use another visitor's booking.
        with self.assertRaises(ValueError): self.db.submit("T01",{"V2001":1},"",now(),str(uuid.uuid4()),"Dine-in",str(uuid.uuid4()))
    def test_payment_gate_and_service(self):
        oid=self.submit()["id"]
        with self.assertRaises(ValueError): self.db.advance(oid,"Accepted")
        self.db.confirm_payment(oid)
        paid=self.db.get_order(oid)["paid_at"]
        self.db.confirm_payment(oid)
        self.assertEqual(self.db.get_order(oid)["paid_at"],paid)
        self.db.advance(oid,"Accepted")
        self.db.advance(oid,"Preparing")
        self.db.first_drink(oid)
        self.db.advance(oid,"Ready")
        self.db.advance(oid,"Served")
        o=self.db.get_order(oid)
        self.assertEqual(o["status"],"Served")
        self.assertTrue(o["first_drink_at"])
        self.assertIsNotNone(minutes(o["accepted_at"],o["first_drink_at"]))
        self.assertEqual(self.db.orders(active_only=True),[])
        self.assertEqual(self.db.tables()[0]["status"],"Occupied")
    def test_takeaway_no_table(self):
        o=self.submit(service="Takeaway")
        self.assertIsNone(o["table_id"])
        self.assertEqual(o["service_type"],"Takeaway")
        self.assertTrue(all(t["status"]=="Available" for t in self.db.tables()))
        self.db.confirm_payment(o["id"])
        for phase in ("Accepted","Preparing","Ready","Served"): self.db.advance(o["id"],phase)
        self.assertEqual(self.db.get_order(o["id"])["status"],"Served")
    def test_first_drink_food_only(self):
        item=next(m["id"] for m in self.config["menu"] if m["category"]=="Food")
        oid=self.submit({item:1},service="Takeaway")["id"]
        self.db.confirm_payment(oid);self.db.advance(oid,"Accepted")
        with self.assertRaises(ValueError): self.db.first_drink(oid)
    def test_menu_options_and_new_prices(self):
        items=self.db.menu_items()
        def find(name): return next(m for m in items if m["name"]==name)
        chicken=find("Grilled Chicken Chop · Brown sauce")
        pool=find("Kacang Pool · Set")
        latte=find("Flavoured Latte · Hot / Pandan")
        self.assertEqual(chicken["price_cents"],2090)
        self.assertEqual(find("Laksa Johor")["price_cents"],1300)
        self.assertEqual(find("Buttercream Matcha · Cold")["price_cents"],1600)
        self.assertEqual(self.submit({chicken["id"]:1,pool["id"]:1,latte["id"]:1},service="Takeaway")["total_cents"],4440)
        self.assertFalse(any("Kinder Bueno" in m["name"] for m in items))
    def test_cancelled(self):
        oid=self.submit(service="Takeaway")["id"]
        self.db.advance(oid,"Cancelled")
        self.assertEqual(self.db.get_order(oid)["status"],"Cancelled")
        with self.assertRaises(ValueError): self.db.confirm_payment(oid)
    def test_shared_store(self):
        other=Store(self.db.path)
        self.db.book("T02",self.owner)
        self.assertEqual(other.tables()[1]["status"],"Reserved")
        with self.assertRaises(ValueError): other.book("T02",str(uuid.uuid4()))

if __name__=="__main__": unittest.main()
