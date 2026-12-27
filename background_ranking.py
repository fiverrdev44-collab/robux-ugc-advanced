"""Editorial reranking. Points are local tie-breaks, never probability estimates."""
import math
import re
from background_intelligence import verified_background_competitors


def words(text):
    return set(re.findall("[a-z0-9]+", (text or "").lower())) - {
        "a","an","the","at","of","in","background","avatar","my","to","and","for","with"}


def rank_options(rows, anchor, market, research, initial, live, pattern_bonus, tailored):
    historical = market.get("angles") or []
    observed = verified_background_competitors(live,limit=30)
    names = {frozenset(words(t)) for t in live.get("observed_names",[]) if t}
    names.update(frozenset(words(x["name"])) for x in observed)
    signed = research.get("sales_words",{})
    relevant = words(anchor)
    ranked = []
    for row in rows:
        name = row["title"]
        w = words(name)
        if w in names:
            continue
        points = row["fit"] + pattern_bonus(name)
        signals = []
        if name.casefold() in initial:
            points += 6
        elif name not in tailored:
            points -= 36
        if relevant and relevant<=w:
            points += 5
        # Require the complete phrase, not a shared incidental word.
        matches = [a for a in historical if words(a.get("phrase"))
                   and words(a["phrase"])<=w and words(a["phrase"]) & relevant]
        if matches:
            a = max(matches,key=lambda x:(len(words(x["phrase"])),x.get("weekly_n",0)))
            if a.get("weekly_n",0)>=5 and a.get("median_week") is not None:
                delta = a["median_week"]
                points += max(-5,min(5,delta))
                signals.append(f"phrase ~7d {delta:+g}♥ median (n={a['weekly_n']})")
            if a.get("sample_matches"):
                points -= min(4,math.log1p(a["sample_matches"]))
        # Only count independent creators using the same grounded scene words.
        creators = {(r["creator_type"],r["creator_id"]) for r in observed
                    if r["creator_type"] and r["creator_id"] and relevant
                    and relevant<=words(r["name"]) and relevant<=w}
        if len(creators)>=3:
            points += min(4,len(creators))
            signals.append(f"scene across {len(creators)} creators")
        # Placement is descriptive. Count distinct scene-matching titles, never
        # score a missing check as zero user interest.
        top = {iid for check in live.get("search_checks",[]) if check.get("status")=="ok"
               for iid,(pos,_) in check.get("positions",{}).items() if 1<=pos<=10}
        peers = {r["asset_id"] for r in observed if r["asset_id"] in top and
                 relevant and relevant<=words(r["name"]) and relevant<=w}
        if len(peers)>=2:
            points += 2
            signals.append(f"scene on {len(peers)} sampled top-ten listings")
        supported = [(signed[t],t) for t in w if signed.get(t,0)>=2 and t in relevant]
        if supported:
            n,term = max(supported)
            points += min(4,n)
            signals.append(f"‘{term}’ on {n} verified-net store items")
        if row["overlap"]["ratio"]>=.7:
            points -= 6
        row.update(rank_points=round(points,2),signals=signals)
        ranked.append(row)
    return sorted(ranked,key=lambda r:(-int(r["view_landmark"]),-int(r["view_and_interior"]),
                                       -r["rank_points"],len(r["title"].split())))


def diverse_order(rows,chosen,anchor):
    """Prefer a new hook and syntax over differently ordered synonyms."""
    pending = rows[:]
    base = words(anchor)
    groups = ({"secret","hidden","forgotten","lost"},{"quiet","silent","still","solitude"},
              {"dreams","dream","daydream","reverie"},{"retreat","escape","getaway","hideaway"},
              {"memories","keepsake","diaries","postcard"})
    def hook(t):
        extra = words(t)-base
        return frozenset(next((str(i) for i,g in enumerate(groups) if w in g),w) for w in extra)
    while pending:
        used = {hook(t) for t in chosen}
        starts = [t.split()[0].casefold() for t in chosen]
        def key(r):
            t = r["title"]
            first = t.split()[0].casefold()
            return (hook(t) in used, starts.count(first)>=3,
                    -r["rank_points"]+5*starts.count(first))
        best = min(pending,key=key)
        pending.remove(best)
        if best["title"] in chosen or any(words(t)==words(best["title"]) for t in chosen):
            continue
        yield best
