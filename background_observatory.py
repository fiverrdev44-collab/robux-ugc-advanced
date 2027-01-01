"""Comparable first-page observations. No imputation of rank, impressions or sales."""
from collections import Counter,defaultdict
from contextlib import closing
from statistics import median,pstdev
from math import log
from background_ranking import words


def lexical_order(candidates,query):
    """BM25 on category-qualified titles, secondary to entity tiers."""
    tokens=words(query)
    import re
    docs=[Counter(re.findall("[a-z0-9]+",row["name"].casefold())) for row in candidates]
    n=len(docs)
    avg=sum(sum(d.values()) for d in docs)/max(n,1) or 1
    df=Counter(t for d in docs for t in d)
    for row,d in zip(candidates,docs):
        score=0
        for t in tokens & d.keys():
            weight=log(1+(n-df[t]+.5)/(df[t]+.5))
            score+=weight*d[t]*2.2/(d[t]+1.2*(.25+.75*sum(d.values())/avg))
        row["lexical"]=score
    candidates.sort(key=lambda r:(r.get("level",0),-r["lexical"],r["asset_id"]))


def read_panels(cur,queries):
    # Keep the population of a page even when it contains no backgrounds.
    cur.execute("""
      WITH panels AS (
        SELECT r.id,q.query,r.started_at,r.source,r.filters,r.sort_type,r.endpoint
        FROM search_runs r JOIN search_queries q ON q.id=r.query_id
        WHERE r.source IN ('background_worker','background_analysis')
          AND r.status='completed' AND r.pages=1 AND r.results_seen=30
          AND r.filters->>'retained_asset_type'='92'
          AND r.started_at BETWEEN now()-interval '60 days' AND now()
          AND (q.query=ANY(%s) OR r.filters->>'surface'='catalog_default')
        ORDER BY r.started_at DESC,r.id DESC LIMIT 240)
      SELECT p.id,p.query,p.started_at,p.source,p.filters,p.sort_type,p.endpoint,
             o.item_id,o.position,o.name,o.price,o.favorite_count,i.creator_type,i.creator_id,i.created_at
      FROM panels p LEFT JOIN search_observations o ON o.run_id=p.id
      LEFT JOIN items i ON i.id=o.item_id AND i.asset_type_id=92
      ORDER BY p.started_at,p.id,o.position
    """,(queries,))
    pages={}
    for rid,q,t,src,f,sort,url,iid,pos,name,price,fav,kind,cid,created in cur.fetchall():
        key=(q,src,sort,url,f.get("surface"),f.get("locale","unspecified"),f.get("limit"))
        page=pages.setdefault(rid,dict(key=key,at=t,hits={}))
        if iid and pos and 1<=pos<=30:
            page["hits"][iid]=dict(pos=pos,name=name or "",creator=(kind,cid) if kind and cid else None,
                                   price=price,fav=fav,created=created)
    return list(pages.values())


def patterns(name):
    import re
    from omega_identity import game
    g=game(name)
    out={"Background in title":bool(re.search(r"\bbackgrounds?\b",name,re.I)),
         "Four words or fewer":len(name.split())<=4,
         "Seasonal wording":bool(words(name)&{"winter","summer","halloween","christmas","spring"})}
    if g and not g.uncertain:
        out["Game first"]=name.lower().startswith(g.supplied.lower())
        out["Location first"]=bool(g.subject) and name.lower().startswith(g.subject.lower())
        out["Abbreviation"]=g.short.lower()==g.supplied.lower() and g.short!=g.franchise
        out["Location named"]=bool(g.subject)
        out["Fan shorthand"]=bool(words(name)&{"intel","spawn","obby","lobby","respawn"})
    return out


def summarize(panels,targets):
    from vanta_ui import clean
    groups=defaultdict(list)
    for p in panels:
        groups[p["key"]].append(p)
    lines=[]
    for key,series in groups.items():
        query,src,sort,url,surface,locale,limit=key
        series.sort(key=lambda p:p["at"])
        n=len(series)
        if n<2:
            continue
        last=series[-1]["hits"]
        counts=Counter(h["creator"] for h in last.values() if h["creator"])
        known=sum(counts.values())
        entries=[len(b["hits"].keys()-a["hits"].keys())/len(b["hits"]) for a,b in zip(series,series[1:]) if b["hits"]]
        label=f"**{clean(query,55)}** · {sort} · {src.replace('_',' ')} · locale {clean(locale)}"
        lines.append(f"{label}\n{n} first pages · latest <t:{int(series[-1]['at'].timestamp())}:R> · {len(last)} backgrounds on latest page")
        if entries:
            lines.append(f"Median new to page {median(entries):.0%} of retained results · newly observed here, publication date unknown")
        if counts:
            lines.append(f"Largest creator {max(counts.values())}/{known} identified")
        for iid in targets:
            hits=[p["hits"][iid] for p in series if iid in p["hits"]]
            if not hits:
                continue
            positions=[h["pos"] for h in hits]
            dispersion=f" · SD {pstdev(positions):.1f}" if len(hits)>=3 else ""
            movement=" · wording changed" if len({x["name"] for x in hits if x["name"]})>1 else ""
            lines.append(f"[{clean(hits[-1]['name'],42)}](https://www.roblox.com/catalog/{iid}) · top 5/10/30 " +
                         "/".join(str(sum(p<=k for p in positions)) for k in (5,10,30))+
                         f" in {n} checks · median observed #{median(positions):g}{dispersion}{movement}")
        # Within a page, require same creator, price, age band and favorite band.
        contrasts=defaultdict(lambda:defaultdict(list))
        for page in series:
            strata=defaultdict(list)
            for h in page["hits"].values():
                if not h["creator"] or h["price"] is None or h["fav"] is None or not h["created"] or h["created"]>page["at"]:
                    continue
                age=(page["at"]-h["created"]).days
                strata[h["creator"],h["price"],age//30,int(log(1+max(0,h["fav"]),2))].append(h)
            for (creator,*_),cohort in strata.items():
                if len(cohort)<2:
                    continue
                variants=defaultdict(lambda:defaultdict(list))
                for h in cohort:
                    for feature,v in patterns(h["name"]).items():
                        variants[feature][v].append(h["pos"])
                for feature,v in variants.items():
                    if len(v)==2:
                        contrasts[feature][creator].append(median(v[False])-median(v[True]))
        for feature,creators in contrasts.items():
            if len(creators)>=5:
                delta=median(median(values) for values in creators.values())
                lines.append(f"{feature} · matched median advantage {delta:+g} positions across {len(creators)} creators. Promotions unknown. Association only.")
    return lines


def visibility(factory,searches,ids):
    terms=list({s.get("effective_query",s["query"]).casefold() for s in searches})
    with closing(factory()) as conn,conn.cursor() as cur:
        return summarize(read_panels(cur,terms),ids[:5]) or ["No repeated comparable full pages for these searches yet."]


def historical_names(factory, titles):
    """A separate name-only pass catches collisions outside the initial topic scan."""
    focus=[words(title) for title in titles[:3] if words(title)]
    if not focus:
        return []
    matches=[]
    with closing(factory()) as conn,conn.cursor() as cur:
        cur.execute("SELECT id,name FROM items WHERE asset_type_id=92 AND name IS NOT NULL")
        for iid,name in cur:
            tokens=words(name)
            if any(len(tokens & w)/len(tokens | w)>=.65 for w in focus):
                matches.append((iid,name))
    return matches


def verification(database, searches, title):
    from vanta_ui import clean
    stored={int(r["asset_id"]):r for r in database.get("rows",[])}
    live={int(r["id"]):r for s in searches for r in s["rows"]}
    shared=stored.keys() & live.keys()
    lines=[]
    if database.get("status")=="complete" and any(s["pages"] for s in searches):
        lines.append(f"{len(shared)} shared IDs · {len(stored.keys()|live.keys())} distinct across both sources")
        for iid in sorted(shared):
            a,b=stored[iid],live[iid]
            if a.get("name")!=b.get("name") and b.get("name"):
                lines.append(f"Title conflict · {clean(a['name'],45)} → {clean(b['name'],45)} · confirm rename timing")
            if a.get("price") is not None and b.get("price") is not None and a["price"]!=b["price"]:
                lines.append(f"Price differs on {clean(b.get('name'),45)} · region or timing unknown")
    for label in database.get("shortlist",[]):
        w=words(label)
        if "name_matches" in database:
            pool=[(n,words(n)) for _,n in database["name_matches"]]
            literal=sum(n.casefold()==label.casefold() for n,_ in pool)
            similar=sum(len(t&w)/max(1,len(t|w))>=.65 for _,t in pool)
            lines.append(f"Stored titles · {clean(label)} · {literal} exact · {similar-literal} similar")
    focus=words(title)
    for s in searches:
        if not s["pages"]:
            continue
        titles=[words(r.get("name") or "") for r in s["rows"]]
        exact=sum((r.get("name") or "").casefold()==title.casefold() for r in s["rows"])
        close=sum(bool(t) and t!=focus and len(t&focus)/max(1,len(t|focus))>=.65 for t in titles)
        lines.append(f"{clean(s.get('effective_query',s['query']))} · {exact} exact · {titles.count(focus)-exact} same words · {close} near lead")
    return lines[:18]
