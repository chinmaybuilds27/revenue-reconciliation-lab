import sqlite3
import tempfile
import unittest
from pathlib import Path
from reconcile import db, generate, load, run, snapshot, summarize

ASOF = "2026-10-31"

def fixture():
    ids = ["exact","partial","failed","unpaid","not_due","refund","approved","overpaid","anomaly","late","future"]
    inv=[(i,"C","2026-10-01","2026-10-15","Growth","Card",10000) for i in ids]
    inv[4]=("not_due","C","2026-10-30","2026-11-13","Growth","Card",10000)
    inv[-1]=("future","C","2026-11-01","2026-11-15","Growth","Card",10000)
    captured=[
        ("E1","exact","capture",10000),("E1","exact","capture",10000),("E2","partial","capture",5000),
        ("E3","failed","failure",0),("E4","refund","capture",10000),("E5","refund","refund",2500),
        ("E6","approved","capture",10000),("E7","approved","refund",2500),("E8","overpaid","capture",12000),
        ("E9","anomaly","refund",1000),("E10","missing","capture",3000)
    ]
    events=[(e,i,"2026-10-20","2026-10-21" if ix!=1 else "2026-10-24",k,p)
            for ix,(e,i,k,p) in enumerate(captured)]
    events.append(("E11","late","2026-10-24","2026-11-02","capture",10000))
    return {"invoices":inv,"credits":[("C1","approved","2026-10-20",2500)],"gateway":events}

class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.conn = db()

    def tearDown(self):
        self.conn.close()

    def test_classification_and_grain(self):
        load(self.conn,fixture())
        rows,orphans,replays=snapshot(self.conn,ASOF)
        actual={r["invoice_id"]:r["status"] for r in rows}
        self.assertEqual(actual,{"exact":"reconciled","partial":"partial_payment","failed":"retry_failed",
          "unpaid":"unpaid","not_due":"not_due","refund":"refund_review","approved":"reconciled",
          "overpaid":"overpayment","anomaly":"ledger_review","late":"unpaid"})
        self.assertEqual(replays,1)
        self.assertEqual([x["record_id"] for x in orphans],["E10"])
        self.assertEqual(next(x for x in rows if x["invoice_id"]=="approved")["net_cash"],7500)

    def test_cash_bridge_and_kpi(self):
        load(self.conn,fixture())
        rows,gaps,replays=snapshot(self.conn,ASOF)
        s=summarize(rows,gaps,replays,ASOF)
        self.assertEqual(s["aged_actionable"],35000)
        self.assertEqual(s["refund_review"],2500)
        self.assertEqual(s["overpayments"],2000)
        self.assertEqual(s["orphan_capture"],3000)
        self.assertEqual(s["net_billed"]-s["net_cash"],s["positive_open"]-s["overpayments"])
        self.assertEqual((s["matured_numerator"],s["matured_denominator"]),(40000,77500))

    def test_ingestion_cutoff_changes_snapshot(self):
        load(self.conn,fixture())
        a={r["invoice_id"]:r for r in snapshot(self.conn,ASOF)[0]}
        b={r["invoice_id"]:r for r in snapshot(self.conn,"2026-11-02")[0]}
        self.assertEqual((a["late"]["balance"],b["late"]["balance"]),(10000,0))

    def test_conflicting_replay_fails_closed_at_cutoff(self):
        rows=fixture()
        rows["gateway"].append(("E1","exact","2026-10-20","2026-10-23","capture",11000))
        load(self.conn,rows)
        with self.assertRaisesRegex(ValueError,"Conflicting gateway event"):
            snapshot(self.conn,ASOF)

    def test_impossible_clock_rejected(self):
        rows=fixture()
        rows["gateway"].append(("BACK","exact","2026-10-22","2026-10-01","failure",0))
        load(self.conn,rows)
        with self.assertRaisesRegex(ValueError,"Impossible date order"):
            snapshot(self.conn,ASOF)

    def test_csv_replay_and_mart(self):
        with tempfile.TemporaryDirectory() as temp:
            first=Path(temp)/"first"
            second=Path(temp)/"second"
            counts=run(120,4,ASOF,first)
            self.assertEqual(counts, run(2,5,ASOF,second,first))
            self.assertEqual(counts["invoices"],120)
            self.assertGreater((second/"index.html").stat().st_size,500)
            with sqlite3.connect(second/"audit.sqlite") as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM invoice_mart").fetchone()[0],120)
            with self.assertRaises(FileExistsError):
                run(5,4,ASOF,first)

    def test_seeded_determinism(self):
        self.assertEqual(generate(40,17),generate(40,17))
        self.assertNotEqual(generate(40,17),generate(40,18))

if __name__=="__main__":
    unittest.main()
