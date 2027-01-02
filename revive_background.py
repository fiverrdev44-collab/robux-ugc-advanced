"""Private AssetType 92 recovery. Metadata, creative advice and intervention gates stay independent."""
import asyncio
from contextlib import closing
from collections import OrderedDict
from datetime import datetime,timezone
import logging
import time
from threading import Lock

import discord
from background_market_worker import FAVORITES_URL, _normalize, store_rows
from command_security import is_owner
from execution_policy import check_cancelled
from omega_command import parse, InputError, reserve_lookup
from omega_market import prepare
from omega_store import analyze, collect, persist
from omega_research import Job, budget, reserve, scan, plan, check_finalists, save, remember, recall
from safe_roblox import get,shared_circuit_open
from vanta_ui import card, clean

LOG=logging.getLogger(__name__)
_cache=OrderedDict()
_lock=Lock()


def stage(name,status="ok",**counts):
    log=LOG.warning if status=="failed" else LOG.info
    log("revive stage=%s status=%s %s",name,status," ".join(f"{k}={v}" for k,v in counts.items()))


def stored(factory,iid):
    with closing(factory()) as conn,conn.cursor() as cur:
        cur.execute("""SELECT id,asset_type_id,name,description,price,
              CASE WHEN favorite_status='known' OR favorite_count>0 THEN favorite_count END,
              creator_type,creator_id,creator_name,created_at,fetched_at,updated_at
              FROM items WHERE id=%s""",(iid,))
        row=cur.fetchone()
        if row:
            return dict(zip(("id","asset_type_id","name","description","price","favorite_count",
                              "creator_type","creator_id","creator_name","created_at","fetched_at","updated_at"),row))


def details(iid):
    """One shared request at most per lookup window. Never retry through a cooldown."""
    now=datetime.now(timezone.utc)
    with _lock:
        old=_cache.get(iid)
        if old and time.monotonic()-old[0]>900:
            _cache.pop(iid)
            old=None
    def fallback(status):
        return (old[1].copy() if old else None),status
    if shared_circuit_open("catalog_details"):
        return fallback("cooldown")
    if not reserve_lookup(iid):
        return fallback("cached" if old else "lookup deferred")
    try:
        resp=get("catalog_details",FAVORITES_URL.format(iid),timeout=8)
        if resp.status_code==429 or getattr(resp,"deferred",False):
            return fallback("cooldown")
        if resp.status_code!=200:
            return fallback("unavailable")
        raw=resp.json()
        if not isinstance(raw,dict) or str(raw.get("id"))!=str(iid) or str(raw.get("itemType","Asset")).lower()!="asset":
            return fallback("invalid response")
        kind=int(raw.get("assetType",raw.get("assetTypeId",0)))
        if kind>0 and kind!=92:
            return {"asset_type_id":kind},"other"
        item=_normalize(raw,now)
        if not item:
            return fallback("invalid response")
        item.update(asset_type_id=92,fetched_at=now,updated_at=None,published_at=None)
        with _lock:
            _cache[iid]=(time.monotonic(),item.copy())
            while len(_cache)>64:
                _cache.popitem(last=False)
        return item,"live"
    except Exception as exc:
        check_cancelled()
        stage("details","failed",error=type(exc).__name__)
        return fallback("unavailable")


def minimal(item):
    now=datetime.now(timezone.utc)
    target=dict(published_at=None,updated_at=None,description=None,creator_type=None,
                creator_id=None,creator_name=None,created_at=None,fetched_at=None,
                price=None,favorite_count=None)
    target.update(item)
    items={item["id"]:target}
    prepare(items,{},now,list(items))
    return dict(now=now,items=items,history={},first={},runs=[],events={},learned=set(),
                ledger=[],previous=[],deferred=None)


def queries(item,notes):
    from omega_copy import topic_for,safe_listing
    from omega_identity import extract
    if not safe_listing(item["name"]):
        return []
    topic=topic_for(item,notes)
    name=extract(item["name"])
    if topic and topic.get("editor"):
        return ["Titanic",topic["scene"],name,"North Atlantic" if "Atlantic" in topic["scene"] else "Ocean"]
    if topic:
        return plan(topic["scene"],notes if topic["source"]=="notes" else name,name)
    return [name] if name else []


def evaluate(data,iid,notes,searches):
    from revive_titles import repair
    data["fresh_searches"]=searches
    r=analyze(data,iid,notes)
    failed=bool(r.get("naming_unavailable"))
    stage("title_engine","failed" if failed else "ok",initial=len(r["options"]))
    try:
        repair(r,data,notes)
    except Exception as exc:
        check_cancelled()
        stage("editorial_review","failed",error=type(exc).__name__)
        failed=True
    if failed:
        r.update(naming_unavailable=True,champion=None)
    stage("shortlist",count=len(r["options"]))
    return r


def snapshot(factory,item,ids,notes,searches,write=False,live=False):
    """Read after live waits. Re-evaluate under the existing experiment lock before writing."""
    iid=ids[0]
    with closing(factory()) as conn,conn.cursor() as cur:
        if write:
            cur.execute("SELECT pg_advisory_xact_lock(%s)",(iid,))
        if live and write:
            store_rows(cur,[item])
        data=collect(cur,ids,False,extra_item=item if live else None)
        # Preserve the full listing text and distinguish a missing field from an observed zero.
        target=data["items"][iid]
        if live:
            for key in ("name","description","price","favorite_count","fetched_at"):
                target[key]=item.get(key)
            prepare({iid:target},data["history"],data["now"],ids)
        elif target["name"]==item["name"]:
            target["description"]=item.get("description")
        if any(s["status"] in ("busy","rate_limited") for s in searches):
            data["deferred"]=True
        stage("database",listings=len(data["items"]),observations=len(data["history"].get(iid,[])))
        r=evaluate(data,iid,notes,searches)
        if len(ids)>1:
            r["comparison"]=data["items"][ids[1]]
        if write and r["options"] and not r.get("naming_unavailable"):
            check_cancelled()
            persist(cur,r)
            check_cancelled()
            conn.commit()
            stage("experiment",proposal=bool(r.get("rec_id")))
        return r


def report(factory,item,ids,notes,searches,source,write,db_ok):
    if db_ok:
        try:
            return snapshot(factory,item,ids,notes,searches,write,source=="live"),True
        except Exception as exc:
            check_cancelled()
            stage("history_or_save","failed",error=type(exc).__name__)
            if write:
                try:
                    result=snapshot(factory,item,ids,notes,searches,False,source=="live")
                    result["save_failed"]=True
                    return result,True
                except Exception as retry:
                    check_cancelled()
                    stage("readonly","failed",error=type(retry).__name__)
    r=evaluate(minimal(item),ids[0],notes,searches)
    r["comparison_unavailable"]=len(ids)>1
    return r,False


async def research(job,factory,ids,flags,notes,item,source,db_ok,refresh=False):
    from revive_report import render
    from omega_copy import safe_listing
    from omega_identity import game
    mode=job.mode
    write=not refresh and mode!="quick"
    allow_search="db-only" not in flags and not refresh and source!="cooldown"
    if not safe_listing(notes) or (game(notes) and game(notes).uncertain):
        notes=""
    terms=queries(item,notes)
    searches=[]
    if allow_search and terms:
        await job.progress("Checking the scene against Marketplace backgrounds…")
        searches=await job.worker(scan,terms,mode,limit=budget(mode)[0]-reserve(mode))
    stage("marketplace","partial" if any(not s["pages"] for s in searches) else "ok",
          attempts=len(searches),pages=sum(s["pages"] for s in searches),
          throttled=sum(s["status"]=="rate_limited" for s in searches))
    await job.progress("Comparing listings and ranking replacement titles…")
    if allow_search and searches and reserve(mode) and not any(s["status"] in ("busy","rate_limited") for s in searches):
        preview,_=await job.worker(report,factory,item,ids,notes,searches,source,False,db_ok)
        if preview["options"]:
            job.partial=["Provisional title · "+clean(preview["options"][0])]
            searches.extend(await job.worker(check_finalists,searches,mode,preview["options"]))
    stage("verification",pages=sum(s["new_pages"] for s in searches))
    if searches and db_ok:
        saved=await job.worker(save,searches,factory)
        stage("panels","failed" if "unconfirmed" in saved else "ok")
    r,history=await job.worker(report,factory,item,ids,notes,searches,source,write,db_ok)
    if r["options"]:
        job.partial=["Suggested title · "+clean(r["options"][0])]
    if history and not refresh:
        from omega_portfolio import portfolio,outcomes
        def portfolio_read():
            with closing(factory()) as conn,conn.cursor() as cur:
                return portfolio(outcomes(cur))
        try:
            r["portfolio_summary"]=await asyncio.wait_for(job.worker(portfolio_read),8)
        except Exception as exc:
            stage("portfolio","failed",error=type(exc).__name__)
    stage("competitors",unique=len({row["id"] for s in searches for row in s["rows"]}),
          stored_related=r["market"]["supply"] if history else "unknown")
    stage("diagnosis",history=history)
    result=render(r,searches,source,history,terms)
    stage("render",sections=len(result),names=len(r["options"]))
    return result


async def dispatch(ctx,factory,value,text):
    """Only a verified non-background returns False for legacy recovery."""
    from revive_report import RecoveryView
    from omega_research import mode_for
    if not is_owner(ctx.author.id):
        await ctx.send("Private recovery requires owner access.")
        return True
    cached=text.strip()=="--last"
    try:
        ids,flags,notes=parse(value,"" if cached else text)
    except InputError as exc:
        await ctx.send(str(exc).replace("!autopsy","!revive"))
        return True
    iid=ids[0]
    stage("parse")
    guild=getattr(ctx,"guild",None) or getattr(ctx.channel,"guild",None)
    send=getattr(ctx.author,"send",None) if guild else ctx.send
    if not send:
        await ctx.send("Open a direct message for a private recovery report.")
        return True
    key=f"revive-{iid}"
    job=Job(ctx.author.id,mode_for(text)[0])
    async def work():
        if cached:
            pages=recall(ctx.author.id,key)
            if not pages:
                raise InputError("No saved Revive report for this item in the last 30 minutes.")
            return pages
        db_ok=True
        try:
            item=await job.worker(stored,factory,iid)
        except Exception as exc:
            stage("inventory","failed",error=type(exc).__name__)
            db_ok=False
            item=None
        stage("inventory","stored" if item else "absent")
        if item and item["asset_type_id"] and int(item["asset_type_id"])!=92:
            return False
        source="database only"
        if "db-only" not in flags:
            new,source=await job.worker(details,iid)
            if new and new["asset_type_id"]!=92:
                if item and str(item["asset_type_id"])=="92":
                    raise InputError("Stored and live categories disagree. Verify the listing before editing.")
                return False
            if new and (source=="live" or not item or not item.get("fetched_at") or new["fetched_at"]>item["fetched_at"]):
                item=new
                if source!="live":
                    source="cached" if source!="cooldown" else "cooldown"
        if not item or str(item.get("asset_type_id"))!="92" or not item.get("name"):
            raise InputError("No verified background metadata available. Check the asset ID or retry after cooldown.")
        stage("metadata",source.replace(" ","_"))
        return await research(job,factory,ids,flags,notes,item,source,db_ok)
    async def refresh():
        item=await asyncio.to_thread(stored,factory,iid)
        if not item or item["asset_type_id"]!=92:
            raise InputError("No stored background.")
        return await asyncio.to_thread(refresh_report,factory,item,ids,notes)
    try:
        job.message=await send(embed=card("Revive","Checking the item ID and listing metadata…"),view=job)
        pages=await job.run(work())
        if pages is False:
            await job.message.delete()
            return False
        if not pages:
            return True
        if not cached:
            remember(ctx.author.id,key,pages)
        view=RecoveryView(ctx.author.id,pages,flags,refresh)
        view.message=await job.message.edit(embed=view.embed(),view=view,allowed_mentions=discord.AllowedMentions.none())
        stage("delivery",sections=len(pages))
        if guild:
            await ctx.send("Sent the private recovery report by DM.")
    except discord.Forbidden:
        await ctx.send("Open a direct message with the bot for private recovery.")
    except InputError as exc:
        stage("verification","unavailable")
        await job.message.edit(embed=card("Revive",str(exc)),view=None)
    except Exception as exc:
        stage("delivery","failed",error=type(exc).__name__)
        if job.message:
            await job.message.edit(embed=card("Revive","Report incomplete. "+"\n".join(job.partial or
                                   ["Try again when the listing can be verified."])),view=None)
        else:
            await ctx.send("Could not open your private recovery report.")
    return True


def refresh_report(factory,item,ids,notes):
    from revive_report import render
    r,history=report(factory,item,ids,notes,[],"database only",False,True)
    return render(r,[],"database only",history,queries(item,notes))
