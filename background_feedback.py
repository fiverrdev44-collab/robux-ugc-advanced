"""Owner-only research archive and time-bounded, descriptive rename follow-ups."""
from contextlib import closing
from datetime import timedelta
import json
from omega_store import sales_by_asset

ENGINE="observatory-1"
DAY=timedelta(days=1)


def archive(factory,database,searches):
    items=[{k:r[k] for k in ("title","lane","why","axes","signals","rank_points")} for r in database.get("decisions",[])]
    if not items:
        return
    context=dict(indexed=database.get("total"),stored_matches=len(database.get("rows",[])),
                 checked=database.get("finalists",[]),mode=database.get("mode"),
                 searches=[dict(query=s.get("effective_query",s["query"]),at=s["observed_at"],
                                pages=s["pages"],state=s["status"],retained=len(s["rows"])) for s in searches])
    with closing(factory()) as conn,conn.cursor() as cur:
        cur.execute("INSERT INTO bg92_reviews(engine,candidates,evidence) VALUES (%s,%s::jsonb,%s::jsonb)",
                    (ENGINE,json.dumps(items),json.dumps(context)))
        conn.commit()


def checkpoints(cur):
    # Limit one batch. Never use a snapshot or transaction after the checkpoint.
    cur.execute("""
        SELECT r.id,r.item_id,r.applied_at,r.baseline_name,r.recommended_name,
               r.baseline_price,r.contaminated,d.n
        FROM recommendation_ledger r JOIN items i ON i.id=r.item_id
        CROSS JOIN (VALUES (1),(3),(7),(14),(30)) d(n)
        LEFT JOIN bg92_checkpoints c ON c.recommendation_id=r.id AND c.day_no=d.n
        WHERE i.asset_type_id=92 AND r.rec_type='omega_title'
          AND r.application_status='creator_reported' AND r.status IN ('applied','measured')
          AND r.applied_at+d.n*interval '1 day'<=now() AND c.recommendation_id IS NULL
        ORDER BY r.applied_at,r.id,d.n LIMIT 40
    """)
    tests=cur.fetchall()
    if not tests:
        return 0
    sales=sales_by_asset(cur,list({r[1] for r in tests}))
    inserted=0
    for rid,iid,start,old,new,price,dirty,d in tests:
        cutoff=start+d*DAY
        cur.execute("""SELECT snapshot_at,favorite_count,price FROM item_history
            WHERE item_id=%s AND snapshot_at BETWEEN %s AND %s ORDER BY snapshot_at""",
            (iid,start-DAY,cutoff))
        rows=cur.fetchall()
        valid=[(t,v) for t,v,_ in rows if v is not None and v>=0]
        before=[v for t,v in valid if t<=start]
        after=[v for t,v in valid if t>start and t>cutoff-DAY]
        linked=[(t,a,s) for t,a,s in sales[iid] if start<t<=cutoff]
        verified=[a for t,a,s in linked if s=="verified_net" and a is not None]
        cur.execute("""SELECT q.query,r.started_at,o.position,o.name FROM search_observations o
            JOIN search_runs r ON r.id=o.run_id JOIN search_queries q ON q.id=r.query_id
            WHERE o.item_id=%s AND r.started_at BETWEEN %s AND %s AND r.status='completed'
              AND r.source IN ('background_analysis','background_worker')
            ORDER BY r.started_at DESC LIMIT 20""",(iid,start,cutoff))
        positions=cur.fetchall()
        cur.execute("""SELECT rec_type,applied_at FROM recommendation_ledger WHERE item_id=%s
                    AND id<>%s AND applied_at BETWEEN %s AND %s""",(iid,rid,start,cutoff))
        other=cur.fetchall()
        data=dict(previous=old,selected=new,applied=start,positions=positions,other_changes=other,
                  price_changes=[(t,p) for t,_,p in rows if t>=start and p is not None and p!=price],
                  favorites=after[-1]-before[-1] if before and after else None,
                  linked=len(linked) or None,verified_net=sum(verified) if verified else None,
                  active_days=len({t.date() for t,_,_ in linked}) or None,contaminated=bool(dirty or other))
        cur.execute("""INSERT INTO bg92_checkpoints(recommendation_id,item_id,day_no,cutoff,evidence)
            VALUES (%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING""",
            (rid,iid,d,cutoff,json.dumps(data,default=str)))
        inserted+=cur.rowcount
    return inserted


def recent(factory):
    with closing(factory()) as conn,conn.cursor() as cur:
        checkpoints(cur)
        conn.commit()
        cur.execute("""SELECT recommendation_id,day_no,evidence FROM bg92_checkpoints
                       ORDER BY cutoff DESC LIMIT 15""")
        lines=[]
        for rid,d,e in cur.fetchall():
            def show(key):
                return "?" if e.get(key) is None else str(e[key])
            conflict=" · other changes" if e["contaminated"] or e["price_changes"] else ""
            lines.append(f"Test #{rid} · day {d} · favorites Δ {show('favorites')} · {show('linked')} linked · verified net R$ {show('verified_net')} · {len(e['positions'])} observed hits{conflict}")
        return ["Cumulative after confirmation. ? means unknown. Promotion coverage incomplete."]+lines if lines else []
