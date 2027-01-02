"""Metadata-only comparisons for Avatar Backgrounds."""
import math
import re
from collections import Counter, defaultdict
from statistics import median
from background_creative_titles import _SCENE_NOUNS, LISTING_SUBJECTS
from background_niche import CATEGORY_WORDS, NOISE_WORDS
from background_ranking import words
from background_research import terms
from omega_metrics import days, trajectory, percentile

STYLE = set("neon pink blue retro cozy gothic dark cute dreamy vintage anime liminal pixel pastel fantasy kawaii aesthetic cyberpunk y2k".split())
IGNORE = CATEGORY_WORDS | NOISE_WORDS | {"from","on","your","me","by","into","or","cool","amazing","nice"}


def tokens(name):
    return (words(name) & terms(name))-IGNORE


def prepare(items, history, now, targets):
    for item in items.values():
        item["name"] = item["name"] or ""
        item["terms"] = tokens(item["name"])
        kind = (item["creator_type"] or "").lower()
        item["creator"] = (kind,item["creator_id"]) if kind in ("user","group") and item["creator_id"] else None
        item["own"] = item["creator"] == ("group",852118640)
        item["age"] = days(now,item["created_at"])
        item["stale"] = (item["fetched_at"] is None or not 0 <= (now-item["fetched_at"]).total_seconds() <= 172800)
        rows = history.get(item["id"],[])
        if item["created_at"] is not None:
            rows = [row for row in rows if row[0]>=item["created_at"]]
        item["growth"] = trajectory(rows,now,item["id"] in targets)


def balanced(rows, cap=2):
    counts = Counter()
    for r in rows:
        key = r["creator"]
        if counts[key]<cap:
            counts[key]+=1
            yield r


def rates(rows):
    return [r["growth"]["rate"] for r in rows if r["growth"]["rate"] is not None]


def independent(rows):
    known = [r for r in rows if r["creator"] and r["growth"]["rate"] is not None]
    return len(known)>=5 and len({r["creator"] for r in known})>=3


def center(values):
    return median(values) if values else None


def describe(target, notes, items, vis, learned, description_hint=""):
    name = target["name"]
    seq = re.findall("[a-z0-9]+",name.lower())
    title = target["terms"]
    notes_set = tokens(notes)
    focus = title | notes_set | tokens(description_hint)
    subjects = focus & _SCENE_NOUNS or focus & LISTING_SUBJECTS
    df = Counter(t for r in items.values() for t in r["terms"])
    # A generic style alone cannot establish a direct subject.
    core = subjects or set(sorted(focus-STYLE,key=lambda t:(df[t],t))[:2])
    if "titanic" in title and title & {"ocean","sea","atlantic"}:
        core={"titanic"}
    weights = {t:math.log((len(items)+1)/(1+df[t]))+1 for t in focus}
    from omega_identity import game, classify
    identity = game(notes) or game(name)
    peers, styles, portfolio, baseline = [], [], [], []
    for r in items.values():
        if r["id"]==target["id"]:
            continue
        match = r["terms"] & focus
        if r["own"]:
            if match & core:
                portfolio.append(r)
            continue
        if target["creator"] and r["creator"]==target["creator"]:
            continue
        baseline.append(r)
        if match & STYLE:
            styles.append(r)
        if identity and identity.subject:
            if classify(identity,r["name"])!=0:
                continue
        elif not match & core:
            continue
        near_age = (None not in (target["age"],r["age"]) and
                    abs(target["age"]-r["age"])<=max(3,target["age"]*.3) and
                    None not in (target["growth"]["span"],r["growth"]["span"]) and
                    abs(min(30,target["growth"]["span"])-min(30,r["growth"]["span"]))<=7)
        near_price = (None not in (r["price"],target["price"]) and not r["stale"]
                      and not target["stale"] and abs(r["price"]-target["price"])<=target["price"]*.1)
        labels = sorted(match & core)
        if match & STYLE:
            labels.append("style")
        if near_age:
            labels.append("age")
        if near_price:
            labels.append("price")
        similarity = sum(weights[t] for t in sorted(match))/max(1,sum(weights.values()))
        score = similarity + .15*near_age + .07*near_price + .05*(r["growth"]["rate"] is not None)
        peers.append(dict(r,match=labels,similarity=similarity,order=score))
    peers.sort(key=lambda r:(-r["order"],r["id"]))
    cohort = list(balanced(peers))
    known = [r for r in cohort if r["creator"] and r["growth"]["rate"] is not None]
    paired = [r for r in known if r["growth"]["prior"] is not None and r["growth"]["recent_n"]>=5]
    dist = sorted(rates(known))
    mid = center(dist) if independent(known) else None
    mad = center([abs(v-mid) for v in dist]) if mid is not None else None
    threshold = mid + max(1,2*mad) if mid is not None else None
    for r in cohort:
        g = r["growth"]
        if threshold is not None and g["rate"] is not None and g["rate"]>=max(1,threshold):
            if g["accel"] is not None and g["accel"]>=1 and g["recent_n"]>=5:
                r["match"].append("breakout")
            if g["sustained"]:
                r["match"].append("sustained")
    new = [r for r in peers if r["age"] is not None and r["age"]<7]
    newcomers = [r for r in known if r["age"] is not None and r["age"]<30]
    creators = Counter(r["creator"] for r in peers if r["creator"])
    share = max(creators.values())/len(peers) if creators else None
    totals = [r["favorite_count"] for r in peers if r["favorite_count"] is not None]
    concentration = max(totals)/sum(totals) if sum(totals) and len(totals)>=5 else None
    crowded = sum(r["similarity"]>=.8 for r in peers)
    labels = []
    if independent(paired):
        change = median(r["growth"]["accel"] for r in paired)
        current = median(rates(paired))
        labels.append("EXPANDING" if change>=.5 and current>0 else
                      "DECLINING" if change<=-.5 else "STABLE" if abs(change)<.5 else "MIXED")
        if len(new)>=3 and current>0 and change>=.5 and len(new)>=.25*len(peers):
            labels.append("EMERGING")
    else:
        change = None
        labels.append("UNDEROBSERVED" if peers else "UNKNOWN")
    if len(peers)>=10 and share and share>=.5:
        labels.append("HIGHLY CONCENTRATED")
    if crowded>=15 and crowded>=.6*len(peers):
        labels.append("SATURATED")
    prices = sorted(r["price"] for r in cohort if r["price"] is not None and not r["stale"])
    repeated = sorted(k for k,v in Counter(seq).items() if v>1 and len(k)>2)
    issues = []
    if not title & (_SCENE_NOUNS | LISTING_SUBJECTS) and not (identity and identity.subject and not identity.uncertain):
        issues.append("no recognized subject in title")
    if repeated:
        issues.append("repeats "+", ".join(repeated))
    if len(seq)>8 or len(name)>65:
        issues.append("long wording")
    if not title or set(seq)&{"best","cool","amazing","nice"}:
        issues.append("generic wording")
    if len(notes_set & _SCENE_NOUNS - title):
        issues.append("scene detail in notes missing from title")
    if sum(title==r["terms"] for r in peers)>=3:
        issues.append("same terms as multiple listings")
    desc = tokens(target.get("description"))
    adjacent = Counter(t for r in cohort for t in r["terms"]-focus if t in _SCENE_NOUNS|STYLE)
    keys = []
    for t in sorted(focus,key=lambda w:(w not in core,w in title,df[w],w))[:12]+[k for k in sorted(adjacent,key=lambda t:(-adjacent[t],t))[:20]]:
        subset = [r for r in peers if t in r["terms"]]
        sample = [p for p in balanced(subset) if p["creator"]]
        pairs = [r for r in sample if r["growth"]["accel"] is not None]
        ct = Counter(r["creator"] for r in subset if r["creator"])
        hits = [p for p in vis["profiles"] if t in tokens(p["query"]) and p["n"]]
        keys.append(dict(phrase=t,sample_matches=df[t],count=len(subset),weekly_n=len(rates(sample)),
                         median_week=median(rates(sample))*7 if independent(sample) else None,
                         change=median(r["growth"]["accel"] for r in pairs) if independent(pairs) else None,
                         share=max(ct.values())/len(subset) if ct else None, learned=t in learned,
                         kind="title" if t in title else "notes" if t in notes_set else "description" if t in focus else "peer only",
                         search=sum(p["n"] for p in hits),example=subset[0]["id"] if subset else None))
    # A keywordless panel does not establish shared search queries.
    same_queries = {p["query"] for p in vis["profiles"] if p["n"] and not p["default"]}
    overlap = sum(any(q in same_queries for q,*_ in vis["hits"].get(r["id"],[])) for r in peers)
    return dict(core=sorted(core),peers=cohort,portfolio=portfolio,supply=len(peers),new=len(new),
                newcomer=center(rates(newcomers)) if independent(newcomers) else None,
                market=center(rates(list(balanced(baseline)))),styles=len(styles),share=share,top=concentration,
                overlap=overlap if same_queries else None, crowded=crowded, paired=len(paired),change=change,
                labels=labels,dist=dist,median=mid,threshold=threshold,prices=prices,issues=issues,
                desc=sorted(desc & title) if desc else None, keywords=keys,
                pct=percentile(target["growth"]["rate"],dist) if mid is not None else None)
