"""AssetType 92 research. Market evidence and owner-only attribution stay separate."""
from collections import defaultdict
from statistics import median
import math
import re

from background_market_worker import DISCOVERY
from background_niche import SCENE_ANCHORS

# Original concepts are suggestions, never claims about the returned listings.
IDEAS = {
    "arcade": "Last token at a closed arcade, with the cabinets framing the avatar",
    "runway": "A runway viewed from backstage through parted curtains",
    "magazine": "An off-duty fashion cover with room for the avatar in the masthead",
    "hallway": "A looping hotel corridor with one open door at the far end",
    "bedroom": "A sleepover bedroom with a glow-in-the-dark ceiling",
    "city": "A rooftop laundromat overlooking a rainy city",
    "shrine": "A hillside shrine framed by wind chimes",
    "forest": "A forest clearing with a trail of paper lanterns",
    "beach": "A deserted beach through the window of a camper",
    "garden": "A glass conservatory garden at blue hour",
    "office": "An overnight office with a single lit floor across the street",
    "castle": "A flooded castle courtyard reflecting the towers",
    "cafe": "A corner cafe just before opening",
    "sky": "A sunrise sky above an empty observation deck",
    "street": "A street after the festival with confetti on wet pavement",
    "ocean": "A quiet ocean seen from a ferry deck",
    "room": "An empty game room at closing time",
    "space": "A space station lounge with a planet filling the window",
    "school": "A school rooftop after the last bell",
    "alley": "A night market alley as the stalls close",
    "studio": "An editorial studio with a roll of colored paper behind the avatar",
    "library": "A midnight library with a spiral staircase",
    "station": "The last train leaving a snowed-in station",
    "mountain": "A cable car above a mountain pass",
    "streetwear": "A streetwear pop-up in a converted garage",
    "luxury": "A luxury hotel elevator with brass doors",
    "kawaii": "A pastel claw machine filled with original plush designs",
    "liminal": "A silent indoor pool with a mirrored ceiling",
    "anime": "An original hand-drawn hilltop bus stop in summer",
    "retro": "A retro computer lab on the last day of school",
    "fantasy": "A floating fantasy market at dawn",
    "winter": "A snowbound station seen through a warm waiting room",
}
TOPICS = set(IDEAS) | SCENE_ANCHORS


def terms(text):
    tokens = set(re.findall("[a-z0-9]+", (text or "").casefold()))
    if tokens & {"airport","airplane","airplanes","plane","planes","aircraft","jet","jets","tarmac"}:
        tokens.discard("runway")
    return tokens


def growth(points, age):
    """Newest-first (days ago, favorites). Compare non-overlapping periods."""
    if not points or points[0][0] > 2 or len(points)<2:
        return None
    end, total = points[0]
    if end < 0:
        return None
    def at(days):
        t, count = min(points, key=lambda p: abs(p[0]-end-days))
        return (t-end, count) if abs(t-end-days)<=min(.5,days/4) else None
    for days in (3, 1, 7):
        mid, start = at(days), at(days*2)
        if not mid or not start:
            continue
        rate = (total-mid[1])/mid[0]
        previous = (mid[1]-start[1])/(start[0]-mid[0])
        return dict(days=days, rate=rate, previous=previous, lag=end,
                    early=age is not None and 0<=age<=30 and age>=start[0]+end-.1)
    return None


def read_market(cur):
    cur.execute("""
        SELECT i.id,i.name,i.creator_type,i.creator_id,
               extract(epoch from now()-i.created_at)::float8/86400,
               (SELECT json_agg(json_build_array(extract(epoch from now()-h.snapshot_at)/86400,
                                                 h.favorite_count) ORDER BY h.snapshot_at DESC)
                FROM item_history h WHERE h.item_id=i.id AND h.favorite_count>=0
                  AND h.snapshot_at BETWEEN now()-interval '17 days' AND now())
        FROM items i WHERE i.asset_type_id=92
    """)
    return cur.fetchall()


def owner_sales(cur):
    """Only unique transaction references and direct asset IDs, never title joins."""
    cur.execute("""
        WITH events AS (
          SELECT asset_id,amount_robux,amount_semantics,sale_time,
                 count(*) OVER (PARTITION BY btrim(transaction_id::text)) AS copies
          FROM my_sales WHERE nullif(btrim(transaction_id::text),'') IS NOT NULL
            AND lower(status)='complete' AND sale_time BETWEEN now()-interval '30 days' AND now()
        )
        SELECT i.id,i.name,count(*),
               sum(amount_robux) FILTER (WHERE amount_semantics='verified_net' AND amount_robux>=0),
               count(*) FILTER (WHERE amount_semantics='verified_net' AND amount_robux>=0)
        FROM events e JOIN items i ON i.id=e.asset_id
        WHERE i.asset_type_id=92 AND copies=1 AND i.created_at<=e.sale_time
        GROUP BY i.id,i.name
    """)
    return cur.fetchall()


def study(rows, sales=()):
    """Never pool unlike time windows. Weight independent creators equally."""
    supply, paired, ideas, sold = defaultdict(list), defaultdict(list), [], defaultdict(list)
    word_sales = defaultdict(set)
    for iid,name,units,net,verified in sales:
        for w in terms(name):
            if w in TOPICS:
                sold[w].append((iid,units,net,verified))
            if verified and net and net>0:
                word_sales[w].add(iid)
    watch = []
    for iid,name,kind,cid,age,points in rows:
        themes = terms(name) & TOPICS
        g = growth(points,age)
        if (not g and age is not None and 0<=age<=30 and points and len(points)>=2
                and 0<=points[0][0]<=2 and themes):
            lag, latest = points[0]
            old, base = min(points[1:],key=lambda p:abs(p[0]-lag-3))
            if 1<=old-lag<=4 and latest>base and age>=old-.1:
                watch.append(((latest-base)/(old-lag),iid,sorted(themes)[0],old-lag,latest-base))
        for topic in themes:
            supply[topic].append((iid,age))
            if g and cid and kind:
                paired[topic,g["days"]].append((iid,(kind,cid),g))
    movers = []
    for (topic,days), values in paired.items():
        by_creator = defaultdict(list)
        for iid,creator,g in values:
            by_creator[creator].append(g)
        if len(values)<5 or len(by_creator)<3:
            continue
        rates = [median(g["rate"] for g in group) for group in by_creator.values()]
        deltas = [median(g["rate"]-g["previous"] for g in group) for group in by_creator.values()]
        rate, delta = median(rates),median(deltas)
        mad = median(abs(r-rate) for r in rates)
        for iid,creator,g in values:
            if (g["early"] and g["rate"]>=rate+max(1,2*mad) and g["rate"]>0
                    and g["rate"]-g["previous"]>=1):
                movers.append(dict(id=iid,topic=topic,days=days,peer=rate,**{
                    k:g[k] for k in ("rate","previous","lag")}))
        if rate<=0 or delta<=0:
            continue
        count = len(supply[topic])
        new = sum(age is not None and 0<=age<=7 for _,age in supply[topic])
        concentration = max(map(len,by_creator.values()))/len(values)
        personal = sold[topic]
        verified = sum(v for _,_,_,v in personal)
        net = sum(n or 0 for _,_,n,_ in personal) if verified else None
        # A bounded tie-breaker only. Unknown store history is neutral.
        bonus = min(.2, .05*len(word_sales[topic]))
        score = (math.log1p(rate)+math.log1p(delta))*(1+bonus)*min(1,len(values)/10)
        score *= (1-concentration/2)/math.log1p(count+new)
        ideas.append(dict(topic=topic,score=score,days=days,rate=rate,delta=delta,
                          count=count,new=new,paired=len(values),creators=len(by_creator),
                          share=concentration,units=sum(u for _,u,_,_ in personal),
                          net=net,verified=verified,lag=max(g["lag"] for _,_,g in values)))
    # One recommendation per topic. Prefer stronger coverage before ranking.
    best = {}
    for r in sorted(ideas,key=lambda x:(-x["paired"],abs(x["days"]-3),x["topic"])):
        best.setdefault(r["topic"],r)
    unique = {}
    for m in sorted(movers,key=lambda x:(x["peer"]-x["rate"],x["topic"],x["id"])):
        unique.setdefault(m["id"],m)
    store = []
    for topic,items in sold.items():
        eligible = [(iid,net,verified) for iid,_,net,verified in items if verified and net and net>0]
        if len(eligible)>=2:
            store.append((sum(row[1] for row in eligible),topic,len(eligible),sum(row[2] for row in eligible)))
    return dict(store=sorted(store,reverse=True)[:3],watch=sorted(watch,reverse=True)[:3],ideas=sorted(best.values(),key=lambda r:(-r["score"],r["topic"])),
                movers=list(unique.values()), sales_words={w:len(ids) for w,ids in word_sales.items()},
                supply={k:len(v) for k,v in supply.items()}, listings=len(rows))


def discovery_summary(cur):
    cur.execute("""
        WITH latest AS (
          SELECT r.id,r.started_at,r.results_seen
          FROM search_runs r JOIN search_queries q ON q.id=r.query_id
          WHERE r.source='background_worker' AND q.query=%s AND r.status='completed'
            AND r.started_at BETWEEN now()-interval '14 days' AND now()
          ORDER BY r.started_at DESC,r.id DESC LIMIT 2
        )
        SELECT l.started_at,l.results_seen,o.item_id,o.position FROM latest l
        LEFT JOIN search_observations o ON o.run_id=l.id ORDER BY 1 DESC,4
    """,(DISCOVERY,))
    panels = {}
    for stamp,depth,iid,pos in cur.fetchall():
        panel = panels.setdefault(stamp,(depth,{}))
        if iid:
            panel[1][iid]=pos
    if not panels:
        return "No unfiltered catalog page sampled in 14 days."
    stamp = next(iter(panels))
    depth,hits = panels[stamp]
    previous = list(panels.values())[1:] or [(0,{})]
    prior = previous[0][1]
    sample = []
    for iid,pos in list(hits.items())[:4]:
        change = f" (was #{prior[iid]})" if iid in prior else ""
        sample.append(f"[{iid}](https://www.roblox.com/catalog/{iid}) #{pos}{change}")
    return (f"Unfiltered catalog API · {stamp:%Y-%m-%d %H:%M %z} · {len(hits)}/{depth} backgrounds. "
            "Personalized front page and ad status unknown. "+" · ".join(sample))


def research(factory, personal=False):
    conn = factory()
    try:
        with conn.cursor() as cur:
            rows = read_market(cur)
            surface = discovery_summary(cur)
            sales = []
            if personal:
                try:
                    sales = owner_sales(cur)
                except Exception as exc:
                    print("[background-sales]", type(exc).__name__,flush=True)
            result = study(rows,sales)
            result.update(surface=surface,personal=personal,verified_assets=sum(
                1 for _,_,_,_,verified in sales if verified))
            return result
    finally:
        conn.close()


def format_research(data):
    if not data or "ideas" not in data:
        return "Market-wide history unavailable. No creation recommendation."
    lines = ["**What to create next · heuristic shortlist**",
             f"{data['listings']} stored backgrounds. Adjacent matched periods, equal creator weighting.",
             data.get("surface","")]
    if data.get("personal"):
        if data.get("verified_assets"):
            lines.append(f"Store match · {data['verified_assets']} verified-net assets in 30d. "
                         "Current wording may differ from the title at sale.")
        else:
            lines.append("No eligible verified-net history available. Store weighting disabled.")
    if not data["ideas"]:
        lines.append("No theme cleared the growth and coverage checks. Keep collecting matched observations.")
    if data.get("personal") and data.get("store"):
        lines.append("**Store-led test ideas · 30d verified net**")
        for net,topic,assets,units in data["store"]:
            count = data["supply"].get(topic,0)
            concept = IDEAS.get(topic, f"Revisit {topic} from a different perspective")
            lines.append(f"• {topic.title()} · R$ {net} verified across {units} records and {assets} items, "
                         f"{count} stored listings. {concept}.")
    for r in data["ideas"][:3]:
        topic = r["topic"]
        idea = IDEAS.get(topic, f"A {topic} seen from an unexpected point of view")
        lines.append(f"• **{topic.title()}** · {idea}. "
                     f"~{r['days']}d median +{r['rate']:.2f} favorites/day, median rate change +{r['delta']:.2f}/day. "
                     f"{r['paired']} paired across {r['creators']} creators, largest share {r['share']:.0%}. "
                     f"{r['count']} listed, {r['new']} published in 7d. Latest endpoints ≤{math.ceil(r['lag']*24)}h old.")
        if data.get("personal"):
            net = f"R$ {r['net']} on {r['verified']} verified-net records" if r["net"] is not None else "verified net unknown"
            units = f"{r['units']} transaction-linked units" if r["units"] else "no eligible records"
            lines.append(f"  Store 30d · {units}, {net}.")
    if data["movers"]:
        lines.append("**Early breakout watch · ≤30 days old**")
    for m in data["movers"][:3]:
        lines.append(f"• [{m['topic']} · {m['id']}](https://www.roblox.com/catalog/{m['id']}) "
                     f"~{m['days']}d periods {m['previous']:.2f} → {m['rate']:.2f} favorites/day "
                     f"vs {m['peer']:.2f} creator median · latest {math.ceil(m['lag']*24)}h ago")
    if data.get("watch"):
        lines.append("**New listings to recheck · acceleration unknown**")
        for rate,iid,topic,span,gain in data["watch"]:
            lines.append(f"• [{topic} · {iid}](https://www.roblox.com/catalog/{iid}) +{gain} favorites over {span:.1f}d")
    lines.append("Themes can overlap. Stored competition is incomplete. Favorites do not establish sales.")
    return "\n".join(lines)
