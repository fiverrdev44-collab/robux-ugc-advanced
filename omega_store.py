"""Bounded set-based reads. Never join sales by title or expose transaction identifiers."""
from collections import defaultdict
import hashlib
import json

from omega_metrics import DAY, commerce, placement
from omega_market import prepare, describe, tokens
from omega_decision import diagnose, scenarios


def records(cur):
    columns = [c[0] for c in cur.description]
    return [dict(zip(columns,row)) for row in cur.fetchall()]


def sales_by_asset(cur, ids):
    cur.execute("""
        WITH all_events AS (
          SELECT asset_id, sale_time, amount_robux, amount_semantics, status, group_id,
                 count(*) OVER (PARTITION BY btrim(transaction_id)) AS copies
          FROM my_sales WHERE nullif(btrim(transaction_id),'') IS NOT NULL
        )
        SELECT e.asset_id,e.sale_time,e.amount_robux,e.amount_semantics
        FROM all_events e JOIN items i ON i.id=e.asset_id
        WHERE e.copies=1 AND lower(e.status)='complete' AND i.asset_type_id=92
          AND (e.group_id=852118640 OR (e.group_id IS NULL AND lower(i.creator_type)='group'
               AND i.creator_id=852118640))
          AND e.sale_time BETWEEN i.created_at AND now()
          AND (e.amount_robux IS NULL OR e.amount_robux>=0)
          AND (e.asset_id=ANY(%s) OR e.sale_time>now()-interval '60 days')
    """,(ids,))
    by_id = defaultdict(list)
    for iid,t,a,s in cur.fetchall():
        by_id[iid].append((t,a,s))
    return by_id


def collect(cur, ids, quick=False, *, extra_item=None):
    cur.execute("""SELECT now(),pattern_value FROM (VALUES (1)) AS anchor(x)
                   LEFT JOIN creator_patterns ON pattern_key='scanner_cooldown_v3'""")
    now, cooldown = cur.fetchone()
    try:
        deferred = float(json.loads(cooldown or "{}").get("until",0))>now.timestamp()
    except (TypeError,ValueError,AttributeError):
        deferred = None
    cur.execute("""
        SELECT i.id,i.name,i.creator_type,i.creator_id,i.creator_name,i.created_at,i.fetched_at,
          CASE WHEN i.favorite_status='known' OR i.favorite_count>0 THEN i.favorite_count END AS favorite_count,
          i.price, CASE WHEN i.id=ANY(%s) THEN left(i.description,1000) END AS description,
          i.updated_at,l.published_at
        FROM items i LEFT JOIN launch_ledger l ON i.id=l.item_id AND i.id=ANY(%s)
        WHERE i.asset_type_id=92 ORDER BY i.id
    """,(ids,ids))
    items = {r["id"]:r for r in records(cur)}
    if extra_item and extra_item.get("asset_type_id")==92 and extra_item["id"]==ids[0]:
        items.setdefault(ids[0],dict(extra_item))
    if not all(iid in items for iid in ids):
        raise ValueError("Unknown or non-background comparison. Use two stored AssetType 92 IDs.")
    cur.execute("""
        SELECT h.item_id,h.snapshot_at,h.favorite_count,h.price
        FROM item_history h JOIN items i ON i.id=h.item_id
        WHERE i.asset_type_id=92 AND h.snapshot_at<=now()
          AND (h.snapshot_at>=now()-interval '31 days' OR
               (h.item_id=ANY(%s) AND h.snapshot_at>=now()-interval '62 days'))
    """,(ids,))
    history = defaultdict(list)
    for iid,t,v,p in cur.fetchall():
        history[iid].append((t,v,p))
    prepare(items,history,now,ids)
    cur.execute("""SELECT item_id,min(snapshot_at) FROM item_history
                   WHERE item_id=ANY(%s) AND snapshot_at<=now() GROUP BY item_id""",(ids,))
    first = dict(cur.fetchall())
    cur.execute("""
        WITH panels AS (
            SELECT * FROM search_runs WHERE started_at BETWEEN now()-interval '30 days' AND now()
            ORDER BY started_at DESC,id DESC LIMIT %s
        )
        SELECT q.query,p.started_at,p.status,p.sort_type,p.source,p.endpoint,p.filters,
               p.results_seen,p.pages,position('429' in coalesce(p.error,''))>0 AS limited,
               (SELECT jsonb_object_agg(o.item_id,o.position) FROM search_observations o
                WHERE o.run_id=p.id AND o.item_id IS NOT NULL) AS positions
        FROM panels p JOIN search_queries q ON q.id=p.query_id
        ORDER BY p.started_at DESC,p.id DESC
    """,(120 if quick else 600,))
    runs = records(cur)
    events = sales_by_asset(cur,ids)
    cur.execute("SELECT lower(keyword) FROM learned_keywords ORDER BY score DESC LIMIT 100")
    learned = {k for k, in cur.fetchall()}
    cur.execute("""
        SELECT id,item_id,rec_type,created_at,status,recommended_name,applied_at,measure_at,
               application_status,contaminated,outcome,baseline_name,baseline_price,
               CASE WHEN rec_type='omega_title' THEN evidence->'controls' END AS controls
        FROM recommendation_ledger
        WHERE item_id=ANY(%s) OR (rec_type='omega_title' AND status='measured'
                                  AND measured_at>now()-interval '180 days')
        ORDER BY id DESC
    """,(ids,))
    ledger = records(cur)
    cur.execute("""SELECT report,recorded_at,recommendation_id FROM omega_history
                   WHERE item_id=%s ORDER BY id DESC LIMIT 8""",(ids[0],))
    previous = records(cur)
    return dict(now=now,items=items,history=history,first=first,runs=runs,events=events,
                learned=learned,ledger=ledger,previous=previous,deferred=deferred)


def analyze(data,iid,notes="",quick=False):
    from omega_strategy import strategy
    items,now = data["items"],data["now"]
    item = items[iid]
    # Untrusted instructions and negated notes never supply positive scene claims.
    from background_intelligence import _is_untrusted_instruction
    import re
    if _is_untrusted_instruction(notes) or re.search(r"\b(no|not|without|avoid|exclude|instead)\b",notes,re.I):
        notes=""
    sales = commerce(data["events"].get(iid,[]),now,item["created_at"])
    vis = placement(data["runs"],iid,now,item["name"],tokens(item["name"]+" "+notes))
    from omega_copy import topic_for
    topic = topic_for(item,notes)
    description_hint = topic["scene"] if topic and topic["source"]=="description" else ""
    market = describe(item,notes,items,vis,data["learned"],description_hint)
    ledger = [r for r in data["ledger"] if r["item_id"]==iid]
    active = next((r for r in ledger if r["status"]=="applied"),None)
    pending = next((r for r in ledger if r["status"]=="proposed"),None)
    failed = sum(r["status"]=="measured" and r["rec_type"]=="omega_title"
                 and not r["contaminated"] and (r["outcome"] or {}).get("result")=="weaker" for r in ledger)
    decision = diagnose(item,sales,market,vis,now,active,failed,data["deferred"] is not False)
    result = dict(topic=topic,item=item,now=now,sales=sales,vis=vis,market=market,decision=decision,
                  first=data["first"].get(iid),deferred=data["deferred"],ledger=ledger,
                  previous=data["previous"],active=active,pending=pending,options=[],ideas=[],
                  portfolio=[],signals=[],scenarios=[],controls=[],champion=None,rec_id=None)
    if not quick:
        points = [(t,v) for t,v,_ in data["history"].get(iid,[]) if v is not None and v>=0]
        if decision["reliable"]:
            result["scenarios"] = scenarios(points,market)
        try:
            strategy(result,data,notes)
            if active:
                result["controls"]=active.get("controls") or []
            elif result["champion"] and pending and pending.get("controls") is not None:
                result["controls"]=pending["controls"]
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning("omega naming unavailable kind=%s",type(exc).__name__)
            result.update(champion=None,options=[],signals=[],naming_unavailable=True)
    return result


def snapshot(r):
    g,s,m = r["item"]["growth"],r["sales"],r["market"]
    return dict(engine="observatory-1",features=r.get("features",{}),
                verdict=r["decision"]["verdict"],reason=r["decision"]["why"],
                confidence=r["decision"]["confidence"],name=r["item"]["name"],
                price=r["item"]["price"],favs=g.get("total"),last=g["last"],rate=g["rate"],
                recent=s["windows"][7]["n"],lifetime=s["n"],last_sale=s["last"],
                peer_median=m["median"],peer_n=len(m["dist"]),niche=m["labels"],
                panels=[[p["query"],p["sort"],p["source"],p["depth"],p["filters"],p["latest"]]
                        for p in r["vis"]["profiles"][:10]],champion=r["champion"],
                alternatives=r["options"],controls=r["controls"],issues=m["issues"])


def persist(cur, r):
    """Caller holds the transaction-scoped advisory lock before evidence reads."""
    item, s, g = r["item"],r["sales"],r["item"]["growth"]
    iid = item["id"]
    report = snapshot(r)
    stable = json.dumps(report,default=str,sort_keys=True)
    fingerprint = hashlib.sha256(stable.encode()).hexdigest()
    payload = json.dumps(dict(report,reviewed_at=r["now"]),default=str,sort_keys=True)
    if r.get("naming_unavailable"):
        return
    rec = r["pending"]
    if rec and rec["rec_type"]=="omega_title":
        if item["name"]==rec["recommended_name"] and item["price"]==rec["baseline_price"] and r["now"]-rec["created_at"]<=7*DAY:
            r["confirm_id"]=rec["id"]
        elif rec["recommended_name"]==r["champion"]:
            if r["now"]-rec["created_at"]>7*DAY:
                # Preserve the proposal and refresh the baseline, never the application clock.
                cur.execute("""UPDATE recommendation_ledger SET evidence=%s::jsonb,
                               baseline_favs=%s,baseline_sales_30d=%s,baseline_velocity=%s,
                               baseline_age_days=%s,alternatives=%s::jsonb
                               WHERE id=%s AND status='proposed'""",
                            (payload,g.get("total"),s["windows"][30]["n"],g["rate"],item["age"],
                             json.dumps(r["options"][1:]),rec["id"]))
            r["rec_id"]=rec["id"]
        elif r["decision"]["reliable"] and r["deferred"] is False and (
                item["name"] not in (rec["baseline_name"],rec["recommended_name"])
                or item["price"]!=rec["baseline_price"] or r["now"]-rec["created_at"]>7*DAY
                or (item["name"]==rec["baseline_name"]
                    and r["decision"]["verdict"] in ("HEALTHY","SCALE","RECOVERING","BREAKOUT"))):
            cur.execute("""UPDATE recommendation_ledger SET status='superseded'
                           WHERE id=%s AND status='proposed'""",(rec["id"],))
    if r["champion"] and not rec and not r["active"]:
        cur.execute("""
            INSERT INTO recommendation_ledger
            (item_id,source,rec_type,status,baseline_name,baseline_price,baseline_favs,
             baseline_sales_30d,baseline_velocity,baseline_age_days,recommended_name,
             evidence,hypothesis,proposed_change,success_condition,alternatives)
            SELECT %s,'autopsy','omega_title','proposed',%s,%s,%s,%s,%s,%s,%s,
                   %s::jsonb,%s,%s::jsonb,%s::jsonb,%s::jsonb
            WHERE NOT EXISTS (SELECT 1 FROM recommendation_ledger
                              WHERE item_id=%s AND status IN ('applied','proposed'))
            RETURNING id
        """,(iid,item["name"],item["price"],g.get("total"),s["windows"][30]["n"],
             g["rate"],item["age"],r["champion"],payload,r["decision"]["why"],
             json.dumps(dict(name=r["champion"])),json.dumps(dict(days=14,metric="favorite rate change vs matched peers")),
             json.dumps(r["options"][1:]),iid))
        rid = cur.fetchone()
        r["rec_id"] = rid[0] if rid else None
    cur.execute("""INSERT INTO omega_history(item_id,fingerprint,report,recommendation_id)
                   SELECT %s,%s,%s::jsonb,%s WHERE
                   (SELECT fingerprint FROM omega_history WHERE item_id=%s ORDER BY id DESC LIMIT 1)
                   IS DISTINCT FROM %s""",(iid,fingerprint,payload,r["rec_id"],iid,fingerprint))
