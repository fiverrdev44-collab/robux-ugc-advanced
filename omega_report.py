"""Discord-safe text. No provider, database or HTTP dependencies at render time."""
import re
from statistics import median
from omega_metrics import DAY, days, percentile
from omega_store import snapshot


def clean(value, length=65):
    return re.sub(r"[^\w +.,'!?•&’:-]", " ", str(value or "")).strip()[:length] or "unknown"


def num(v, digits=2):
    return "?" if v is None else str(round(v,digits))


def date(t):
    return t.strftime("%Y-%m-%d %H:%M") if t else "unknown"


def link(item):
    return f"[{clean(item['name'])}](<https://www.roblox.com/catalog/{item['id']}>)"


def changes(r):
    current = snapshot(r)
    if not r["previous"]:
        return "First stored diagnosis."
    old = r["previous"][0]["report"]
    diffs = []
    for key in ("verdict","recent","rate","peer_median","price","name","champion"):
        a,b = old.get(key),current.get(key)
        if a!=b:
            def fmt(v):
                return num(v) if isinstance(v,(int,float)) else clean(v) if v else "unknown / none"
            diffs.append(f"{key.replace('_',' ')} {fmt(a)} → {fmt(b)}")
    prior = {tuple(row[:-1]):row[-1] for row in old.get("panels",[])}
    for row in current["panels"]:
        a,b = prior.get(tuple(row[:-1])),row[-1]
        if a and b and a!=b:
            diffs.append(f"{clean(row[0])} #{a} → #{b}")
    if current["last_sale"] and old.get("last_sale") and str(current["last_sale"])>old["last_sale"]:
        diffs.append("new linked purchase")
    return "Since last review · "+(", ".join(diffs) if diffs else "no material decision change")


def peer_line(p,r):
    g = p["growth"]
    hits = r["vis"]["hits"].get(p["id"],[])
    rate = g["rate"]
    own_rate = r["item"]["growth"]["rate"]
    price = r["item"]["price"]
    margin = f" · {rate-own_rate:+.2f}/day vs target" if None not in (rate,own_rate) else ""
    gap = f" ({p['price']-price:+})" if None not in (price,p["price"]) else ""
    placement = f" · {clean(hits[0][0],25)} #{hits[0][1]}/{hits[0][2]}" if hits else ""
    return (f"{link(p)} · {clean(p['creator_name'],28)} · {', '.join(p['match'])}\n"
            f"R$ {num(p['price'])}{gap} · {num(p['favorite_count'])}♥ · {num(p['age'],1)}d · "
            f"{num(rate)}♥/day{margin}{placement}")


def panel(p):
    status = f"#{p['latest']}" if p["latest"] else (
        "absent within page only" if p["absent"] else "not observed")
    return (f"{clean(p['query'])} · {clean(p['sort'])} · {clean(p['source'])} · depth {p['depth']} "
            f"· {date(p['stamp'])} {'· exact title' if p['exact'] else ''}\n"
            f"Latest {status} · best {num(p['best'])} · median {num(p['median'])} · "
            f"positions gained {num(p['movement'])} · SD {num(p['sd'])} · seen {p['n']}/{p['scans']} · "
            + (f"top 5/10/30 {p['first_page']}" if p.get("first_page") else f"top 10/25/50/100 {p['top'] or '?'}")
            + f" · filters {clean(p['filters'],120)}")


def title_block(r):
    """Show copy on first delivery even when a recovery test is ineligible."""
    drafts = r["options"]
    if not drafts:
        if r.get("naming_unavailable"):
            return ["Title ranking unavailable. Your listing data is below."]
        return ["**What does the background show?** Add a short factual detail to the same command, "
                f"like `!autopsy {r['item']['id']} rainy Tokyo street`, using your actual subject."]
    topic=r.get("topic") or {}
    heading="Best title to consider" if not r["active"] else "Future title idea · test in progress"
    lines=[f"**{heading}**",f"**{clean(drafts[0])}**"]
    if topic.get("source")=="description":
        lines.append("Based on the listing description. Confirm the subject first.")
    reason=next((x for x in r["signals"] if "peers " in x or "store items" in x or "top-ten" in x),None)
    if not reason:
        reason=", ".join(r["signals"][:2]) or "retains the listing subject"
    lines.append("Why · "+reason[:115])
    if len(drafts)>1:
        lines += [f"**{len(drafts)-1} alternatives**"] + [f"{i}. {clean(t)}" for i,t in enumerate(drafts[1:],1)]
    return lines


def launch_data(r):
    i,m,s=r["item"],r["market"],r["sales"]
    g=i["growth"]
    current=i["favorite_count"]
    if g["last"] and (current is None or not i["fetched_at"] or g["last"]>=i["fetched_at"]):
        current=g["total"]
    facts=[f"R$ {num(i['price'])} · {num(current)} favorites · {g['n']} snapshot"+("" if g["n"]==1 else "s")]
    if s["n"]:
        facts.append(f"Linked purchases · {s['n']} observed · {num(s['windows'][1]['n'])} in 24h · verified net subtotal R$ {num(s['net'])}")
    else:
        facts.append("No eligible linked purchases found. Sales coverage is incomplete.")
    observed=next(((d,g["windows"][d]) for d in (7,3,1) if d in g["windows"]),None)
    if observed:
        _,w=observed
        facts.append(f"Favorites {w['delta']:+} over {w['span']:.1f}d ending {date(w['end'])} UTC")
    elif g["n"]>=2:
        facts.append(f"Favorites {g['observed_delta']:+} across {g['span']*24:.1f} observed hours")
    elif i["age"] is not None and i["age"]<14:
        facts.append("Growth needs a second dated count.")
    else:
        facts.append("Growth unavailable. Too few dated counts.")
    if m["supply"]:
        facts.append(f"{m['supply']} related listings · {m['new']} created in 7d · {m['crowded']} close titles")
        if m["median"] is not None:
            facts.append(f"Peer median {m['median']:+.2f} favorites/day over 7d (n={len(m['dist'])})")
        if m["peers"]:
            peer=m["peers"][0]
            facts.append(f"Closest · {link(peer)} · {num(peer['favorite_count'])} favorites")
    else:
        facts.append("No direct competitors identified in stored listings.")
    topic=r.get("topic")
    if topic:
        key=next((k for k in m["keywords"] if k["phrase"]==topic["anchor"]),None)
        if key:
            facts.append(f"‘{key['phrase']}’ appears in {key['sample_matches']} stored titles. This counts supply.")
    return facts


def sections(r,quick=False,comparison=None):
    i,s,m,v,d = (r[k] for k in ("item","sales","market","vis","decision"))
    g,now = i["growth"],r["now"]
    week = s["windows"][7]
    peers = m["peers"]
    profiles = v["profiles"]
    best = next((p for p in profiles if p["n"] and not p["default"]),None)
    position = (f"{clean(best['query'],32)} best #{best['best']}/{best['depth']} · latest {num(best['latest'])}"
                if best else "no observed search hit")
    status = {True:"cooldown", False:"no active persisted cooldown", None:"cooldown unknown"}[r["deferred"]]
    if r["champion"]:
        action = "Test the top title alone for 14 days. See Recovery for tracking."
    elif r["active"]:
        action = f"Finish experiment #{r['active']['id']} before changing anything else."
    elif d["verdict"]=="TOO_EARLY":
        action = f"Review performance on {i['created_at']+14*DAY:%d %b} (day 14)."
        if r["options"]:
            action = "Choose the most accurate wording now. "+action
    elif d["verdict"]=="INSUFFICIENT_DATA":
        action = "Review wording now. Performance needs more observations."
    elif d["verdict"]=="SCALE" and r["ideas"]:
        idea = r["ideas"][0]
        action = f"Keep this listing. Explore **{' '.join(m['core'])} + {idea['phrase']}** next."
    elif d["verdict"]=="DECLINING":
        action = "Check for missing sales notifications before editing."
    elif d["verdict"]=="UNDEREXPOSED":
        action = "Check placement again on the same search before renaming."
    elif d["verdict"]=="RETIRE_CANDIDATE":
        action = "Pause work on variants and review the previous tests."
    else:
        action = "Keep the current title." if not m["issues"] else "Hold changes for now."
    young = d["verdict"]=="TOO_EARLY"
    label = "NEW LISTING" if young else d["verdict"]
    age = (f"{i['age']*24:.1f} hours" if i["age"] is not None and i["age"]<1
           else f"{num(i['age'],1)} days")
    summary = ["**VANTA 73  |  AUTOPSY**",link(i),f"**{label}** · {age} old"]
    if not quick:
        summary += title_block(r)
    if not young:
        summary.append(d["why"])
    summary.append(f"**Next step** · {action}")
    if not young:
        summary.append(f"Suggested recheck · {now+DAY:%d %b %Y} · {d['confidence']} evidence")
    if r.get("rights"):
        summary.append("Named game concept · confirm commercial rights before use.")
    summary += ["**Listing and market data**"]
    if young or not d["reliable"]:
        summary.extend(launch_data(r))
    else:
        summary.extend([
            f"R$ {num(i['price'])} · {num(g.get('total',i['favorite_count']))} favorites · {d['confidence']} evidence",
            f"Linked purchases (7d) · {num(week['n'])} vs {num(week['previous']['n'])} prior · lifetime observed {num(s['n'])}",
            f"Favorite change (7d) · {num(g['windows'].get(7,{}).get('delta'))} · {num(g['rate'])}/day vs {num(m['median'])}/day for peers (n={len(m['dist'])})"])
    summary += [f"Search sample · {position}",f"Latest snapshot · {date(g['last'])} UTC"]
    if not g["last"]:
        summary[-1]=f"Inventory checked {date(i['fetched_at'])} UTC · no dated favorite snapshots"
    if i["stale"] or r["deferred"] is not False:
        summary.append(f"Inventory {date(i['fetched_at'])} UTC {'· STALE' if i['stale'] else ''} · {status}")
    if comparison:
        j = comparison["item"]
        summary += [f"**Compared with** {link(j)} · {comparison['decision']['verdict']}",
            f"{num(j['growth']['rate'])}♥/day · {num(j['age'],1)}d · R$ {num(j['price'])} · "
            f"shared terms {clean(' '.join(sorted(i['terms']&j['terms'])))}"]
    if not quick:
        if m["issues"] and r["champion"]:
            summary.append("Current wording · "+", ".join(m["issues"])[:120])
        if r.get("confirm_id"):
            summary.append(f"Listing matches proposal #{r['confirm_id']}. If you applied it now, confirm with !applied {r['confirm_id']}.")
        if r["previous"]:
            summary.append(changes(r)[:160])
    summary.append("? = unknown · Purchases may be incomplete · CTR unavailable · No listing edits.")
    pages = {"Overview":summary}
    if quick:
        return pages
    evidence = [f"ID {i['id']} · {d['maturity']} · R$ {num(i['price'])} · {num(g.get('total',i['favorite_count']))} favorites",
        f"Growth percentile {num(m['pct'])} · {g['recent_n']} recent samples · inventory {date(i['fetched_at'])} UTC · {status}",
        f"**Evidence · UTC** · created {date(i['created_at'])} · ledger published {date(i['published_at'])}",
        f"First snapshot {date(r['first'])} · {g['n']} valid samples in 62d · span {num(g['span'],1)}d",
        f"Reported update {date(i['updated_at'])} (field changed unknown) · last observed gain {date(g['last_growth'])}",
        f"Latest linked sale {date(s['last'])} · inactive {num(days(now,s['last']),1)}d · median interval {num(s['gap'])}d",
        f"Events/day since earliest linked record {num(s['rate'])} · peak UTC day share {num(s['peak'])}",
        f"Verified net subtotal R$ {num(s['net'])} ({s['priced']} priced) · inferred combined R$ {num(s['inferred'])}.",
        "Regional amounts vary. Individual 40/60 payouts, total proceeds and profit cannot be inferred. Only unique completed transactions with group and ID evidence count. Missing events remain unknown."]
    for days_,w in s["windows"].items():
        f = g["windows"].get(days_,{})
        evidence.append(f"{days_}d · events {num(w['n'])} vs {num(w['previous']['n'])} prior · Δ/day {num(w['change'])} "
                        f"· active days {num(w['days'])} · verified subtotal {num(w['net'])} vs {num(w['previous']['net'])} · "
                        f"♥ {num(f.get('delta'))} over {num(f.get('span'))}d")
    evidence += [f"Weekly rate change {num(g['accel'])}♥/day · positive intervals {num(g['positive'])}% · measured at latest snapshot",
                 f"Growth percentile = 100 × (slower + half tied) / {len(m['dist'])}, equal listing weight, max two per creator. Moderate evidence requires five fresh rates and three creators.",
                 f"Title {len(i['name'])} characters · {', '.join(m['issues']) or 'no rule flags'} · description overlap {m['desc'] if m['desc'] is not None else 'unknown'}"]
    if young:
        evidence.append("The 14-day minimum applies to performance judgments. Titles are editorial suggestions, with no sales forecast.")
    for h in d["hypotheses"]:
        evidence.append(f"**Hypothesis · {h['label']} ({h['level']})**\n{h['fact']}. Counterpoint — {h['counter']}. "
                        f"Missing {h['missing']}. {h['test']}. Weaker if {h['weakens']}.")
    pages["Evidence"]=evidence + (r["scenarios"] or ["Insufficient comparable history for scenarios."])
    competitive = [f"**{' / '.join(m['labels'])}** · {', '.join(m['core']) or 'no reliable subject'} · {m['supply']} direct · {m['styles']} style matches",
        f"{m['new']} created in 7d · younger than 30d median {num(m['newcomer'])}/day · {m['crowded']} close titles · query overlap {num(m['overlap'])}",
        f"Top creator supply fraction {num(m['share'])} · leading share of recorded favorites {num(m['top'])}",
        f"Market baseline {num(m['market'])}♥/day · peer median {num(m['median'])} · paired change {num(m['change'])} (n={m['paired']})"]
    if m["dist"]:
        dist=m["dist"]
        competitive.append(f"Middle half {num(dist[len(dist)//4])} to {num(dist[3*len(dist)//4])}/day · "
                           f"{sum('breakout' in p['match'] for p in peers)} breakout flags · {sum('sustained' in p['match'] for p in peers)} sustained")
    prices = m["prices"]
    if prices:
        competitive.append(f"Prices R$ {min(prices)}–{max(prices)} · median {median(prices)} · n={len(prices)} · same {prices.count(i['price']) if i['price'] is not None else '?'} · percentile {num(percentile(i['price'],prices))}")
        if len(prices)>=5 and min(prices)==max(prices):
            competitive.append("Standardized prices offer little diagnostic information.")
    if not prices:
        competitive.append("No fresh comparable prices.")
    competitive += ["Regional prices and floors can differ. Competitor purchases unknown. Supply is not demand.",
                    "Recent price changes · "+(", ".join(f"{t:%m-%d} {a}→{b}" for t,a,b in g["prices"][-4:]) or "none recorded"),
                    "**Closest five**"]
    for index,p in enumerate(peers[:20]):
        if index==5:
            competitive.append("**Further matches**")
        competitive.append(peer_line(p,r))
    pages["Competitors"]=competitive
    keywords = ["**Keyword evidence** · supply / direct matches · sample size · weekly median · change/day · leading creator fraction · sampled hits",
                "Order favors literal subjects and relevant missing details. Peer-only terms are research leads, never automatic tags."]
    principal = [k["phrase"] for k in m["keywords"] if k["kind"]!="peer only"][:3]
    if principal:
        keywords.append("Prioritize accurate terms · "+" / ".join(principal))
        if len(principal)>1:
            keywords.append("Long-tail check · "+" ".join(reversed(principal))+" background")
    for k in m["keywords"]:
        keywords.append(f"{k['phrase']} · {k['kind']} {'· scanner term' if k['learned'] else ''} · {k['sample_matches']}/{k['count']} · "
                        f"n={k['weekly_n']} · {num(k['median_week'])}♥ · {num(k['change'])} · {num(k['share'])} · {k['search']} hits")
    keywords += [f"**Sampled visibility** · {v['seen']} search queries · {dict(v['counts']) or 'no relevant scans in sample'}",
                 "Completed panel samples only. Deeper positions, unsampled queries and personalized placement unknown. Positive movement means improvement."]
    pages["Keywords"]=keywords+[panel(p) for p in profiles[:20]]
    titles = [f"Current · {clean(i['name'])}",action,", ".join(m["issues"]) or "No clear wording weakness.",
              "Only use a title if it describes the product. New wording can lose existing matches. Keep price and promotion stable.",
              f"Grounded alternatives · overlap with sampled titles · {' / '.join(r['signals']) or 'limited phrase evidence'}"]
    if r["options"]:
        from background_ranking import words
        titles.append("Alternatives exclude your current wording, previously closed tests and observed duplicates. Keep the current title unless the diagnosis supports a change.")
        old,new = words(i["name"]),words(r["options"][0])
        for label,terms in [("Retained",old & new),("Added",new-old),("Removed",old-new)]:
            if terms:
                titles.append(label+" · "+clean(", ".join(sorted(terms))))
    if r["champion"]:
        titles.append(f"Test rationale · retains the setting and addresses {', '.join(m['issues'])}. "
                      f"Peer growth median {num(m['median'])}♥/day. Low confidence in any uplift. Use the Recovery panel to measure.")
    for j,t in enumerate(r["options"],1):
        signals,ratio = r["details"][t]
        titles.append(f"{j}. {clean(t)} · {ratio:.0%} overlap · {' / '.join(signals) or 'editorial'}")
    if r.get("naming_unavailable"):
        titles.append("Naming unavailable. Diagnostic evidence is still usable.")
    elif len(r["options"])<r.get("requested",11):
        titles.append("Insufficient distinct validated names. Add concise, factual setting notes.")
    pages["Titles"]=titles
    recovery = [d["why"],action]
    if r["active"] and r["active"]["rec_type"]!="omega_title":
        recovery.append("Finish the existing experiment on its original schedule before further changes.")
    elif r["champion"] or r["active"]:
        start = (r["active"] or {}).get("applied_at") or now
        recovery += [f"Day 0 · baseline {num(g['rate'])}♥/day this week, {num(week['n'])} linked events. "
                     f"After the single manual change use !applied {r['rec_id']}." if r["rec_id"] else "Keep the active test isolated.",
                     "Days 1–3 · observe identical panels. Days 4–7 · check direction without a verdict.",
                     f"Days 8–14 · review by {start+14*DAY:%Y-%m-%d} if started on {start:%Y-%m-%d}. Use !experiments.",
                     "Compare change in daily favorites over adjacent 14d periods against at least three stable controls. Six samples per period. Linked events are secondary.",
                     "Stop interpretation on overlap, promotion or price change. Consider reversal after a weaker result, hold if stronger, extend observations if inconclusive. Association only.",
                     "Candidate controls · "+(", ".join(link(c) for c in r["controls"]) or "insufficient")]
    else:
        recovery.append("Preserve the baseline. Review after another week of observations.")
    recovery.append("**Variant research** · adjacent terms on growing peers. Shared subject suggests potential audience overlap. Demand unknown.")
    if not r["ideas"]:
        recovery.append("No additional growing subgroups met the evidence minimum.")
    for k in r["ideas"][:8]:
        recovery.append(f"{k['lane']} · {' '.join(m['core'])} + {k['phrase']} · {k['count']} competing titles · {num(k['median_week'])}♥ weekly median · "
                        f"n={k['weekly_n']} · exploratory · <https://www.roblox.com/catalog/{k['example']}>")
    pages["Recovery"]=recovery
    history = [changes(r),"**Recorded interventions** · only !applied confirms an Omega test"]
    for row in r["ledger"][:10]:
        outcome=row["outcome"] if isinstance(row["outcome"],dict) else {}
        history.append(f"#{row['id']} · {row['status']} · {clean(row['recommended_name'])} · applied {date(row['applied_at'])} · due {date(row['measure_at'])} "
                       f"· {outcome.get('result','unscored')} · controls {num(outcome.get('control_n'))} · "
                       f"linked {num(outcome.get('before_linked'))} → {num(outcome.get('after_linked'))}")
        if row["rec_type"]=="omega_title" and outcome:
            advice={"stronger":"Keep and recheck","weaker":"Consider reverting","inconclusive":"Extend observation or redesign"}
            history.append(f"Change {num(outcome.get('change'))} vs controls {num(outcome.get('control_change'))}♥/day. "
                           f"{advice.get(outcome.get('result'),'Review evidence')}. Association only.")
    for row in r["previous"]:
        old=row["report"]
        history.append(f"{date(row['recorded_at'])} · {old['verdict']} · {old['confidence']} · {num(old['rate'])}♥/day · {clean(old['champion'])}")
    history.append(f"Similar store listings {len(m['portfolio'])} · overlap alone cannot establish displacement.")
    history.extend(link(p) for p in m["portfolio"][:5])
    if r.get("learned"):
        n,wins,losses=r["learned"]
        history.append(f"{n} eligible measured changes · additions seen on stronger outcomes {wins or 'none'} · weaker {losses or 'none'}. Associations only.")
    history.append("30d verified-net sellers aged 30d+ · current names only. Selection excludes non-sellers.")
    for term,n,units,active in r["portfolio"]:
        history.append(f"{term} · {n} products · median {units} priced sales over {active} active days")
    pages["History"]=history
    return pages
