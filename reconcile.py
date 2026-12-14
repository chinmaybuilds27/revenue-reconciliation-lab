"""Reproducible billing audit on synthetic, INR-only case-study data."""
from __future__ import annotations
import argparse
import csv
import html
import json
import random
import re
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_AS_OF = "2026-10-31"
QUEUE = {"partial_payment": "Billing Ops", "retry_failed": "Payments Ops",
         "unpaid": "Collections", "refund_review": "Finance Controls",
         "overpayment": "Finance Controls", "ledger_review": "Finance Controls"}
COLLECTION = {"partial_payment", "retry_failed", "unpaid"}
HEAD = {
    "invoices": ("invoice_id", "customer_id", "issued_on", "due_on", "plan", "channel", "billed"),
    "credits": ("credit_id", "invoice_id", "posted_on", "paise"),
    "gateway": ("event_id", "invoice_id", "event_on", "ingested_on", "kind", "paise"),
}
DDL = """
CREATE TABLE invoices(invoice_id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, issued_on TEXT NOT NULL,
    due_on TEXT NOT NULL, plan TEXT NOT NULL, channel TEXT NOT NULL, billed INTEGER NOT NULL CHECK(billed>0));
CREATE TABLE credits(credit_id TEXT PRIMARY KEY, invoice_id TEXT NOT NULL, posted_on TEXT NOT NULL,
    paise INTEGER NOT NULL CHECK(paise>0));
CREATE TABLE gateway(event_id TEXT NOT NULL, invoice_id TEXT NOT NULL, event_on TEXT NOT NULL,
    ingested_on TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('capture','refund','failure')),
    paise INTEGER NOT NULL CHECK((kind='failure' AND paise=0) OR (kind<>'failure' AND paise>0)));
CREATE INDEX gateway_visible ON gateway(event_id,ingested_on);
"""

def db(path=":memory:"):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn

def init(conn):
    conn.executescript(DDL)

def generate(n, seed):
    """Fixed stochastic inputs with documented edge cases; no external data."""
    if n < 1:
        raise ValueError("--invoices must be positive")
    rng = random.Random(seed)
    start = date(2026, 7, 1)
    invoices, credits, gateway = [], [], []

    def event(inv, day, kind, amount, lag=0):
        row = (f"EV{len(gateway)+1:07}", inv, str(day), str(day+timedelta(days=lag)), kind, amount)
        gateway.append(row)
        if rng.random() < .045:
            gateway.append(row[:3]+(str(day+timedelta(days=lag+2)),)+row[4:])

    for ix in range(1,n+1):
        plan = rng.choices(["Starter","Growth","Scale"],[55,35,10])[0]
        channel = rng.choices(["Card","UPI","Bank transfer"],[54,39,7])[0]
        issued = start + timedelta(days=rng.randrange(123))
        due = issued + timedelta(days=14)
        billed = {"Starter":49900,"Growth":149900,"Scale":399900}[plan]
        key = f"INV{ix:06}"
        invoices.append((key, f"ACCT{rng.randrange(1, min(n,1200)+1):05}",
                         str(issued),str(due),plan,channel,billed))
        chance = rng.random()
        paid_day = issued+timedelta(days=rng.randrange(0,24))
        if chance < (.125 if channel=="Bank transfer" else .046):
            if rng.random() < .60:
                event(key, due, "failure", 0, 1)
            if rng.random() < .25:
                event(key, due+timedelta(days=4), "capture", billed//2)
        elif chance < .991:
            event(key, paid_day, "capture", billed, rng.choice([0,0,1,2,6]))
            if rng.random() < .032:
                refund = billed//4
                refunded_on = paid_day + timedelta(days=5)
                event(key, refunded_on, "refund", refund, 1)
                if rng.random() < .68:
                    credits.append((f"CR{len(credits)+1:06}", key,
                                    str(refunded_on+timedelta(days=1)),refund))
            elif rng.random() < .008:
                event(key,paid_day+timedelta(days=1),"capture",5000)
    for ix in range(9):
        event(f"NO_LINK_{ix:02}",date(2026,10,8)+timedelta(days=ix),"capture",99000)
    return {"invoices":invoices,"credits":credits,"gateway":gateway}

def load(conn, tables):
    init(conn)
    for name, columns in HEAD.items():
        conn.executemany(f"INSERT INTO {name} VALUES({','.join('?' for _ in columns)})",tables[name])

def snapshot(conn, as_of):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",as_of) or str(date.fromisoformat(as_of)) != as_of:
        raise ValueError("cutoff must be YYYY-MM-DD")
    for table, columns in {"invoices":("issued_on","due_on"),"credits":("posted_on",),
                           "gateway":("event_on","ingested_on")}.items():
        for row in conn.execute(f"SELECT {','.join(columns)} FROM {table}"):
            for day in row:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",day) or str(date.fromisoformat(day))!=day:
                    raise ValueError(f"Bad ISO date in {table}")
    bad_clock = conn.execute("""SELECT 1 FROM gateway WHERE ingested_on < event_on
      UNION ALL SELECT 1 FROM invoices WHERE due_on < issued_on
      UNION ALL SELECT 1 FROM credits c JOIN invoices i USING(invoice_id) WHERE c.posted_on < i.issued_on
      UNION ALL SELECT 1 FROM gateway g JOIN invoices i USING(invoice_id) WHERE g.event_on < i.issued_on LIMIT 1""").fetchone()
    if bad_clock:
        raise ValueError("Impossible date order")
    conflict = conn.execute("""SELECT event_id FROM gateway WHERE event_on<=? AND ingested_on<=?
      GROUP BY event_id HAVING COUNT(DISTINCT invoice_id)>1 OR COUNT(DISTINCT event_on)>1
      OR COUNT(DISTINCT kind)>1 OR COUNT(DISTINCT paise)>1 LIMIT 1""",(as_of,as_of)).fetchone()
    if conflict:
        raise ValueError(f"Conflicting gateway event at cutoff: {conflict[0]}")
    rows = [dict(r) for r in conn.execute((ROOT/"sql/reconcile.sql").read_text(),{"as_of":as_of})]
    gaps = [dict(r) for r in conn.execute("""WITH v AS(
      SELECT *, ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingested_on,rowid) AS seq
      FROM gateway WHERE event_on<=? AND ingested_on<=?
    )
    SELECT event_id AS record_id, invoice_id, event_on AS recorded_on, kind, paise
    FROM v LEFT JOIN invoices i USING(invoice_id) WHERE seq=1 AND (i.invoice_id IS NULL OR i.issued_on>?)
    UNION ALL
    SELECT credit_id, invoice_id, posted_on, 'credit', paise
    FROM credits c LEFT JOIN invoices i USING(invoice_id)
    WHERE c.posted_on<=? AND (i.invoice_id IS NULL OR i.issued_on>?)
    ORDER BY recorded_on,record_id""",(as_of,as_of,as_of,as_of,as_of))]
    visible, distinct = conn.execute("""SELECT COUNT(*), COUNT(DISTINCT event_id)
      FROM gateway WHERE event_on<=? AND ingested_on<=?""",(as_of,as_of)).fetchone()
    return rows, gaps, visible-distinct

def money(paise):
    return f"INR {paise/100:,.2f}"

def summarize(rows,gaps,duplicates,as_of):
    total=lambda f: sum(r[f] for r in rows)
    positive=sum(max(r["balance"],0) for r in rows)
    overpaid=sum(max(-r["balance"],0) for r in rows)
    if total("net_billed")-total("net_cash") != positive-overpaid:
        raise RuntimeError("Cash bridge did not balance")
    collect=[r for r in rows if r["status"] in COLLECTION and r["days_past_due"]>7]
    segments=defaultdict(lambda: {"count":0,"paise":0})
    for r in collect:
        entry=segments[(r["plan"],r["channel"])]
        entry["count"]+=1
        entry["paise"]+=r["balance"]
    due=[r for r in rows if r["days_past_due"]>=14 and r["net_billed"]>0
         and r["status"]!="ledger_review"]
    matured_den=sum(r["net_billed"] for r in due)
    matured_num=sum(min(max(r["net_cash"],0),r["net_billed"]) for r in due)
    return dict(as_of=as_of, invoices=len(rows), gross_billed=total("billed"), credits=total("credits"),
                net_billed=total("net_billed"), net_cash=total("net_cash"), positive_open=positive,
                overpayments=overpaid, aged_actionable=sum(r["balance"] for r in collect),
                aged_invoices=len(collect), refund_review=sum(r["balance"] for r in rows if r["status"]=="refund_review"),
                orphan_events=len(gaps), orphan_capture=sum(r["paise"] for r in gaps if r["kind"]=="capture"),
                replay_rows=duplicates, matured_invoices=len(due), matured_numerator=matured_num,
                matured_denominator=matured_den, matured_rate=round(100*matured_num/matured_den,2) if matured_den else None,
                segments=[dict(plan=k[0],channel=k[1],**v) for k,v in
                          sorted(segments.items(),key=lambda x:(-x[1]["paise"],x[0]))])

def write_rows(path,rows,fields):
    with path.open("w",newline="",encoding="utf-8") as file:
        writer=csv.DictWriter(file,fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

def dashboard(s,dest):
    titles=[("Net billed",money(s["net_billed"])),("Net cash linked",money(s["net_cash"])),
            ("Aged collections queue",money(s["aged_actionable"])),
            ("Matured collection",f'{s["matured_rate"]:.2f}%' if s["matured_rate"] is not None else "N/A")]
    cards="".join(f'<article><span>{k}</span><strong>{v}</strong></article>' for k,v in titles)
    peak=max([1]+[r["paise"] for r in s["segments"]])
    chart="".join(f'<tr><td>{html.escape(r["plan"])}</td><td>{html.escape(r["channel"])}</td>'
                  f'<td class="n">{r["count"]}</td><td class="n">{money(r["paise"])}</td>'
                  f'<td><div class="bar" style="width:{round(100*r["paise"]/peak)}%"></div></td></tr>'
                  for r in s["segments"])
    get=lambda k: money(s[k])
    dest.write_text(f'''<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Revenue Reconciliation Lab</title>
<style>
body{{background:#eef3f7;color:#17324a;font:16px system-ui;margin:0}}main{{max-width:980px;margin:auto;padding:40px 20px}}
h1{{font-size:clamp(30px,6vw,50px);margin:.15em 0}}h2{{margin-top:33px}}.eyebrow{{color:#176959;font-weight:700;letter-spacing:.08em}}
p{{line-height:1.6}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px}}
article,section{{background:white;border-radius:12px;padding:17px;margin:5px 0}}strong{{display:block;font-size:1.2rem;margin-top:8px}}
table{{width:100%;border-collapse:collapse;text-align:left}}td,th{{padding:9px;border-bottom:1px solid #dce5ec}}.n{{text-align:right}}
.bar{{height:10px;background:#238673;border-radius:7px}} .scroll{{overflow-x:auto}}footer{{color:#425d71;margin-top:30px}}
</style><main><div class="eyebrow">FINANCE OPERATIONS · SYNTHETIC CASE STUDY</div>
<h1>Revenue reconciliation</h1><p>Snapshot at {s["as_of"]} UTC · {s["invoices"]:,} invoices · INR only</p>
<div class="cards">{cards}</div>
<h2>Where to start collections</h2><section class="scroll"><table><thead><tr><th>Plan</th><th>Channel</th><th class="n">Invoices</th><th class="n">Aged balance</th><th>Relative to top</th></tr></thead><tbody>{chart}</tbody></table>
<p>Only unpaid, partial, or failed-payment balances more than seven days overdue. This is an investigation queue, not recognized loss.</p></section>
<h2>Keep these out of the collection queue</h2><section><p><b>Refund review:</b> {get("refund_review")} positive balance pending review.
<b>Unmatched receipts:</b> {get("orphan_capture")} across {s["orphan_events"]} unmatched records (the case study's unmatched records are all captures).
<b>Overpayments:</b> {get("overpayments")}. Replayed gateway rows dropped: {s["replay_rows"]}.</p></section>
<footer>Matured KPI includes invoices at least 14 days past due with positive net billing and no ledger-review flag. Cash is capped at invoice value for the KPI. Chart is generated from the same mart.</footer></main></html>''',encoding="utf-8")

def read_inputs(folder):
    data={}
    for name, columns in HEAD.items():
        with (folder/(name+".csv")).open(newline="",encoding="utf-8-sig") as file:
            reader=csv.reader(file)
            if tuple(next(reader,[])) != columns:
                raise ValueError(f"Unexpected header in {name}.csv; expected {columns}")
            parsed=[]
            for line,row in enumerate(reader,2):
                if len(row)!=len(columns) or any(not v.strip() for v in row):
                    raise ValueError(f"Missing or extra field in {name}.csv line {line}")
                parsed.append((*row[:-1],int(row[-1])))
            data[name]=parsed
    return data

def run(n, seed, as_of, out, input_folder=None):
    if out.exists() and (out/"audit.sqlite").exists():
        raise FileExistsError("Output already has an audit.sqlite; choose a fresh --out folder.")
    out.mkdir(parents=True,exist_ok=True)
    data=read_inputs(input_folder) if input_folder else generate(n,seed)
    conn=db()
    load(conn,data)
    rows,gaps,duplicates=snapshot(conn,as_of)
    s=summarize(rows,gaps,duplicates,as_of)
    params={"as_of":as_of}
    conn.execute("CREATE TABLE invoice_mart AS "+(ROOT/"sql/reconcile.sql").read_text(),params)
    conn.execute("CREATE UNIQUE INDEX mart_invoice ON invoice_mart(invoice_id)")
    conn.commit()
    target=db(out/"audit.sqlite")
    conn.backup(target)
    target.close()
    conn.close()
    for name, values in data.items():
        write_rows(out/(name+".csv"),[dict(zip(HEAD[name],r)) for r in values],HEAD[name])
    queue=[dict(r,owner=QUEUE[r["status"]]) for r in rows if r["status"] in QUEUE]
    queue.sort(key=lambda r:(-int(r["days_past_due"]>7),-abs(r["balance"]),r["invoice_id"]))
    cols=(*HEAD["invoices"],"credits","captured","refunded","failed_attempts","last_capture_on",
           "days_past_due","net_billed","net_cash","balance","status","aging_bucket")
    write_rows(out/"invoice_mart.csv",rows,cols)
    write_rows(out/"exception_queue.csv",queue,(*cols,"owner"))
    write_rows(out/"unmatched_records.csv",gaps,("record_id","invoice_id","recorded_on","kind","paise"))
    (out/"summary.json").write_text(json.dumps(s,indent=2)+"\n",encoding="utf-8")
    dashboard(s,out/"index.html")
    return s

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,default=Path("output"))
    p.add_argument("--invoices",type=int,default=4800)
    p.add_argument("--seed",type=int,default=2718)
    p.add_argument("--input",type=Path,help="Read three CSVs with the documented schema instead of generating data.")
    p.add_argument("--as-of",default=DEFAULT_AS_OF)
    args=p.parse_args()
    metrics=run(args.invoices,args.seed,args.as_of,args.out,args.input)
    print(f'{metrics["invoices"]:,} invoices reconciled; aged queue: {money(metrics["aged_actionable"])}')
    print(f"Open {args.out/'index.html'} for the local dashboard.")
