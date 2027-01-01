"""Pure evidence functions. Dates are UTC, periods are open-left and closed-right."""
from collections import Counter, defaultdict
from statistics import median, pstdev
from datetime import timedelta
import json

WINDOWS = (1, 3, 7, 14, 30)
DAY = timedelta(days=1)


def days(end, start):
    if start is not None and end >= start:
        return (end - start) / DAY


def percentile(value, population):
    if value is not None and len(population) >= 5:
        return round(100 * (sum(x < value for x in population)
                            + .5 * population.count(value)) / len(population))


def interval(points, end, length):
    """Sorted newest first. Never extrapolate from the nearest unrelated snapshot."""
    tolerance = min(.75, length / 4) * DAY
    if not points:
        return
    def near(t):
        return min(points, key=lambda p: abs(p[0] - t))
    b, a = near(end), near(end - length * DAY)
    if abs(b[0] - end) <= tolerance and abs(a[0] - (end - length * DAY)) <= tolerance:
        span = days(b[0], a[0])
        if span:
            delta = b[1] - a[1]
            return dict(delta=delta, span=span, rate=delta / span, start=a[0], end=b[0])


def trajectory(rows, now, full=False):
    points = sorted({t: v for t, v, _ in rows if t <= now and v is not None and v >= 0}.items(),
                    reverse=True)
    out = dict(n=len(points), last=None, lag=None, span=None, rate=None, prior=None,
               accel=None, windows={}, recent_n=0, prices=[], positive=None, flat=False,
               last_growth=None, sustained=False)
    if not points:
        return out
    end = points[0][0]
    out.update(last=end, lag=days(now, end), span=days(end, points[-1][0]), total=points[0][1],
               observed_delta=points[0][1]-points[-1][1] if len(points)>1 else None)
    for d in WINDOWS if full else (7,):
        period = interval(points, end, d)
        if period:
            out["windows"][d] = period
    week = out["windows"].get(7)
    prior = interval(points, end - 7 * DAY, 7)
    recent = [p for p in points if p[0] >= end - 14 * DAY]
    changes = [(b[0], b[1]-a[1]) for b, a in zip(recent, recent[1:])]
    out["recent_n"] = len(recent)
    if week and out["lag"] <= 2:
        out["rate"] = week["rate"]
        if prior:
            out.update(prior=prior["rate"], accel=week["rate"]-prior["rate"])
            out["flat"] = len(recent) >= 6 and all(v == 0 for _, v in changes)
        if len(changes) >= 3:
            out["positive"] = round(100 * sum(v > 0 for _, v in changes)/len(changes))
        if prior and prior["rate"] > 0 and week["rate"] > 0:
            older = interval(points, end - 14 * DAY, 14)
            out["sustained"] = bool(older and older["rate"] > 0 and len(points) >= 12)
    if full:
        out["last_growth"] = next((b[0] for b,a in zip(points,points[1:]) if b[1]>a[1]), None)
        prices = sorted((t,p) for t,_,p in rows if p is not None and t<=now)
        out["prices"] = [(b[0],a[1],b[1]) for a,b in zip(prices, prices[1:]) if a[1]!=b[1]]
    return out


def commerce(events, now, since=None):
    """Events prefiltered by asset, transaction uniqueness, date and status in SQL.
    An empty list cannot establish zero business activity. No price reconstruction.
    """
    events = sorted((e for e in events if e[0]<=now and (not since or e[0]>=since)),
                    key=lambda e:e[0])
    stamps = [t for t,_,_ in events]
    def period(start=None, stop=now):
        rows = [(t,a,s) for t,a,s in events if (start is None or start<t) and t<=stop]
        counts = Counter(t.date() for t,_,_ in rows)
        def amount(kind):
            vals = [a for _,a,s in rows if s==kind and a is not None and a>=0]
            return sum(vals) if vals else None
        return dict(n=len(rows) if rows else None, days=len(counts) if rows else None,
                    peak=max(counts.values())/len(rows) if rows else None,
                    net=amount("verified_net"), inferred=amount("inferred_combined"),
                    priced=sum(s=="verified_net" and a is not None and a>=0 for _,a,s in rows))
    windows = {}
    for d in WINDOWS:
        cur, prev = period(now-d*DAY), period(now-2*d*DAY, now-d*DAY)
        delta = (cur["n"]-prev["n"])/d if cur["n"] and prev["n"] else None
        windows[d] = dict(cur, previous=prev, change=delta)
    gaps = [days(b,a) for a,b in zip(stamps,stamps[1:])]
    span = days(now,stamps[0]) if stamps else None
    return dict(period(), windows=windows, last=stamps[-1] if stamps else None,
                gap=median(gaps) if gaps else None, span=span,
                rate=len(events)/span if span and span>=7 else None)


def panel_key(row):
    filters = {k:v for k,v in (row["filters"] or {}).items()
               if k not in ("matches","pressured","placement") and not (k=="locale" and v=="unspecified")}
    return (row["query"], row["sort_type"], row["endpoint"], row["source"],
            json.dumps(filters,sort_keys=True), row["results_seen"],row["pages"])


def placement(rows, iid, now, title, terms):
    groups = defaultdict(list)
    counts = Counter()
    hits = defaultdict(list)
    for row in sorted(rows,key=lambda r:r["started_at"],reverse=True):
        positions = row["positions"] or {}
        q = row["query"]
        p = positions.get(str(iid))
        relevant = p or terms.intersection(q.lower().split()) or (
            row["filters"] or {}).get("surface")=="catalog_default"
        state = row["status"]
        if state=="rate_limited" or row.get("limited"):
            state = "rate limited"
        if relevant:
            counts[state] += 1
        if state != "completed" or not row["results_seen"]:
            continue
        for key,pos in positions.items():
            if isinstance(pos,int) and 1<=pos<=row["results_seen"]:
                hits[int(key)].append((q,pos,row["results_seen"],row["started_at"]))
        if relevant:
            groups[panel_key(row)].append(row)
    profiles = []
    for key, runs in groups.items():
        q,sort,_,source,filters,depth,_ = key
        default = json.loads(filters).get("surface")=="catalog_default"
        pos = [(r["positions"] or {}).get(str(iid)) for r in runs]
        valid = [p for p in pos if isinstance(p,int) and 1<=p<=depth]
        latest = pos[0] if pos[0] in valid else None
        # Only complete retained first pages support within-sample absence.
        complete = (source in ("background_worker","background_analysis")
                    and depth==30 and key[-1]==1
                    and json.loads(filters).get("retained_asset_type")==92)
        absent = complete and pos[0] is None
        fresh = days(now,runs[0]["started_at"]) is not None and days(now,runs[0]["started_at"])<=3
        loss = (fresh and absent and not default and len(pos)>=3 and pos[1] is None
                and bool(valid) and days(now,runs[1]["started_at"])<=7
                and runs[0]["started_at"]-runs[1]["started_at"]>=DAY/2)
        profiles.append(dict(query=q, sort=sort, source=source, filters=filters, depth=depth,
            default=default, exact=title.strip().casefold()==q.strip().casefold(),
            latest=latest, n=len(valid), scans=len(pos), absent=absent, loss=loss,
            best=min(valid) if valid else None, median=median(valid) if valid else None,
            sd=round(pstdev(valid),1) if len(valid)>=3 else None,
            movement=valid[1]-latest if latest and len(valid)>1 else None,
            first_page=[sum(p<=k for p in valid) for k in (5,10,30)] if complete else None,
            top=[sum(p<=k for p in valid) for k in (10,25,50,100)] if valid else None,
            stamp=runs[0]["started_at"], fresh=fresh))
    profiles.sort(key=lambda r:(not r["n"],not r["fresh"],r["best"] or 99999))
    return dict(profiles=profiles, counts=counts, hits=hits,
                seen=len({p["query"] for p in profiles if p["n"] and not p["default"]}),
                loss=any(p["loss"] for p in profiles))
