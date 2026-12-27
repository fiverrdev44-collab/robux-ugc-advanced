"""Measure only confirmed single changes. No sales attribution by text."""
from collections import defaultdict
import json
from statistics import median
from omega_metrics import DAY, interval


def evaluate(test, snapshots, listings, changed, events):
    start = test["applied_at"]
    end = start+14*DAY
    iid = test["item_id"]
    def read(key, name, price):
        row = listings.get(key)
        points = snapshots.get(key,[])
        if (not row or row[0]!=name or row[1]!=price or price is None or not row[2]
                or row[2]<end-DAY or key in changed
                or any(p!=price for t,_,p in points if start-14*DAY<=t<=end and p is not None)):
            return None,True
        series = sorted([(t,v) for t,v,_ in points if v is not None and v>=0],reverse=True)
        before,after = interval(series,start,14),interval(series,end,14)
        if (not before or not after or before["end"]!=after["start"]
                or sum(start-14*DAY<=t<=start for t,_ in series)<6
                or sum(start<t<=end for t,_ in series)<6):
            return None,False
        return after["rate"]-before["rate"],False
    change,dirty = read(iid,test["recommended_name"],test["baseline_price"])
    controls = [read(c["id"],c["name"],c["price"])[0] for c in test["evidence"]["controls"]]
    controls = [v for v in controls if v is not None]
    before = sum(start-14*DAY<t<=start for t,_,_ in events)
    after = sum(start<t<=end for t,_,_ in events)
    out = dict(result="inconclusive",confounded=dirty or bool(test["contaminated"]),
               change=change,control_n=len(controls),before_linked=before or None,
               after_linked=after or None,checkpoint=14)
    if not out["confounded"] and change is not None and len(controls)>=3:
        base = median(controls)
        band = max(.5,2*median(abs(c-base) for c in controls))
        out.update(control_change=base,band=band)
        if change>0 and change-base>band:
            out["result"]="stronger"
        elif change<0 and change-base < -band:
            out["result"]="weaker"
    return out


def measure(cur, ids):
    from omega_store import sales_by_asset, records
    cur.execute("""SELECT id,item_id,applied_at,recommended_name,baseline_price,evidence,contaminated
                   FROM recommendation_ledger WHERE id=ANY(%s) AND rec_type='omega_title'
                   AND status='applied' AND application_status='creator_reported'
                   AND applied_at<=now()-interval '14 days' FOR UPDATE SKIP LOCKED""",(ids,))
    tests = records(cur)
    if not tests:
        return 0
    keys = list({k for t in tests for k in [t["item_id"]]+[c["id"] for c in t["evidence"]["controls"]]})
    lo = min(t["applied_at"] for t in tests)-15*DAY
    hi = max(t["applied_at"] for t in tests)+15*DAY
    cur.execute("""SELECT id,name,price,fetched_at FROM items WHERE id=ANY(%s)
                   AND asset_type_id=92""",(keys,))
    listings = {k:(n,p,t) for k,n,p,t in cur.fetchall()}
    cur.execute("""SELECT item_id,snapshot_at,favorite_count,price FROM item_history
                   WHERE item_id=ANY(%s) AND snapshot_at BETWEEN %s AND least(now(),%s)""",(keys,lo,hi))
    snapshots = defaultdict(list)
    for k,t,v,p in cur.fetchall():
        snapshots[k].append((t,v,p))
    cur.execute("""SELECT id,item_id,applied_at FROM recommendation_ledger
                   WHERE item_id=ANY(%s) AND applied_at BETWEEN %s AND %s""",(keys,lo,hi))
    changes = cur.fetchall()
    sales = sales_by_asset(cur,keys)
    updates = []
    for test in tests:
        dirty = {k for rid,k,t in changes if rid!=test["id"] and abs(t-test["applied_at"])<=14*DAY}
        result = evaluate(test,snapshots,listings,dirty,sales[test["item_id"]])
        updates.append((test["id"],json.dumps(result),result["confounded"]))
    from psycopg2.extras import execute_values
    execute_values(cur,"""UPDATE recommendation_ledger r SET status='measured',measured_at=now(),
                   measure_at=NULL,maturity='mature',outcome=v.data::jsonb,contaminated=v.dirty,
                   outcome_history=coalesce(outcome_history,'[]'::jsonb)||jsonb_build_array(v.data::jsonb)
                   FROM (VALUES %s) AS v(id,data,dirty) WHERE r.id=v.id""",updates)
    return len(updates)
