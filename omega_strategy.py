"""Reuse the shared PR 78 naming pipeline, with no model or network transport."""
from collections import Counter, defaultdict
from functools import lru_cache
import json
import re
from statistics import median
from background_intelligence import _is_untrusted_instruction
from background_creative_titles import _SCENE_NOUNS, creative_title_issues
from background_ranking import words, diverse_order
from background_review import build_multi_pass_review
from omega_metrics import DAY, days
from omega_decision import RECOVERY
from omega_market import tokens, STYLE


@lru_cache(maxsize=32)
def ranked(evidence):
    # Fingerprint includes public sample, scene and aggregate store evidence.
    args = json.loads(evidence)
    review = build_multi_pass_review({"creator_notes_only":True},None,args["scene"],
        args["live"],None,None,background_market=args["market"],research=args["research"])
    return review.get("scored",[])


def store_patterns(data, item):
    signed = Counter()
    themes = defaultdict(list)
    now = data["now"]
    for iid, events in data["events"].items():
        r = data["items"].get(iid)
        if not r or not r["own"] or iid==item["id"] or r["age"] is None or r["age"]<30:
            continue
        recent = [t for t,a,s in events if t>now-30*DAY and s=="verified_net" and a and a>0]
        if not recent:
            continue
        signed.update(r["terms"])
        for k in sorted(r["terms"] & (_SCENE_NOUNS|STYLE)) + [f"{len(r['name'].split())} words"]:
            themes[k].append((len(recent),len({t.date() for t in recent})))
    summary = [(k,len(v),median(n for n,_ in v),median(d for _,d in v))
               for k,v in themes.items() if len(v)>=3]
    return signed, sorted(summary,key=lambda t:(-t[3],-t[2],t[0]))[:5]


def title_clarity(name, anchor, scene):
    """Editorial tie-breaker for short previews. Never an estimate of clicks."""
    parts = re.findall("[a-z0-9]+",name.casefold())
    if anchor not in parts:
        return 0, []
    early = parts.index(anchor)<3
    distinctive = (words(scene)-{anchor}) & set(parts[:4])
    points = (3 if early else 0) + min(4,2*len(distinctive))
    reasons = ["setting in first three words"] if early else []
    if distinctive:
        reasons.append("keeps " + " / ".join(sorted(distinctive)))
    return points,reasons


def strategy(r,data,notes):
    item,m = r["item"],r["market"]
    signed,patterns = store_patterns(data,item)
    r["portfolio"] = patterns
    verdict = r["decision"]["verdict"]
    controls = [p for p in m["peers"] if p["creator"] and "age" in p["match"] and
                "price" in p["match"] and p["growth"]["prior"] is not None]
    seen = set()
    for p in controls:
        if p["creator"] not in seen and len(r["controls"])<5:
            r["controls"].append(dict(id=p["id"],name=p["name"],price=p["price"]))
            seen.add(p["creator"])
    strong = verdict in ("SCALE","HEALTHY","BREAKOUT")
    if strong and m["median"] is not None:
        for k in m["keywords"]:
            if k["kind"]=="peer only" and k["median_week"] is not None and k["median_week"]>0:
                r["ideas"].append(k)
        r["ideas"].sort(key=lambda k:(-k["median_week"]/(1+k["count"]),k["phrase"]))
        environments = [k for k in r["ideas"] if k["phrase"] in _SCENE_NOUNS][:5]
        adjacent = [k for k in r["ideas"] if k not in environments][:3]
        r["ideas"] = [dict(k,lane="Setting" if k in environments else "Series") for k in environments+adjacent]
    if _is_untrusted_instruction(item["name"]) or _is_untrusted_instruction(notes):
        return
    focus = tokens(notes) | item["terms"]
    literal = re.findall("[a-z0-9]+",(notes+" "+item["name"]).casefold())
    anchors = [w for w in literal if w in focus & _SCENE_NOUNS]
    if not anchors:
        return
    anchor = anchors[0]
    modifiers = [w for w in literal
                 if w in focus and w!=anchor and w.isalpha() and w not in _SCENE_NOUNS
                 and w not in {"want","more","need","make","like","about","look","looks","show","has","this","that","is","please","not","no","without","new","better","title","change","rename","selling"}]
    scene = " ".join(list(dict.fromkeys(modifiers))[:2]+[anchor])
    sample = [dict(asset_id=p["id"],asset_type_id=92,name=p["name"],creator_type=p["creator_type"],
                   creator_id=p["creator_id"]) for p in m["peers"][:30]]
    names = sorted({p["name"] for p in data["items"].values() if anchor in p["terms"]})
    checks = [dict(status="ok",positions={str(i):[pos,None] for i,pos in (row["positions"] or {}).items()
                                          if pos and row["results_seen"] and 1<=pos<=row["results_seen"]})
              for row in data["runs"] if row["status"]=="completed" and anchor in tokens(row["query"])]
    live = dict(ok=True,background_sample=sample,observed_names=names,search_checks=checks)
    angles = [k for k in m["keywords"] if k["kind"]!="peer only"]
    ev = dict(scene=scene,live=live,market=dict(status="ok",angles=angles),
              research=dict(sales_words={t:n for t,n in signed.items() if t in focus and n>=2}))
    ranked_rows = ranked(json.dumps(ev,sort_keys=True))
    eligible = [x for x in data["ledger"] if x["rec_type"]=="omega_title" and x["status"]=="measured"
                and x.get("application_status")=="creator_reported" and not x["contaminated"] and (x["outcome"] or {}).get("result") in ("stronger","weaker")]
    wins = Counter()
    losses = Counter()
    for x in eligible:
        tally = wins if x["outcome"]["result"]=="stronger" else losses
        tally.update(tokens(x["recommended_name"])-tokens(x["baseline_name"]))
    r["learned"] = (len(eligible),wins.most_common(3),losses.most_common(3))
    excluded = {frozenset(words(x["recommended_name"])) for x in r["ledger"]
                if x["status"] in ("ignored","measured","superseded")}
    chosen, pool = [], []
    for row in ranked_rows:
        name = row["title"]
        w = words(name)
        if (anchor not in w or frozenset(w) in excluded or
                creative_title_issues(name,scene,notes) or len(name)>65):
            continue
        # Tie-break with grounded terms only. A learned keyword is not volume.
        delta = sum(1 for k in angles if k["phrase"] in w and k["learned"])
        delta += sum(max(-2,min(2,wins[t]-losses[t])) for t in w if wins[t]+losses[t]>=3)
        clarity, reasons = title_clarity(name,anchor,scene)
        signals=reasons+list(row["signals"])
        if delta:
            signals.append(f"scanner / outcome adjustment {delta:+}")
        pool.append(dict(row,signals=signals,rank_points=row["rank_points"]+delta+clarity))
    pool.sort(key=lambda x:(-x["rank_points"],x["title"]))
    pending = r["pending"]
    if pending and pending["rec_type"]=="omega_title" and any(x["title"]==pending["recommended_name"] for x in pool):
        chosen.append(pending["recommended_name"])
    for row in diverse_order(pool,chosen,scene):
        if len(chosen)>=11:
            break
        chosen.append(row["title"])
    r["options"]=chosen
    r["details"]={x["title"]:(x["signals"],round(x["overlap"]["ratio"],2)) for x in pool}
    if not chosen:
        return
    r["signals"]=r["details"][chosen[0]][0]
    if (item["own"] and verdict in RECOVERY and m["issues"] and not r["active"]
            and r["deferred"] is False and item["price"] is not None and m["median"] is not None
            and (not pending or pending["rec_type"]=="omega_title" and pending["recommended_name"]==chosen[0]
                 and pending["baseline_name"]==item["name"] and pending["baseline_price"]==item["price"])
            and not any(x["applied_at"] and x["applied_at"]>r["now"]-14*DAY for x in r["ledger"])):
        r["champion"]=chosen[0]
