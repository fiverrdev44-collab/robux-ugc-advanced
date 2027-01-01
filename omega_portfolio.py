"""Private 30-day outcomes grouped by current title. Never infer a regional payout."""
from collections import defaultdict
from statistics import median


def outcomes(cur):
    cur.execute("""
        WITH events AS (
          SELECT asset_id,amount_robux,amount_semantics,sale_time,status,group_id,
                 count(*) OVER (PARTITION BY btrim(transaction_id::text)) AS copies
          FROM my_sales WHERE nullif(btrim(transaction_id::text),'') IS NOT NULL
        ), eligible AS (
          SELECT e.*,i.name,i.created_at FROM events e JOIN items i ON i.id=e.asset_id
          WHERE i.asset_type_id=92 AND copies=1 AND i.created_at<=e.sale_time
            AND lower(e.status)='complete' AND e.sale_time<=now()
            AND (e.group_id=852118640 OR (e.group_id IS NULL AND lower(i.creator_type)='group' AND i.creator_id=852118640))
            AND (e.amount_robux IS NULL OR e.amount_robux>=0)
        )
        SELECT asset_id,name,count(*) FILTER(WHERE recent),
          sum(amount_robux) FILTER(WHERE recent AND amount_semantics='verified_net'),
          count(amount_robux) FILTER(WHERE recent AND amount_semantics='verified_net'),
          sum(amount_robux) FILTER(WHERE recent AND amount_semantics='inferred_combined'),
          extract(epoch from min(sale_time)-created_at)::float8/86400,
          least(30,extract(epoch from now()-created_at)::float8/86400),
          count(*) FILTER(WHERE sale_time>now()-interval '7 days'),
          count(*) FILTER(WHERE sale_time>now()-interval '14 days' AND sale_time<=now()-interval '7 days'),
          count(DISTINCT sale_time::date) FILTER(WHERE recent),
          count(*) FILTER(WHERE sale_time<created_at+interval '1 day'),
          count(*) FILTER(WHERE sale_time<created_at+interval '7 days'),
          count(*) FILTER(WHERE sale_time<created_at+interval '30 days'),
          count(*) FILTER(WHERE sale_time>=created_at+interval '30 days')
        FROM (SELECT *,sale_time>now()-interval '30 days' AS recent FROM eligible) x
        GROUP BY asset_id,name,created_at HAVING bool_or(recent)
        ORDER BY 4 DESC NULLS LAST,1
    """)
    return cur.fetchall()


def portfolio(rows):
    from omega_identity import game
    from vanta_ui import clean
    cohorts = defaultdict(list)
    net_total = sum(r[3] or 0 for r in rows)
    lines = []
    for iid,name,units,net,n,inferred,first,days,current,previous,*launch in rows:
        g = game(name or "")
        genre = g.franchise if g and not g.uncertain else "No recognized game"
        structure = "Named game + setting" if g and g.subject and not g.uncertain else "Other wording"
        if net is not None and days>=7:
            for group in (genre,structure,f"{len((name or '').split())} words"):
                cohorts[group].append(float(net)/days)
        if len(lines)<12:
            parts = [f"[{clean(name,55)}](https://www.roblox.com/catalog/{iid})",f"{units} linked",
                     f"first observed {first:.1f}d after creation"]
            if launch:
                active,*windows=launch
                totals=[str(v) if v and days>=d else "?" for v,d in zip(windows,(1,7,30,30))]
                parts.append(f"{units/active:.2f} linked/active sale day · first 1/7/30d and later " + "/".join(totals))
            if net is not None:
                parts.append(f"R${net} verified ({n} records)")
                if days>=7:
                    parts.append(f"R${float(net)/days:.2f}/day")
            if inferred is not None:
                parts.append(f"R${inferred} inferred combined")
            if current and previous:
                parts.append(f"{previous} → {current} linked / week")
            lines.append(" · ".join(parts))
    if not lines:
        return []
    header = ["**30 days · listings with linked transactions only**",
              "Current names may differ from sale-time wording. Missing events and regional prices limit comparisons. Never add inferred combined amounts to verified net."]
    if net_total:
        header.append(f"Largest item · {max(r[3] or 0 for r in rows)/net_total:.0%} of verified net")
    for label,values in sorted(cohorts.items()):
        if len(values)>=3:
            header.append(f"{label} · {len(values)} listings · median R${median(values):.2f} verified per observed listing day")
    return header+lines
