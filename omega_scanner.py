"""Scheduled coverage telemetry. No customer data or API credentials."""
import json

def state(cur):
    cur.execute("SELECT pattern_value FROM creator_patterns WHERE pattern_key='omega_background_scan'")
    row = cur.fetchone()
    return json.loads(row[0]) if row else {}


def record(cur,book,metrics,now):
    progress = metrics["new_daily_snapshots"] or metrics["dates_filled"] or metrics["new_assets"]
    book["idle"] = 0 if progress else book.get("idle",0)+1
    if metrics["discovered"]:
        book["last_hit"] = now.timestamp()
    if not progress:
        metrics["status"] = "stalled" if book["idle"]>=3 else "no_progress"
    recent = [x for x in book.get("cycles",[]) if now.timestamp()-x["at"]<86400]
    recent.append(dict(at=now.timestamp(),new=metrics["new_assets"],status=metrics["status"]))
    book["cycles"] = recent[-32:]
    book["metrics"] = metrics
    cur.execute("""INSERT INTO creator_patterns(pattern_key,pattern_value,updated_at)
                   VALUES ('omega_background_scan',%s,now())
                   ON CONFLICT(pattern_key) DO UPDATE SET pattern_value=EXCLUDED.pattern_value,updated_at=now()""",
                (json.dumps(book),))


def coverage(cur):
    book = state(cur)
    cur.execute("""SELECT count(*),count(created_at),count(*) FILTER(WHERE fetched_at>now()-interval '1 day'),
                   count(*) FILTER(WHERE EXISTS(SELECT 1 FROM item_history h WHERE h.item_id=i.id
                       AND h.favorite_count>=0 AND h.snapshot_at BETWEEN now()-interval '7 days' AND now())),
                   extract(epoch from now())::float8
                   FROM items i WHERE asset_type_id=92""")
    total,dated,fresh,history,now = cur.fetchone()
    lines = [f"7d snapshot coverage · {history}/{total} · {fresh} fetched within 24h · {dated} creation dates"]
    m = book.get("metrics",{})
    cycles = [r for r in book.get("cycles",[]) if now-r["at"]<86400]
    if m and cycles:
        lines.append(f"Latest cycle · {m['status']} · {m['successful_pages']}/{m['search_requests']} pages received · {m['discovered']} distinct assets · {m['new_daily_snapshots']} snapshots")
        lines.append(f"24h · {sum(r['new'] for r in cycles)} newly encountered · {sum(r['status']!='ok' for r in cycles)}/{len(cycles)} incomplete or idle cycles")
    if book.get("last_hit"):
        lines.append(f"Last successful discovery · <t:{int(book['last_hit'])}:R>")
    return lines
