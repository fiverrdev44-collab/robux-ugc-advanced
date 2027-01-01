"""Bounded research shared across owner dashboards, item reports and market summaries."""
import asyncio
import os
from threading import Lock
import re
import time
from contextlib import closing
from datetime import datetime
from functools import partial
from collections import OrderedDict
from statistics import median
import discord

from execution_policy import CancellationToken, _run_worker, check_cancelled
from omega_identity import game, queries
from vanta_ui import card, clean

MODES = {"quick":(1,45),"deep":(6,300),"omega":(10,300)}
_cache = OrderedDict()


def mode_for(text):
    text = re.sub(r"(?i)^(quick|deep|omega)(?=\s|$)",r"--\1",text.strip())
    matches = re.findall(r"(?i)(?<!\S)--(quick|deep|omega)\b",text)
    return (matches or ["deep"])[-1].lower(),re.sub(r"(?i)(?<!\S)--(?:quick|deep|omega)\b","",text).strip()


def budget(mode):
    size,seconds = MODES[mode]
    def get(key,value,cap):
        try:
            return min(cap,max(1,int(os.getenv(f"VANTA_{mode.upper()}_{key}",value))))
        except ValueError:
            return value
    return get("PAGES",size,16),get("SECONDS",seconds,300)


def plan(primary, text, title="", catalog=False):
    if catalog:
        return ["background","avatar background","gaming background","arcade background","fashion background"]
    return queries(game(text),primary,title)


def reserve(mode):
    limit,_=budget(mode)
    return min(limit-1, {"quick":0,"deep":2,"omega":3}[mode])


def check_finalists(searches,mode,titles):
    """Use the reserved attempts once. A deferred search never triggers probing other terms."""
    if not reserve(mode) or any(s["status"] in ("rate_limited","busy") for s in searches):
        return []
    checked={s.get("effective_query",s["query"]).casefold() for s in searches}
    pending=[]
    for title in titles[:3]:
        query=title if "background" in title.lower() else title+" background"
        if query.casefold() not in checked:
            pending.append(query)
            checked.add(query.casefold())
    return scan(pending,mode,limit=reserve(mode),final=True) if pending else []


def scan(plan,mode,*,limit=None,final=False):
    from background_catalog_scan import scan_marketplace
    size,seconds = budget(mode)
    limit = size if limit is None else min(limit,size)
    deadline = time.monotonic()+seconds
    results = []
    # The default transport adds "background". Do not consume the same first page twice.
    unique = {}
    for term in plan:
        effective = term if re.search(r"\bbackgrounds?\b",term,re.I) else term+" background"
        unique.setdefault(effective.casefold(),term)
    pending = list(unique.values())
    seen = set()
    while pending and len(results)<limit and time.monotonic()<deadline:
        check_cancelled()
        term = pending.pop(0)
        exact = term.startswith("=")
        try:
            result = scan_marketplace(term.lstrip("="),page_budget=1,**({"literal":True} if exact else {}))
        except Exception as exc:
            check_cancelled()
            result = dict(query=term,status="unavailable",pages=0,new_pages=0,observed_at=None,
                          error=type(exc).__name__,rows=[],rows_seen=0,positions={})
        results.append(result)
        if result["status"] in ("rate_limited","busy"):
            break
        ids = {r["id"] for r in result["rows"]}
        if not final and mode=="omega" and not exact and not ids-seen and "background" not in term.lower():
            pending.insert(0,"="+term)
        if (not final and result["status"]=="partial" and ids-seen and mode!="quick"
                and not exact and pending.count(term)==0):
            pending.append(term)
        seen.update(ids)
    # A resumed scan returns the whole prefix. Never add its older pages twice.
    merged = {}
    for s in results:
        key = s.get("effective_query",s["query"])
        if key in merged and s["pages"]>=merged[key]["pages"]:
            old = merged[key]
            s = dict(s,new_pages=old["new_pages"]+s["new_pages"],_first_page=old.get("_first_page"))
        merged[key]=s
    return list(merged.values())


def sources(text,mode):
    """Optional public game terminology only. Never send user prompts or private records."""
    g = game(text)
    out = []
    if not g or g.uncertain:
        return out
    if g.map.casefold()=="vallaheim" and "Halo" in g.franchise:
        out.append("[Halo Waypoint](https://www.halowaypoint.com/news/assault) · Vallaheim remakes Halo 3’s Valhalla. Official map context checked 30 Dec 2026.")
    if g.franchise=="PAYDAY 2" and "trustee" in g.map.casefold():
        out.append("[PAYDAY 2](https://fbi.paydaythegame.com/?lang=en) · Harvest and Trustee Bank is game terminology. Checked 1 Jan 2027.")
    if g.franchise=="Half-Life 2" and g.location=="City 17":
        out.append("[Valve](https://store.steampowered.com/app/220/HalfLife_2/) · City 17 is a Half-Life 2 setting. Checked 1 Jan 2027.")
    if g.franchise=="Portal" and g.location=="Test Chamber 00":
        out.append("[Portal Wiki](https://theportalwiki.com/wiki/Portal_Test_Chamber_00) · community reference for Chamber 00. Checked 1 Jan 2027.")
    if mode!="omega":
        return out
    provider = os.getenv("VANTA_GAME_SEARCH","off").lower()
    if provider!="wikipedia":
        return out+["External lookup disabled or unsupported. No current web interest data."]
    import requests
    try:
        r = requests.get("https://en.wikipedia.org/w/api.php",
            params=dict(action="query",format="json",list="search",srsearch=g.franchise,srlimit=3,srprop=""),
            headers={"User-Agent":"Vanta73/1.0 (https://github.com/fiverrdev44-collab/robux-ugc-advanced)"},
            allow_redirects=False,timeout=5)
        if r.status_code==200 and len(r.content)<100000:
            for hit in r.json()["query"]["search"]:
                if type(hit.get("pageid")) is int and hit["title"].casefold()==g.franchise.casefold():
                    return out+[f"[Wikipedia](https://en.wikipedia.org/?curid={hit['pageid']}) · matching game title “{clean(g.franchise)}” · secondary source <t:{int(time.time())}:R>. No map or demand verification."]
    except Exception:
        pass
    return out+["External terminology unconfirmed."]


def audit(searches):
    ids = {r["id"] for s in searches for r in s["rows"]}
    complete = sum(s["status"]=="complete" for s in searches)
    pages = sum(s["pages"] for s in searches)
    new = sum(s["new_pages"] for s in searches)
    lines = [f"{complete}/{len(searches)} searches exhausted · {pages} pages ({new} fresh) · {len(ids)} unique backgrounds",
             "Roblox catalog · relevance order · 30 per page · positions include other asset types."]
    for s in searches:
        label = s.get("effective_query",s["query"])
        stamp = s.get("observed_at")
        when = f" · <t:{int(datetime.fromisoformat(stamp).timestamp())}:R>" if stamp else ""
        status = "paused" if s["status"]=="rate_limited" else s["status"].replace("_"," ")
        lines.append(f"**{clean(label)}** · {status} · {s['pages']} pages · {len(s['rows'])} retained of {s['rows_seen']} results{when}")
    if not pages:
        lines.append("No live verification. Missing results cannot establish low competition.")
    return lines


def save(searches, factory):
    from background_market_worker import save_analysis_pages
    if any(s.get("_first_page") for s in searches):
        try:
            return f"Saved {save_analysis_pages(searches,factory)} first pages for comparison."
        except Exception:
            return "Position storage unconfirmed."
    return "No fresh first page to save."


async def summary_search(seed,factory,mode="deep"):
    token=CancellationToken()
    async def capture():
        searches=await asyncio.to_thread(_run_worker,partial(scan,plan(seed or "background",seed,catalog=not seed),mode),token)
        return audit(searches)+[await asyncio.to_thread(save,searches,factory)]
    try:
        return await asyncio.wait_for(capture(),budget(mode)[1])
    except asyncio.TimeoutError:
        await asyncio.to_thread(token.cancel)
        return ["Partial report · catalog search timed out. Stored observations remain available."]
    except asyncio.CancelledError:
        await asyncio.to_thread(token.cancel)
        raise


class Job(discord.ui.View):
    def __init__(self,uid,mode):
        super().__init__(timeout=budget(mode)[1]+10)
        self.uid,self.mode,self.token = uid,mode,CancellationToken()
        self.partial = []
        self.guard = Lock()
        try:
            self.allowance = max(0,min(3,int(os.getenv("VANTA_BG_MODEL_CALLS","3"))))
        except ValueError:
            self.allowance = 3
        self.task = None
        self.message = None

    @discord.ui.button(label="Cancel research",style=discord.ButtonStyle.secondary)
    async def cancel(self,interaction,button):
        if interaction.user.id!=self.uid:
            return await interaction.response.send_message("This report belongs to another user.",ephemeral=True)
        await interaction.response.defer()
        if self.task and not self.task.done():
            self.task.cancel()

    def allow_model(self):
        with self.guard:
            if not self.allowance or self.token.cancelled:
                return False
            self.allowance -= 1
            return True

    async def progress(self,text):
        await self.message.edit(embed=card(self.mode+" research",text),view=self)

    async def worker(self,fn,*args,**kwargs):
        return await asyncio.to_thread(_run_worker,partial(fn,*args,**kwargs),self.token)

    async def run(self,work):
        self.task = asyncio.create_task(work)
        try:
            return await asyncio.wait_for(self.task,budget(self.mode)[1])
        except (asyncio.TimeoutError,asyncio.CancelledError) as exc:
            await asyncio.to_thread(self.token.cancel)
            msg = "Research cancelled." if isinstance(exc,asyncio.CancelledError) else (
                "**Partial report · deadline reached**\n"+"\n".join(self.partial[:5] or ["No verified results returned in time."])+
                "\nRetry to resume available cached searches.")
            await self.message.edit(view=None,embed=card("Background research",msg))
        finally:
            self.stop()


def remember(uid,kind,report):
    _cache[uid,kind]=(time.monotonic(),report)
    _cache.move_to_end((uid,kind))
    while len(_cache)>16:
        _cache.popitem(last=False)


def recall(uid,kind):
    entry = _cache.get((uid,kind))
    if entry and time.monotonic()-entry[0]<1800:
        return entry[1]


def history(cur, ids):
    from omega_metrics import trajectory
    cur.execute("""SELECT i.id,i.created_at,i.creator_type,i.creator_id,h.snapshot_at,h.favorite_count,now()
                   FROM items i JOIN item_history h ON h.item_id=i.id
                   WHERE i.asset_type_id=92 AND i.id=ANY(%s)
                   AND h.snapshot_at BETWEEN now()-interval '32 days' AND now()
                   AND (i.created_at IS NULL OR h.snapshot_at>=i.created_at) AND h.favorite_count>=0""",(ids,))
    grouped,meta = {},{}
    for iid,created,kind,cid,stamp,favs,now in cur.fetchall():
        grouped.setdefault(iid,[]).append((stamp,favs,None))
        meta[iid] = (created,kind,cid,now)
    out = {}
    for iid,rows in grouped.items():
        created,kind,cid,now = meta[iid]
        g = trajectory(rows,now,True)
        g.update(age=(now-created).days if created and now>=created else None,
                 first=min(r[0] for r in rows),creator=(kind,cid) if kind and cid else None)
        out[iid] = g
    return out


def history_lines(evidence,factory):
    rows = evidence.get("background_sample",[])
    if not rows:
        return []
    with closing(factory()) as conn,conn.cursor() as cur:
        metrics = history(cur,[r["asset_id"] for r in rows])
    lines=[f"**32-day history** · {len(metrics)}/{len(rows)} shortlisted listings have snapshots"]
    groups = {}
    for row in rows:
        g = metrics.get(row["asset_id"])
        if not g or g["lag"]>2:
            continue
        windows = " · ".join(f"{d}d {w['delta']:+}" for d,w in g["windows"].items())
        if not windows:
            continue
        if g["accel"] is not None:
            windows += f" · weekly pace change {g['accel']:+.2f}/day"
        lines.append(f"**{clean(row['name'])}** · {g['first']:%d %b}–{g['last']:%d %b} · favorites {windows}")
        if g["rate"] is not None and g["creator"] and g["age"] is not None and row.get("level",4)<=1:
            cohort = (row["level"],"≤30d" if g["age"]<=30 else "31–90d" if g["age"]<=90 else "91d+")
            groups.setdefault(cohort,{}).setdefault(g["creator"],[]).append(g["rate"])
    for (level,age),creators in groups.items():
        rates = sorted(median(r) for r in creators.values())
        n = len(rates)
        if n>=5:
            lines.insert(1,f"Tier {level+1} · age {age} · {n} creators · median {median(rates):+.2f} favorites/day · middle half {rates[n//4]:+.2f} to {rates[3*n//4]:+.2f}")
    return lines
