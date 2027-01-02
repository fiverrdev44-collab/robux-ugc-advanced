"""Seven private Revive sections. Each suggestion and reason stays in one Discord block."""
import asyncio
import re
import discord
from command_security import authorize_command,is_owner
from vanta_ui import pages,clean,expire
from background_ranking import words
from omega_report import num,date,link,peer_line,panel
from omega_research import audit
from revive_titles import rationale


def code(text):
    return "\x60\x60\x60\n"+text.replace("\x60","’").replace("@","＠")+"\n\x60\x60\x60"


def metric(value,unit):
    return f"{unit}{value:,}" if value is not None else "unavailable"


def peers(r,searches):
    item,m=r["item"],r["market"]
    known={p["id"]:p for p in m["peers"]}
    seen=set()
    lines=[]
    adjacent=[]
    from omega_identity import classify,game
    identity=(r.get("topic") or {}).get("identity")
    for s in searches:
        for raw in s["rows"]:
            iid=int(raw["id"])
            name=raw.get("name") or ""
            if not name or iid in seen or iid==item["id"]:
                continue
            cid=raw.get("creatorTargetId",raw.get("creatorId"))
            if cid and (str(raw.get("creatorType","")).lower(),cid) in (item.get("creator"),("group",852118640)):
                continue
            direct=classify(identity,name)==0 if identity else bool(set(m["core"]) & words(name))
            if not direct:
                related=words(name)&(words(item["name"])|words((r.get("topic") or {}).get("scene")))
                if identity or game(name):
                    continue
                if "titanic" in words(item["name"]):
                    # One compass direction or a different franchise sharing a water word
                    # is not a maritime comparison. Require a coherent sea setting.
                    nautical={"sea","ocean","atlantic","waves","water","open","blue","dark","deep",
                              "horizon","sky","sunset","night","moon","storm","ship","ships","liner",
                              "cruise","shipwreck","lifeboat","oceanic","adrift","survival","iceberg",
                              "north","lost","shore","rain","clouds","calm","rough","endless","view"}
                    candidate=words(name)
                    if not candidate & {"ocean","atlantic","sea","shipwreck","lifeboat"} or candidate-nautical:
                        continue
                elif not related-{"lost","north","south","east","west","red","blue","pink","night","dark","black","white","room","sky"}:
                    continue
            seen.add(iid)
            hit=s.get("positions",{}).get(iid)
            pos=f" · #{hit[0]} for “{clean(s.get('effective_query',s['query']),53)}”" if hit else ""
            rate=known.get(iid,{}).get("growth",{}).get("rate")
            pace=f" · {rate:+.2f} favorites/day" if rate is not None else ""
            price=raw.get("price")
            diff=f" ({price-item['price']:+} vs yours)" if type(price) is int and item["price"] is not None else ""
            output=lines if direct else adjacent
            output.append(f"{link(dict(id=iid,name=name))} · {clean(raw.get('creatorName') or 'creator unknown',42)}\n"
                         f"Price {metric(price,'R$ ') if type(price) is int else 'unknown'}{diff} · "
                         f"{num(raw.get('favoriteCount'))} favorites{pace}{pos}")
            if len(lines)>=6:
                return lines
    lines.extend(peer_line(p,r) for p in m["peers"] if p["id"] not in seen)
    if not lines and adjacent:
        return ["Related wording only. No verified direct match.",*adjacent[:3]]
    return lines[:6]


def render(r,searches,source,history,terms):
    i,m,d,s=r["item"],r["market"],r["decision"],r["sales"]
    g=i["growth"]
    titles=r["options"]
    lead=titles[0] if titles else ""
    topic=r.get("topic") or {}
    scene=topic.get("scene") or re.sub(r"(?i)\bbackground\b","",i["name"]).strip()
    editor=topic.get("editor")
    fresh=sum(x["new_pages"] for x in searches)
    cached=sum(x["pages"] for x in searches)-fresh
    paused=source=="cooldown" or any(x["status"]=="rate_limited" for x in searches)
    comparisons=peers(r,searches)
    coverage=[f"Live listing checked {date(i['fetched_at'])} UTC" if source=="live" else
              f"Stored or cached listing · {date(i['fetched_at'])} UTC · {source}. Current values unverified."]
    if paused:
        coverage.append("Roblox cooldown. Live requests paused. Reuse available observations until retry is permitted.")
    if fresh or cached:
        coverage.append(f"Search sample · {fresh} fresh pages · {cached} cached pages")
    else:
        coverage.append("No live search result. "+("Using stored evidence." if history else "Creative suggestions from listing metadata only."))
    if not history:
        coverage.append("Private history unavailable. No experiment recorded.")
    if r.get("comparison_unavailable"):
        coverage.append("Requested comparison unavailable. Verify the second background ID.")
    if r.get("save_failed"):
        coverage.append("Experiment storage unconfirmed. Check !experiments before starting a test.")
    if r.get("naming_unavailable"):
        coverage.append("Primary ranking failed. "+("Showing fallback drafts only." if titles else "No validated drafts."))
    label="Limited" if not lead or r.get("naming_unavailable") else (
        "Moderate" if m["peers"] and fresh and history and not paused else "Editorial only")
    diag=d["why"] if history else "Review the wording independently of performance."
    sales=(f"{s['n']} linked purchases · verified net {metric(s['net'],'R$ ')}" if s["n"] else
           "No eligible sales records available. Actual sales unknown.")
    overview=[f"**Current listing** · {link(i)}",f"**Recommended replacement**\n{code(lead)}" if lead else
              "**No safe replacement yet.** Add a factual scene to the same command.",
              f"Price {metric(i['price'],'R$ ')} · {num(i['favorite_count'])} favorites · {num(i['age'],1)} days old",
              *coverage, f"**Diagnosis** · {diag}",sales,
              f"Sales diagnosis confidence · {d['confidence'] if s['n'] and history else 'Insufficient'}\nTitle confidence · {label}",
              "**Current description**"]
    desc=(i.get("description") or "").strip()
    if desc:
        for part in re.findall(r".{1,1200}(?:\s+|$)|.{1,1200}",desc,re.S):
            overview.append(discord.utils.escape_markdown(part.strip().replace("@","＠").replace("\x60","’")))
    else:
        overview.append("No description available.")
    if g["rate"] is not None:
        overview.append(f"Recent favorite pace {g['rate']:+.2f}/day · measured through {date(g['last'])} UTC")
    best=[f"**Current** · {clean(i['name'],160)}",
          f"**Recommended replacement**\n{code(lead)}" if lead else "A specific scene is needed.",
          f"**Title autopsy** · {len(i['name'])} characters · {len(i['name'].split())} words",
          "Current wording · "+(", ".join(m["issues"]) or "No clear mechanical issue. Compare which detail a buyer recognizes first.")]
    if lead:
        old,new=words(i["name"]),words(lead)
        best.append("**Why this title**\n"+clean(rationale(r,lead),260))
        for key,values in (("Keeps",old&new),("Adds",new-old),("Drops",old-new)):
            if values:
                best.append(f"{key} · {clean(', '.join(sorted(values)),135)}")
        if editor and "atlantic" in new-old:
            best.append("The description supplies North Atlantic. The current title uses the broader word ocean.")
        if history:
            best.append(f"Stored scene matches {m['supply']} · close names {m['crowded']} · {len(m['dist'])} comparable weekly rates")
        ratio=r.get("details",{}).get(lead,([],None))[1]
        if ratio is not None and (history or fresh or cached):
            best.append(f"Largest sampled word overlap {ratio:.0%}. This measures wording similarity.")
        for signal in r.get("details",{}).get(lead,([],0))[0]:
            if any(x in signal for x in ("verified-net","top-ten","outcome adjustment","median")):
                best.append(clean(signal,155))
    best.extend([f"**Title confidence** · {label}. Buyer appeal is a heuristic. CTR is unmeasured.",
                 "Check rights to named settings and moderation requirements. Use only accurate, permitted references."])
    alternatives=[]
    for idx,title in enumerate(titles[1:],1):
        tokens=[t for t in title.split() if words(t)&words(scene+" "+i["name"])]
        cue=" ".join(tokens[:4]) or "story-led wording"
        alternatives.append(f"**{idx:02}   {clean(title,80)}**\nSearch cue · {clean(cue,60)}\n{clean(rationale(r,title),215)}")
    if len(titles)<r.get("requested",11):
        alternatives.append("Fewer distinct names passed the checks. Add the actual location or subject for more options.")
    if not alternatives:
        alternatives.append("Only the lead was requested.")
    keys=["**Queries to compare**"," · ".join(clean(t,65) for t in terms[:6]) or "No verified topic.",
          "Listing counts measure sampled supply. They cannot establish search volume."]
    if history:
        for k in m["keywords"][:8]:
            pace=f" · {k['median_week']:+.1f} favorites/week median" if k["median_week"] is not None else ""
            keys.append(f"**{clean(k['phrase'])}** · {k['sample_matches']} indexed · {k['count']} related peers{pace}")
        keys.extend(panel(p) for p in r["vis"]["profiles"][:3])
    for x in searches:
        hit=x.get("positions",{}).get(i["id"])
        if hit:
            keys.append(f"Your listing · #{hit[0]} for {clean(x.get('effective_query',x['query']))} on this sample.")
    keys.extend(audit(searches) if searches else ["No Marketplace search attempted."])
    rivals=["**Closest comparisons**",*(comparisons or ["No verified scene match in the available evidence. Competition remains unknown."]),
            "Positions describe sampled mixed-category results only. ? means unknown. Favorites cannot establish sales."]
    if r.get("comparison"):
        rivals.insert(1,"Requested comparison · "+link(r["comparison"]))
    if history and m["median"] is not None:
        rivals.insert(1,f"Comparable median {m['median']:+.2f} favorites/day · {len(m['dist'])} measured")
    from background_editor import identify
    from background_angles import positioning
    from omega_copy import safe_listing
    known=editor or identify(scene)[0]
    rewrite=(known.copy if known and known.copy else positioning(scene)[1]) or (
        f"Step into {scene}. What happens next is up to you." if scene and safe_listing(scene) and lead else "")
    copy=["**Suggested description**",code(rewrite) if rewrite else "Confirm the scene before rewriting the listing.",
          "Keep rights notices and accurate attribution where required. Test this separately from the title."]
    action=[]
    if r.get("confirm_id"):
        action.append(f"Listing matches proposal #{r['confirm_id']}. Only if you just applied it, confirm with !applied {r['confirm_id']}.")
    elif r["active"]:
        action.append(f"Keep experiment #{r['active']['id']} isolated. Save these drafts until it ends.")
    elif r.get("rec_id"):
        action.append(f"Proposal #{r['rec_id']} · after a manual title-only edit, confirm with !applied {r['rec_id']}.")
    elif not history:
        action.append("Recheck history and active tests before editing. No experiment started.")
    elif d["verdict"] in ("HEALTHY","SCALE","BREAKOUT","RECOVERING"):
        action.append("Keep the current listing. Save the replacement for a future test.")
    else:
        action.append("Keep the original during baseline collection. No new test confirmed.")
    action.extend(["**Baseline** · Save the title, price, favorites and linked purchases. Repeat the same keyword searches for 14 days.",
                   "**One change** · Test only the title. Hold description, price and promotion fixed.",
                   "**Review** · Use !experiments on days 1, 3, 7, 14 and 30 for confirmed title tests. Compare equal 14-day windows with stable peers.",
                   "**Reversal** · Consider restoring the original after a weaker matched result. If exposure or records are incomplete, keep measuring. No Roblox edits made."])
    if r.get("portfolio_summary"):
        action.extend(r["portfolio_summary"])
    sections=[("Overview",overview),("Best Title",best),("Alternatives",alternatives),("Keywords",keys),
              ("Competitors",rivals),("Description",copy),("Recovery",action)]
    return {name:pages(f"Revive  /  {name}",lines,30) for name,lines in sections}


class RecoveryView(discord.ui.View):
    def __init__(self,uid,sections,flags,refresh):
        super().__init__(timeout=600)
        self.uid,self.sections,self.refresh=uid,sections,refresh
        self.lock=asyncio.Lock()
        self.section=next((v for k,v in {"titles":"Best Title","keywords":"Keywords","competitors":"Competitors",
                          "compare":"Competitors","recovery":"Recovery","history":"Recovery"}.items() if k in flags),"Overview")
        self.index=0
        self.controls()

    def controls(self):
        self.clear_items()
        picker=discord.ui.Select(placeholder="Jump to a section",options=[
            discord.SelectOption(label=f"{n} · {name}",value=name,default=name==self.section)
            for n,name in enumerate(self.sections,1)])
        async def choose(interaction):
            await self.move(interaction,picker.values[0])
        picker.callback=choose
        self.add_item(picker)
        for action in ("Previous","Next","Refresh"):
            button=discord.ui.Button(label=action,style=discord.ButtonStyle.secondary)
            async def click(interaction,act=action):
                await self.move(interaction,act)
            button.callback=click
            self.add_item(button)

    def embed(self):
        group=self.sections[self.section]
        e=group[self.index].copy()
        part=f" · part {self.index+1}/{len(group)}" if len(group)>1 else ""
        e.set_footer(text=f"Revive · {list(self.sections).index(self.section)+1}/7{part} · Refresh reads stored data")
        return e

    async def interaction_check(self,interaction):
        if interaction.user.id==self.uid and is_owner(self.uid) and not self.is_finished():
            return True
        await interaction.response.send_message("Private report unavailable.",ephemeral=True)
        return False

    async def move(self,interaction,action):
        await interaction.response.defer()
        async with self.lock:
            if self.is_finished():
                return
            if action=="Refresh":
                if not authorize_command("revive",self.uid).allowed:
                    return await interaction.followup.send("Refresh limit reached.",ephemeral=True)
                try:
                    self.sections=await asyncio.wait_for(self.refresh(),40)
                except Exception as exc:
                    from revive_background import stage
                    stage("refresh","failed",error=type(exc).__name__)
                    return await interaction.followup.send("Refresh failed. Previous report retained.",ephemeral=True)
                self.index=0
            elif action in self.sections:
                self.section,self.index=action,0
            else:
                positions=[(s,n) for s,group in self.sections.items() for n in range(len(group))]
                cursor=positions.index((self.section,self.index))
                self.section,self.index=positions[(cursor+(1 if action=="Next" else -1))%len(positions)]
            self.controls()
            await interaction.edit_original_response(embed=self.embed(),view=self,allowed_mentions=discord.AllowedMentions.none())

    async def on_timeout(self):
        async with self.lock:
            await expire(self)
