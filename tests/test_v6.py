import json,os,tempfile,uuid,unittest,io
from datetime import datetime,timedelta
from pathlib import Path
from store import Store,now
from openpyxl import load_workbook
import icc
ROOT=Path(__file__).resolve().parents[1]
class V6(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.cfg=json.loads((ROOT/'cafe.json').read_text())
        self.db=Store(Path(self.tmp.name)/'demo.db')
        self.db.init(self.cfg)
    def tearDown(self):self.tmp.cleanup()
    def test_queue(self):
        q=self.db
        for row in q.tables():q.set_table(row['id'],'Occupied')
        a,b,c=[str(uuid.uuid4()) for _ in range(3)]
        for owner,size in [(a,6),(b,2),(c,2)]:q.join(owner,size)
        q.join(b,2)
        self.assertEqual(len(q.waiting()),3)
        q.set_table('T01','Available')
        self.assertEqual(q.tables()[0]['hold_owner'],b)
        q.set_table('T03','Available')
        self.assertEqual(q.tables()[2]['hold_owner'],a)
        q.release(c)
        self.assertFalse(q.waiting())
    def test_expired(self):
        q=self.db
        for row in q.tables():q.set_table(row['id'],'Occupied')
        q.join(str(uuid.uuid4()),4)
        with q.conn(True) as con:q.execute(con,"UPDATE nova_queue SET expires='2000'")
        q.set_table('T04','Available')
        self.assertEqual(q.tables()[3]['status'],'Available')
        self.assertFalse(q.waiting())
    def test_mixed(self):
        q=self.db
        meal=next(m['id'] for m in self.cfg['menu'] if m['category']=='Food')
        oid=str(uuid.uuid4())
        q.submit(None,{meal:1,'V2001':1},'Less ice',now(),oid,'Takeaway')
        q.confirm_payment(oid);q.advance(oid,'Accepted')
        q.finish_station(oid,'Drinks');q.finish_station(oid,'Drinks')
        self.assertEqual(q.get_order(oid)['status'],'Preparing')
        self.assertIn((oid,'Drinks'),q.finished())
        q.finish_station(oid,'Food')
        self.assertEqual(q.get_order(oid)['status'],'Ready')
        with self.assertRaises(ValueError):q.rate(oid,5,4,5,'')
        q.advance(oid,'Served')
        q.rate(oid,5,4,5,'Nice')
        q.init(self.cfg)
        q.rate(oid,2,2,2,'Second')
        d=datetime.now().date()
        reviews=q.reviews(d-timedelta(days=2),d+timedelta(days=2))
        self.assertEqual(len(reviews),1)
        self.assertEqual(reviews[0]['rating'],5)
    def test_field(self):
        path=ROOT/'NOVA_Field_Sheet.xlsx'
        self.assertIsNone(icc.analyze(path)[1][1])
        wb=load_workbook(path)
        for j,phase in enumerate(['Baseline','Pilot']):
            t=datetime(2027,1,1,12)
            for k,val in enumerate([phase,'W1','A','Ordered','QR' if j else 'Counter',t,t+timedelta(minutes=1),t+timedelta(minutes=8-j*2)]):
                wb['Order Log'].cell(5+j,k+1).value=val
            for k,val in enumerate([phase,'W1',t,t+timedelta(hours=1),1,1,10,2,8]):
                wb['Window Log'].cell(5+j,k+1).value=val
        buf=io.BytesIO();wb.save(buf);buf.seek(0)
        rows=icc.analyze(buf)
        self.assertEqual(rows[1][1:],[8,6,None,6])
        self.assertEqual(rows[8][1],20)
        self.assertTrue(icc.pdf(rows).startswith(b'%PDF'))
    def test_images(self):
        self.assertEqual({m['photo'] for m in self.cfg['menu']},set(range(74)))
        self.assertEqual(len(list((ROOT/'assets/dishes').glob('*.webp'))),7)
    def test_batch(self):
        q=self.db
        ids=[str(uuid.uuid4()) for i in range(3)]
        for oid in ids:q.submit(None,{'V2001':1},'',now(),oid,'Takeaway')
        self.assertEqual([r['id'] for r in q.order_batch(ids[::-1])],ids[::-1])
        self.assertEqual(q.order_batch([]),[])
    def test_live_views(self):
        q=self.db
        oid=str(uuid.uuid4())
        q.submit(None,{'V2001':1},'',now(),oid,'Takeaway')
        self.assertEqual(len(q.staff_snapshot()[0]),1)
        q.confirm_payment(oid);q.advance(oid,'Accepted')
        self.assertEqual(q.kitchen_snapshot()[0][0]['id'],oid)
        q.finish_station(oid,'Drinks');q.advance(oid,'Served')
        self.assertEqual(q.staff_snapshot(),([],1))
        self.assertEqual(q.kitchen_snapshot(),([],set()))
    def test_seating_read(self):
        q=self.db
        sql=[]
        original=q.execute
        def spy(db,statement,args=()):
            sql.append(statement.strip().split()[0])
            return original(db,statement,args)
        q.execute=spy
        seats,queue=q.seating()
        self.assertEqual(len(seats),17)
        self.assertFalse(queue)
        self.assertEqual(sql,['SELECT'])
