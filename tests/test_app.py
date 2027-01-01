"""Streamlit UI integration with isolated SQLite test data."""
import os,tempfile,unittest
from pathlib import Path
from streamlit.testing.v1 import AppTest

class AppFlowTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.saved={k:os.environ.get(k) for k in ("DB_PATH","STAFF_PASSWORD","DATABASE_URL","DEMO_MODE")}
        os.environ.update(DB_PATH=str(Path(self.temp.name)/"test.sqlite3"),STAFF_PASSWORD="local-test-only",DATABASE_URL="",DEMO_MODE="true")
    def tearDown(self):
        for k,v in self.saved.items():
            if v is None: os.environ.pop(k,None)
            else: os.environ[k]=v
        self.temp.cleanup()
    def client(self,staff=False,table=None):
        t=AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"),default_timeout=45)
        if staff: t.query_params["view"]="staff"
        if table: t.query_params["table"]=table
        t.run();self.assert_ok(t);return t
    def assert_ok(self,t): self.assertEqual(len(t.exception),0,str(t.exception))
    def login(self):
        s=self.client(True)
        s.text_input[0].set_value("local-test-only")
        s.button[0].click().run()
        self.assert_ok(s); return s
    def click(self,t,label):
        next(b for b in t.button if b.label==label).click().run()
        self.assert_ok(t)
    def checkout(self,c,dine):
        c.button(key="choose_dine" if dine else "choose_takeaway").click().run();self.assert_ok(c)
        if dine:
            self.assertFalse(any(w.label=="Choose your table" for w in c.selectbox))
            self.assertFalse(any(w.label=="Party size" for w in c.number_input))
            c.button(key="select_table_T01").click().run()
            c.button(key="confirm_T01").click().run();self.assert_ok(c)
            self.assertEqual(c.session_state["customer_nav"],"Menu")
        c.selectbox(key="choose_V2001").select("Hot · RM 15.00").run()
        c.button(key="add_V2002").click().run()
        c.button(key="review_bottom").click().run()
        self.assert_ok(c)
        self.assertTrue(any("Buttercream Latte · Hot" in m.value for m in c.markdown))
        c.button(key="checkout").click().run();self.assert_ok(c)
        self.assertTrue(any("Awaiting counter payment" in m.value for m in c.warning))
    def test_dinein_flow(self):
        c=self.client(table="T01")
        self.checkout(c,True)
        s=self.login()
        accepted=next(b for b in s.button if b.label=="Accepted")
        self.assertTrue(accepted.disabled)
        self.click(s,"Confirm counter payment")
        for label in ("Accepted","Preparing","First drink served","Ready"):
            self.click(s,label)
        c.run();self.assert_ok(c)
        self.assertTrue(any("Ready to serve" in m.value for m in c.success))
        self.click(s,"Served")
        c.run();self.assertTrue(any("Order served" in m.value for m in c.success))
        next(r for r in s.radio if r.label=="Staff navigation").set_value("ICC analytics").run()
        self.assert_ok(s);self.assertEqual(s.metric[0].value,"1")
        next(r for r in s.radio if r.label=="Staff navigation").set_value("QR studio").run()
        s.text_input[0].set_value("https://example.streamlit.app").run()
        s.selectbox(key="qr_table").select("Table 01").run()
        self.assert_ok(s)
        self.assertTrue(any("table=T01" in c.value for c in s.code))
    def test_takeaway_flow(self):
        c=self.client()
        self.checkout(c,False)
        s=self.login()
        for label in ("Confirm counter payment","Accepted","Preparing","Ready"):
            self.click(s,label)
        c.run();self.assert_ok(c)
        self.assertTrue(any("Ready for pickup" in m.value for m in c.success))
        self.click(s,"Collected")
        c.run();self.assert_ok(c)
        self.assertTrue(any("Order collected" in m.value for m in c.success))
    def test_table_cards_only_available(self):
        import json
        from store import Store
        db=Store(os.environ["DB_PATH"])
        config=json.loads((Path(__file__).resolve().parents[1]/"cafe.json").read_text())
        db.init(config)
        db.set_table("T01","Occupied")
        db.set_table("T02","Cleaning")
        db.set_table("T03","Reserved")
        c=self.client(table="T01")
        c.button(key="choose_dine").click().run()
        self.assert_ok(c)
        for tid in ("T01","T02","T03"):
            self.assertTrue(c.button(key="select_table_"+tid).disabled)
        self.assertFalse(c.button(key="select_table_T04").disabled)
        c.button(key="select_table_T04").click().run()
        c.button(key="confirm_T04").click().run()
        self.assert_ok(c)
        self.assertEqual(c.session_state["customer_nav"],"Menu")
        self.assertEqual(db.tables()[3]["status"],"Reserved")
    def test_tick_change_clear_and_race(self):
        a,b=self.client(),self.client()
        for c in (a,b):
            c.button(key="choose_dine").click().run()
            c.button(key="select_table_T17").click().run()
            self.assertEqual(c.session_state["customer_nav"],"Tables")
            self.assertEqual(c.session_state["pending_table"],"T17")
        a.button(key="select_table_T12").click().run()
        self.assertEqual(a.session_state["pending_table"],"T12")
        a.button(key="select_table_T12").click().run()
        self.assertIsNone(a.session_state["pending_table"])
        a.button(key="select_table_T17").click().run()
        b.button(key="confirm_T17").click().run()
        a.run()
        self.assertIsNone(a.session_state["pending_table"])
        self.assertTrue(a.button(key="select_table_T17").disabled)
        self.assertEqual(b.session_state["customer_nav"],"Menu")
        self.assert_ok(a);self.assert_ok(b)

    def test_pilot_requires_shared_storage(self):
        os.environ["DEMO_MODE"]="false"
        c=self.client()
        self.assertIn("DATABASE_URL",c.error[0].value)
        self.assertFalse(c.button)

    def test_short_password_disabled(self):
        os.environ["STAFF_PASSWORD"]="short"
        self.assertTrue(self.client(True).warning)

    def test_no_public_staff_default(self):
        os.environ["STAFF_PASSWORD"]=""
        s=self.client(True)
        self.assertTrue(any("STAFF_PASSWORD" in w.value for w in s.warning))
if __name__=="__main__": unittest.main()
