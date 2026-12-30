"""Owner-only command adapter. The default background path is database-only."""
import asyncio
import logging
import re
import time
from threading import Lock
from contextlib import closing
from datetime import datetime, timezone
import discord
from vanta_ui import card, expire, clean as safe_line
from command_security import is_owner, authorize_command
from omega_report import sections, clean
from omega_store import collect, analyze, persist

LOG = logging.getLogger(__name__)
FLAGS = {"quick","deep","competitors","titles","keywords","history","recovery","compare","db-only","live"}


# Reserve before transport so simultaneous cold misses cannot multiply calls.
_probe_lock = Lock()
_probe_after = {}


def reserve_lookup(iid):
    now = time.monotonic()
    with _probe_lock:
        if _probe_after.get(iid,0)>now:
            return False
        for key in list(_probe_after):
            if _probe_after[key]<=now:
                del _probe_after[key]
        if len(_probe_after)>=32:
            return False
        _probe_after[iid] = now+300
        return True


class InputError(Exception):
    pass


def asset(value):
    match = re.fullmatch(r"(?:(?:https?://)?(?:www\.)?roblox\.com/(?:[a-z-]+/)?catalog/)?([0-9]{1,19})(?:[/?#][^\s]*)?",str(value).strip("<>"),re.I)
    if not match or not 0<int(match[1])<2**63:
        raise InputError("Supply a numeric asset ID or Roblox catalog URL.")
    return int(match[1])


def parse(value, text):
    ids,flags,notes = [asset(value)],set(),[]
    args = iter(text.split())
    for word in args:
        if not word.startswith("--"):
            notes.append(word)
            continue
        flag = word[2:].lower()
        if flag not in FLAGS:
            raise InputError("Just send !autopsy followed by the item ID or catalog URL.")
        flags.add(flag)
        if flag=="compare":
            ids.append(asset(next(args,"")))
    if len(ids)>2 or len(set(ids))!=len(ids) or len(flags-{"db-only","live"})>1 or {"db-only","live"}<=flags:
        raise InputError("Send !autopsy with one item ID or catalog URL.")
    return ids,flags," ".join(notes)[:300]


def run(cur,ids,flags,notes,write=True):
    quick = "quick" in flags
    if write and not quick:
        cur.execute("SELECT pg_advisory_xact_lock(%s)",(ids[0],))
    try:
        data = collect(cur,ids,quick)
    except ValueError as exc:
        raise InputError("Comparison requires two stored Avatar Backgrounds.") from exc
    if "degraded" in flags:
        data["deferred"]=None
    report = analyze(data,ids[0],notes,quick)
    other = analyze(data,ids[1],"",True) if len(ids)>1 else None
    if write and not quick:
        persist(cur,report)
    return sections(report,quick,other)


def read(factory,ids,flags,notes):
    with closing(factory()) as conn, conn.cursor() as cur:
        cur.execute("""SELECT asset_type_id FROM items WHERE id=%s""",(ids[0],))
        row = cur.fetchone()
        if row and row[0]!=92:
            if flags or not row[0]:
                raise InputError("Omega requires a stored Avatar Background (AssetType 92).")
            return None
        if not row or "live" in flags:
            if "db-only" in flags or (flags and "live" not in flags):
                raise InputError("No stored background for this ID. Check the catalog link or try again after the next scan.")
            cur.execute("""SELECT coalesce((pattern_value::jsonb->>'until')::float8,0)>extract(epoch from now())
                           FROM creator_patterns WHERE pattern_key='scanner_cooldown_v3'""")
            blocked = (cur.fetchone() or [False])[0]
            conn.rollback()
            from safe_roblox import get, shared_circuit_open
            from background_market_worker import FAVORITES_URL, _normalize, store_rows
            fresh = None
            if not blocked and not shared_circuit_open("catalog_details") and reserve_lookup(ids[0]):
                try:
                    resp = get("catalog_details",FAVORITES_URL.format(ids[0]),timeout=6)
                    if resp.status_code==200:
                        fresh = _normalize(resp.json(),datetime.now(timezone.utc))
                except Exception as exc:
                    LOG.warning("omega live unavailable kind=%s",type(exc).__name__)
            if fresh and fresh["id"]==ids[0]:
                store_rows(cur,[fresh])
                conn.commit()
            elif not row:
                raise InputError("Cannot verify this ID as a background. Missing, deferred or unavailable.")
            else:
                flags=flags|{"degraded"}
        pages = run(cur,ids,flags,notes)
        if "degraded" in flags:
            pages["Overview"].insert(1,"Live details unavailable or deferred. Using stored evidence.")
        conn.commit()
        return pages


def paginate(lines):
    pages = []
    text = ""
    for line in lines:
        line = line if len(line)<=850 else safe_line(line,400)
        if len((text+line).encode("utf-16-le"))>3600:
            pages.append(text.rstrip())
            text = ""
        text+=line+"\n"
    return pages+[text.rstrip()]


class ReportView(discord.ui.View):
    def __init__(self,uid,pages,section,refresh):
        super().__init__(timeout=300)
        self.uid,self.refresh,self.section,self.index = uid,refresh,section,0
        self.lock = asyncio.Lock()
        self.load(pages)
        self.controls()

    def controls(self):
        self.clear_items()
        if len(self.pages)>1:
            selector = discord.ui.Select(
                placeholder="Explore this report",
                options=[discord.SelectOption(label=label,default=label==self.section)
                         for label in self.pages])
            async def select(interaction):
                await self.go(interaction,selector.values[0])
            selector.callback=select
            self.add_item(selector)
        actions = ["Previous","Next"] if len(self.pages[self.section])>1 else []
        if self.section!="Overview":
            actions.append("Home")
        for label in [*actions,"Refresh"]:
            button = discord.ui.Button(label=label,style=discord.ButtonStyle.secondary)
            async def callback(interaction,action=label):
                await self.go(interaction,action)
            button.callback=callback
            self.add_item(button)

    def load(self,pages):
        self.pages={label:paginate(lines) for label,lines in pages.items()}

    async def interaction_check(self,interaction):
        if interaction.user.id==self.uid and is_owner(self.uid) and not self.is_finished():
            return True
        await interaction.response.send_message("This private report has expired or belongs to another user.",ephemeral=True)
        return False

    def body(self):
        lines = self.pages[self.section]
        return lines[self.index]+(f"\n_{self.section} {self.index+1}/{len(lines)}_" if len(lines)>1 else "")

    def embed(self):
        return card("Autopsy  /  "+self.section,self.body().removeprefix("**VANTA 73  |  AUTOPSY**\n"))

    async def on_timeout(self):
        async with self.lock:
            await expire(self)

    async def go(self,interaction,action):
        await interaction.response.defer()
        async with self.lock:
            if self.is_finished():
                return
            if action=="Home":
                action="Overview"
            if action=="Refresh":
                if not authorize_command("autopsy",self.uid).allowed:
                    return await interaction.followup.send("Refresh limit reached. Try again later.",ephemeral=True)
                try:
                    self.load(await self.refresh())
                except Exception as exc:
                    LOG.warning("omega refresh failed kind=%s",type(exc).__name__)
                    return await interaction.followup.send("Refresh unavailable. Original report retained.",ephemeral=True)
                self.index=0
            elif action in self.pages:
                self.section,self.index=action,0
            else:
                self.index=(self.index+(1 if action=="Next" else -1))%len(self.pages[self.section])
            self.controls()
            await interaction.edit_original_response(embed=self.embed(),view=self,allowed_mentions=discord.AllowedMentions.none())


async def handle(ctx,factory,value,text):
    """False delegates only known non-background default requests to legacy Autopsy."""
    if not is_owner(ctx.author.id):
        await ctx.send("Private analysis requires owner access.")
        return True
    guild = getattr(ctx,"guild",None) or getattr(getattr(ctx,"channel",None),"guild",None)
    private_send = getattr(ctx.author,"send",None) if guild else ctx.send
    if not private_send:
        await ctx.send("Run this command in a direct message to keep your business records private.")
        return True
    try:
        ids,flags,notes = parse(value,text)
        async def load(refresh=False):
            return await asyncio.wait_for(asyncio.to_thread(
                read,factory,ids,(flags-{"live"})|{"db-only"} if refresh else flags,notes),timeout=40)
        pages = await load()
        if pages is None:
            if guild:
                await ctx.send("Use a DM for a private legacy category review.")
                return True
            return False
        selected = next((k for k in pages if k.lower() in flags),"Overview")
        view = ReportView(ctx.author.id,pages,selected,lambda:load(True))
        view.message = await private_send(embed=view.embed(),view=view,allowed_mentions=discord.AllowedMentions.none())
        if guild:
            await ctx.send("Sent the private report by DM.")
    except discord.Forbidden:
        await ctx.send("I could not send a DM. Open a private chat with the bot and retry.")
    except InputError as exc:
        await ctx.send(str(exc))
    except Exception as exc:
        LOG.warning("omega unavailable kind=%s",type(exc).__name__)
        await ctx.send("Autopsy unavailable. No performance conclusion. Retry when the database is ready.")
    return True


def resolve(factory,query):
    """Look up a group identity by exact creator type and ID, never by display name."""
    from omega_market import tokens
    with closing(factory()) as conn, conn.cursor() as cur:
        cur.execute("""SELECT id,name,created_at FROM items WHERE asset_type_id=92
                       AND lower(creator_type)='group' AND creator_id=852118640
                       ORDER BY created_at DESC NULLS LAST,id LIMIT 500""")
        rows=cur.fetchall()
        if query=="latest":
            if not rows or rows[0][2] is None:
                return []
            return [row for row in rows if row[2]==rows[0][2]][:5]
        if query=="priority":
            if not rows:
                return []
            data=collect(cur,[r[0] for r in rows[:30]],True)
            candidates=[]
            for iid,name,t in rows[:30]:
                if not data["items"][iid]["growth"]["flat"] and data["items"][iid]["growth"]["rate"] is None:
                    continue
                result=analyze(data,iid,"",True)
                if result["decision"]["verdict"] in {"RECOVERY_CANDIDATE","REPOSITION","DECLINING","STAGNATING"}:
                    m=result["market"]
                    candidates.append((m["median"] or 0,iid,name,t))
            return [c[1:] for c in sorted(candidates,reverse=True)[:1]]
        wanted=tokens(query)
        return [r for r in rows if wanted and wanted<=tokens(r[1])][:5]


def dm_route(text,last):
    low = text.strip().casefold().replace("’","'").rstrip("?.!")
    if low=="autopsy my latest background":
        return "latest",""
    if re.fullmatch("which of my (products|backgrounds|items) should i recover first",low):
        return "priority","--recovery"
    match=re.fullmatch(r"why (?:isn't|is not) my (.+) selling",low)
    if match:
        return match[1],""
    if re.fullmatch("compare this with (?:the )?best .+ backgrounds",low):
        return last,"--competitors"
    if low in ("did changing my title work","did my title change work"):
        return last,"--history"
    if low=="why is this getting favorites but no sales":
        return last,"--deep"
    if low in ("should i rename this or leave it","should i rename it or leave it"):
        return last,"--titles"
