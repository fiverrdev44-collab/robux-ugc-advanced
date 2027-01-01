"""Scheduled coverage telemetry. No customer data or API credentials."""
import json

def state(cur):
    cur.execute("SELECT pattern_value FROM creator_patterns WHERE pattern_key='omega_background_scan'")
    row = cur.fetchone()
    return json.loads(row[0]) if row else {}


def record(cur,book,metrics,now):
    progress = metrics["new_daily_snapshots"] or metrics["dates_filled"] or metrics["new_assets"]
    book["idle"] = 0 if progress else book.get("idle",0)+int(not metrics.get("deferred"))
    if metrics["discovered"]:
        book["last_hit"] = now.timestamp()
    if not progress and not metrics.get("deferred"):
        metrics["status"] = "stalled" if book["idle"]>=3 else "no_progress"
    recent = [x for x in book.get("cycles",[]) if now.timestamp()-x["at"]<86400]
    if metrics.get("refreshed"):
        book["last_refresh"]=now.timestamp()
    recent.append(dict(at=now.timestamp(),new=metrics["new_assets"],status=metrics["status"],search_429=metrics.get("search_429"),date_429=metrics.get("date_429"),deferred=metrics.get("deferred")))
    book["cycles"] = recent[-32:]
    book["metrics"] = metrics
    cur.execute("""INSERT INTO creator_patterns(pattern_key,pattern_value,updated_at)
                   VALUES ('omega_background_scan',%s,now())
                   ON CONFLICT(pattern_key) DO UPDATE SET pattern_value=EXCLUDED.pattern_value,updated_at=now()""",
                (json.dumps(book),))


def coverage(cur):
    import time
    start=time.monotonic()
    book = state(cur)
    cur.execute("""SELECT count(*),count(created_at),count(*) FILTER(WHERE fetched_at>now()-interval '1 day'),
                   count(*) FILTER(WHERE EXISTS(SELECT 1 FROM item_history h WHERE h.item_id=i.id
                       AND h.favorite_count>=0 AND h.snapshot_at BETWEEN now()-interval '7 days' AND now())),
                   count(*) FILTER(WHERE favorite_status IS DISTINCT FROM 'known'),
                   min(fetched_at) FILTER(WHERE favorite_status IS DISTINCT FROM 'known'),
                   count(*)-count(distinct id),extract(epoch from now())::float8
                   FROM items i WHERE asset_type_id=92""")
    total,dated,fresh,history,pending,oldest,duplicates,now = cur.fetchone()
    lines = [f"7d snapshot coverage · {history}/{total} · {fresh} fetched within 24h · {dated} creation dates"]
    lines.append(f"{pending} without confirmed favorite status · oldest fetch {oldest:%d %b} · {duplicates} duplicate IDs" if oldest else f"{pending} without confirmed favorite status · {duplicates} duplicate IDs")
    lines.append(f"Coverage query {1000*(time.monotonic()-start):.0f} ms · {total-fresh} outside 24h · {len(book.get('cursors',{}))} saved cursors")
    if book.get("last_refresh"):
        lines.append(f"Last enrichment <t:{int(book['last_refresh'])}:R>")
    m = book.get("metrics",{})
    cycles = [r for r in book.get("cycles",[]) if now-r["at"]<86400]
    if m and cycles:
        lines.append(f"New in scheduled cycles · {sum(r['new'] for r in cycles if now-r['at']<3600)} in 1h · {sum(bool(r.get('deferred')) for r in cycles)} deferred cycles in 24h")
        measured=[r for r in cycles if r.get("search_429") is not None]
        if measured:
            lines.append(f"Search and date requests · {sum(r['search_429']+r['date_429'] for r in measured)} HTTP 429 responses in {len(measured)} monitored cycles · batch transport excluded")
        if m.get("search_failures"):
            reason=(f"HTTP {m['search_failure_status']}" if m.get("search_failure_status") else
                    "invalid response" if m.get("search_invalid") else "request exception" if m.get("search_exception")
                    else "deferred or unavailable")
            lines.append(f"Search incomplete · {reason}")
        for key,label in (("batch_rate_limited","rate limited"),("batch_circuit","circuit open"),
                          ("batch_missing","missing"),("batch_denied","access denied"),
                          ("batch_server","server failure"),("batch_other","unclassified"),
                          ("details_rejected","invalid metadata")):
            if m.get(key):
                lines.append(f"Detail records · {m[key]} {label}")
        lines.append(f"Latest enrichment · {m.get('refreshed',0)} refreshed · {m.get('refresh_failures',0)} missing or deferred")
        lines.append(f"Latest cycle · {m['status']} · {m['successful_pages']}/{m['search_requests']} pages received · {m['discovered']} distinct assets · {m['new_daily_snapshots']} snapshots")
        lines.append(f"24h · {sum(r['new'] for r in cycles)} newly encountered · {sum(r['status']!='ok' for r in cycles)}/{len(cycles)} incomplete or idle cycles")
    if book.get("last_hit"):
        lines.append(f"Last successful discovery · <t:{int(book['last_hit'])}:R>")
    return lines
