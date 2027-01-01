import unittest
from datetime import date
from insights import summarize,period,report

class OwnerTest(unittest.TestCase):
    def test_week(self):
        self.assertEqual(period(date(2027,1,1),'Week'),(date(2026,12,28),date(2027,1,4)))
    def test_leap(self):
        self.assertEqual(period(date(2028,2,8),'Month'),(date(2028,2,1),date(2028,3,1)))
    def test_malaysia_and_sales(self):
        r=dict(submitted_at='2026-12-31T16:00:00+00:00',accepted_at='2026-12-31T16:03:00+00:00',service_type='Takeaway',status='Served',total_cents=1200,paid_at='2026-12-31T16:01:00+00:00',items='[{"qty":2,"name":"Coffee"}]')
        rows=[r,dict(r,status='Cancelled'),dict(r,status='Submitted',paid_at=None,accepted_at=None),dict(r,submitted_at='2027-01-01T16:00:00+00:00')]
        s=summarize(rows,date(2027,1,1),'Day')
        self.assertEqual((s['n'],s['pending'],sum(s['sales']),s['peak']),(3,1,1200,'00:00'))
        self.assertEqual(s['panels'][0][2],[('Coffee',2)])
        self.assertEqual(s['cards'][3][1],'3.0 min')
    def test_empty_pdf(self):
        for mode in ['Day','Week','Month']:
            s=summarize([],date(2027,1,1),mode)
            self.assertTrue(report(s,True).startswith(b'%PDF'))
            self.assertEqual(s['n'],0)
