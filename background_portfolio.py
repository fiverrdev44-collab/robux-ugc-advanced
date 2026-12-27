"""Owner-only evidence from ID-linked sales. No fuzzy name joins or ledger writes."""
from collections import defaultdict

from background_intelligence import scene_phrase
from background_opportunities import _history_gains, visibility
from time_utils import db_utc


def portfolio(cur, item_id=None):
    cur.execute("""
        SELECT i.id, i.name, i.created_at,
            count(*) FILTER (WHERE sale_time >= now()-interval '24 hours'),
            count(*) FILTER (WHERE sale_time >= now()-interval '7 days'),
            count(*) FILTER (WHERE sale_time < now()-interval '7 days'
                             AND sale_time >= now()-interval '14 days'),
            min(sale_time) FILTER (WHERE sale_time>=i.created_at)-i.created_at,
            sum(amount_robux) FILTER (WHERE sale_time>=now()-interval '7 days'
                AND amount_semantics='verified_net'),
            sum(amount_robux) FILTER (WHERE sale_time>=now()-interval '7 days'
                AND amount_semantics='inferred_combined'),
            count(*) FILTER (WHERE sale_time>=now()-interval '7 days'
                AND (amount_semantics IS NULL OR amount_semantics NOT IN
                     ('verified_net','inferred_combined') OR amount_robux IS NULL))
        FROM items i JOIN my_sales s ON s.asset_id=i.id
        WHERE i.asset_type_id=92 AND sale_time<=now()
          AND lower(s.status)='complete' AND (%s::bigint IS NULL OR i.id=%s)
        GROUP BY i.id,i.name,i.created_at ORDER BY 5 DESC,i.id
    """,(item_id,item_id))
    rows = cur.fetchall()
    if not rows:
        return "No completed ID-linked background sales found. Coverage unknown."
    def amount(value):
        return f"R$ {value:,}" if value is not None else "unknown"
    def subtotal(index):
        values = [row[index] for row in rows if row[index] is not None]
        return amount(sum(values) if values else None)
    lines = ["**Background sales · ID-linked completed records only**",
             f"24h {sum(r[3] for r in rows)} · last 7d {sum(r[4] for r in rows)} · preceding 7d {sum(r[5] for r in rows)}",
             f"7d verified net {subtotal(7)} · inferred combined {subtotal(8)} · {sum(r[9] for r in rows)} unclassified"]
    niches = defaultdict(int)
    for i,(iid,name,created,daily,week,prior,delay,net,inferred,unknown) in enumerate(rows):
        niches[scene_phrase({}, name) or "unclassified"] += week
        if i<5:
            first = f"{delay.total_seconds()/3600:.1f}h" if delay is not None else "unknown"
            lines.append(f"• [{iid}](https://www.roblox.com/catalog/{iid}) · {prior} → {week} weekly · "
                         f"net {amount(net)} · inferred {amount(inferred)} · first recorded after release {first}")
    if not item_id:
        lines.append("7d units by title theme · "+", ".join(f"{k} {v}" for k,v in
                     sorted(niches.items(), key=lambda x:-x[1])[:4]))
    lines.append("Unlinked history excluded. Changes may reflect campaign, age, region or price.")
    return "\n".join(lines).replace("@","@\u200b")


def diagnosis(cur, iid, name, price):
    from datetime import datetime, timezone
    from background_opportunities import _tokens
    cur.execute("""SELECT item_id,favorite_count,snapshot_at FROM item_history
                   WHERE item_id=%s AND snapshot_at BETWEEN now()-interval '33 days' AND now()
                   ORDER BY snapshot_at DESC LIMIT 34""",(iid,))
    g = _history_gains(cur.fetchall(),datetime.now(timezone.utc)).get(iid,{})
    panels = visibility(cur,[iid])
    lines = ["**Background diagnosis**", *panels[:2]]
    anchor = scene_phrase({},name)
    terms = _tokens(anchor)
    if not panels:
        lines.append("Exposure unknown. Record the same query twice before changing the listing.")
    if not terms:
        lines.append("No clear scene anchor detected. Test a specific visible setting if missing.")
    else:
        cur.execute("""SELECT count(*),count(price),percentile_cont(.5) WITHIN GROUP (ORDER BY price)
                       FROM items WHERE asset_type_id=92 AND id<>%s AND lower(name) LIKE ALL(%s)""",
                    (iid,["%"+t+"%" for t in terms]))
        n, known, mid = cur.fetchone()
        lines.append(f"{n} other stored titles sharing scene terms. Check whether your focal detail stands out.")
        if known>=5 and price is not None:
            lines.append(f"Listed R$ {price} vs peer median R$ {mid:g} (n={known}). Regional transaction prices unknown.")
    if not g or g["stale"] or g["week_rate_change"] is None:
        lines.append("Insufficient fresh paired history to diagnose declining interest.")
    else:
        lines.append(f"Weekly change in favorites/day {g['week_rate_change']:+g}. Exposure and sales causality unknown.")
    lines.append("Keep the original as baseline for 7 days. Test one change for 7 days with promotion and price fixed. "
                 "Compare ID-linked units, net if verified, favorites and same-query placement. "
                 "Use !experiments to check tracked outcomes before another edit.")
    return "\n".join(lines)


def report(factory, iid=None, name=None, price=None):
    try:
        conn = factory()
        try:
            with conn.cursor() as cur:
                return diagnosis(cur,iid,name,price) if name is not None else portfolio(cur,iid)
        finally:
            conn.close()
    except Exception as exc:
        print("[background-report]",type(exc).__name__,flush=True)
        return "Background evidence unavailable. No sales or exposure conclusion."


def propose_title_test(factory, iid, title):
    """Require a measurable decline, matching scene and historical sales coverage."""
    from datetime import datetime, timezone
    from background_review import _valid_titles
    from experiments import create_recommendation
    if not title:
        return None
    conn = factory()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT name,price,created_at FROM items WHERE id=%s AND asset_type_id=92
                AND created_at <= now()-interval '30 days'
                AND NOT EXISTS (SELECT 1 FROM recommendation_ledger WHERE item_id=%s
                    AND (status IN ('applied','proposed') OR created_at>now()-interval '30 days'))
            """,(iid,iid))
            row = cur.fetchone()
            if not row:
                return None
            name, price, created = row
            if (not name or price is None or name.casefold()==title.casefold()
                    or not _valid_titles([title],{"creator_notes_only":True},name,{})):
                return None
            cur.execute("""SELECT item_id,favorite_count,snapshot_at FROM item_history
                WHERE item_id=%s AND snapshot_at BETWEEN now()-interval '33 days' AND now()
                AND favorite_count>=0 ORDER BY snapshot_at DESC LIMIT 34""",(iid,))
            rows = cur.fetchall()
            now = datetime.now(timezone.utc)
            g = _history_gains(rows,now).get(iid)
            if (not g or g["stale"] or g["week_rate_change"] is None
                    or g["week_rate_change"]>=0 or 30 not in g["windows"]):
                return None
            cur.execute("""SELECT count(*) FROM my_sales WHERE asset_id=%s AND lower(status)='complete'
                           AND sale_time BETWEEN now()-interval '30 days' AND now()""",(iid,))
            units = cur.fetchone()[0]
            if not units:
                return None
            rid, created_test = create_recommendation(cur,iid,"revive","background_title",
                dict(name=name,price=price,favs=rows[0][1],sales_30d=units,
                     velocity=g["windows"][30]/30,age_days=(now-db_utc(created)).days),
                dict(name=title,price=None), evidence=g,
                hypothesis="A clearer scene title may improve ID-linked daily units.",
                proposed_change={"name":title},expected_direction="up",
                success_condition=dict(metric="units_per_day",window_days=30,direction="up"))
            conn.commit()
            if created_test:
                return f"Optional title experiment #{rid} · {title} · baseline {units} ID-linked units/30d. " \
                       f"After changing only the title use !applied {rid}, then !experiments on days 7, 14 and 30."
    finally:
        conn.close()
