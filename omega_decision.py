"""Policy thresholds describe observed samples. They are not predictive probabilities."""
from collections import Counter
from statistics import median
from omega_metrics import days

RECOVERY = {"RECOVERY_CANDIDATE","REPOSITION","STAGNATING","UNDEREXPOSED","DECLINING"}


def maturity(age):
    if age is None:
        return "UNKNOWN"
    return ("INITIAL","EARLY","DEVELOPING","OBSERVATION","ESTABLISHED","MATURE")[
        sum(age>=n for n in (1,3,7,14,30))]


def diagnose(item, sales, market, vis, now, active=False, failed=0, deferred=False):
    g = item["growth"]
    s = sales["windows"][7]
    n, old = s["n"], s["previous"]["n"]
    age = item["age"]
    pct = market["pct"]
    reliable = (g["prior"] is not None and g["recent_n"]>=6 and
                g["span"]>=13.25 and not item["stale"])
    fast = (reliable and g["rate"]>=max(2,market["threshold"] or 2)
            and g["accel"]>=1 and pct is not None and pct>=75)
    strong = n and n>=5 and s["days"]>=3 and old and old>=3 and s["previous"]["days"]>=2
    decline = n and old and old>=6 and n<=old/2 and s["previous"]["days"]>=3
    returned = n and old and n>=max(4,old*2) and s["days"]>=3
    below = pct is not None and pct<=25 and market["median"]>0
    confidence = "Moderate" if reliable else "Low"
    if age is None:
        verdict, why = "INSUFFICIENT_DATA","Creation time is unknown. A fetch date cannot establish maturity."
    elif age<14:
        verdict, why = "TOO_EARLY","Performance is provisional until day 14. Title drafts are available independently of age."
    elif not reliable:
        verdict, why = "INSUFFICIENT_DATA","Need fresh metadata and two comparable weeks with at least six samples."
    elif active:
        verdict, why = "MONITOR","An intervention is in progress. Avoid overlapping changes."
    elif deferred and (decline or g["rate"]<=0 and not strong and not returned):
        verdict, why = "MONITOR","Collection is incomplete. Recheck after a completed scan before intervening."
    elif decline:
        verdict, why = "DECLINING","Linked events fell by at least half between observed weeks. Check reporting gaps first."
    elif returned:
        verdict, why = "RECOVERING","Linked events rebounded across several days. Preserve the current listing."
    elif strong and n>=old and s["peak"]<=.5:
        verdict, why = "SCALE","Repeated linked purchases across both weeks support testing one adjacent concept."
        confidence = "High" if pct is not None and pct>=50 else "Moderate"
    elif strong or (n and n>=3 and s["days"]>=3):
        verdict, why = "HEALTHY","Multiple recent buying days support keeping the listing."
    elif fast:
        verdict, why = "BREAKOUT","Favorites accelerated above comparable growth. Purchases need separate evidence."
    elif g["rate"]>=1 and g["prior"]<=0:
        verdict, why = "RECOVERING","Favorite growth resumed after a flat or negative week."
    elif deferred and (g["rate"]<=0 or below):
        verdict, why = "MONITOR","Collection is deferred. Recheck after a completed scan before intervening."
    elif n or (g["rate"]>0 and not below):
        verdict, why = "MONITOR","Some activity is visible. Evidence for scaling or changing the listing is weak."
    elif vis["loss"] and not any(p["fresh"] and p["latest"] and not p["default"] for p in vis["profiles"]):
        verdict, why = "UNDEREXPOSED","Previously observed placement disappeared from repeated equivalent pages. Check the same query again."
    elif (failed>=2 and age>=90 and g["flat"] and g["span"]>=59 and g["n"]>=40
          and below and sales["last"] and days(now,sales["last"])>60):
        verdict, why = "RETIRE_CANDIDATE","Two measured setbacks and persistent relative weakness justify pausing further investment. Review manually."
    elif below and market["issues"]:
        verdict, why = "RECOVERY_CANDIDATE","Comparable listings grew faster and the title has a specific weakness."
    elif "SATURATED" in market["labels"] and g["rate"]<=0:
        verdict, why = "REPOSITION","Many listings share the same terms. Look for one accurate distinction."
    elif g["flat"]:
        verdict, why = "STAGNATING","The measured favorite count stayed flat across two weeks. Check visibility and sales coverage."
    else:
        verdict, why = "MONITOR","The signals are mixed. Collect another comparable week."
    hypotheses = []
    def add(label, fact, counter, missing, test, weakens, level="Low"):
        hypotheses.append(dict(label=label,fact=fact,counter=counter,missing=missing,
                               test=test,weakens=weakens,level=level))
    if not reliable or age is None or age<14 or deferred:
        add("Observation limits",why if not reliable or age is None or age<14 else "Scanner deferred",
            "Individual positive observations remain usable","continuous coverage",
            "Repeat the same panels after cooldown","two complete weeks confirm the pattern","High")
    if reliable and age is not None and age>=14:
        if decline or returned or strong:
            add("Purchase frequency changed" if decline or returned else "Recurring purchases",
                f"{n} linked this week vs {old} prior","Notification coverage may vary",
                "independent order reconciliation","Compare the next seven days",
                "the next window reverses the pattern","Moderate")
        if vis["loss"] and not deferred:
            add("Reduced sampled exposure","Two comparable pages missed a previous hit",
                "Other queries and deeper results may still show it","impressions",
                "Repeat those queries at equal depth","placement returns")
        if below:
            add("Listing trails growing peers",f"Growth percentile {pct} vs positive peer median",
                "Creator audiences and promotion differ","exposure and promotion history",
                "Track matched untreated listings","gap closes without a change","Moderate")
        if market["issues"] and verdict in RECOVERY:
            add("Wording may obscure the subject",", ".join(market["issues"]),
                "Literal terms may already match buyers","search intent",
                "Test one grounded name for 14 days","no relative improvement")
        if "HIGHLY CONCENTRATED" in market["labels"]:
            add("Creator concentration",f"Leading creator has {market['share']:.0%} of sampled supply",
                "Supply share is not buyer share","traffic by creator",
                "Compare entrants across other creators","new arrivals grow broadly")
        if "DECLINING" in market["labels"]:
            add("Niche slowdown",f"Median rate change {market['change']:+.2f} per day",
                "Seasonality and sampling may explain it","longer seasonal history",
                "Repeat paired cohort comparison","cohort rebounds")
        if fast or g["flat"]:
            add("Accelerating interest" if fast else "Favorite plateau",f"{g['rate']:.2f} favorites/day",
                "Favorites do not measure purchases","buyer exposure",
                "Track favorites and linked events separately","next week reverses","Moderate")
    if verdict=="INSUFFICIENT_DATA":
        confidence="Insufficient"
    if active:
        hypotheses=[h for h in hypotheses if h["label"]!="Wording may obscure the subject"]
    return dict(verdict=verdict,why=why,confidence=confidence,hypotheses=hypotheses,
                maturity=maturity(age),reliable=reliable)


def scenarios(points, market):
    """Walk forward on disjoint weekly endpoints. Compare persistence to no change."""
    from omega_metrics import interval, DAY
    if not points:
        return []
    recent = max(t for t,_ in points)
    weeks = [interval(points,recent-i*7*DAY,7) for i in range(8)]
    pairs = [(a["rate"],b["rate"]) for a,b in zip(weeks,weeks[1:])
             if a and b and a["start"]==b["end"]]
    out = []
    if len(pairs)>=4 and weeks[0]:
        mae = sum(abs(y-x) for y,x in pairs)/len(pairs)
        flat = sum(abs(y) for y,_ in pairs)/len(pairs)
        out.append(f"Prior-week vs flat mean absolute error {mae:.2f} vs {flat:.2f} favorites/day across {len(pairs)} forward steps.")
        rates = sorted(y for y,_ in pairs)
        out.append(f"Earlier observed daily range {rates[0]:+.2f} to {rates[-1]:+.2f}. "
                   f"Lower quartile {rates[len(rates)//4]:+.2f}.")
        if mae<flat:
            out.append(f"If pace held, {weeks[0]['rate']:+.2f}/day vs 0 if flat. Descriptive only.")
    recovered = [p["growth"]["rate"] for p in market["peers"] if p["growth"]["prior"] is not None
                 and p["growth"]["prior"]<=0 and p["growth"]["rate"]>0]
    if len(recovered)>=5:
        out.append(f"Among {len(recovered)} peers rebounding from flat or worse, median {median(recovered):+.2f}/day. Selected successes only.")
    return out
