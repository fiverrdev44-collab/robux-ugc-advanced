"""Render one shared background analysis snapshot, without new network requests."""
from datetime import datetime


from background_editor import Scene, identify, rank, reason, tier, shorten
from background_ranking import words
from background_research import format_research
from category_creator_learning import format_creator_learning
from vanta_ui import card, clean, pages, AMBER

TIERS = ("Direct scene", "Same franchise or related scene", "Similar gaming environment",
         "Adjacent aesthetic", "Broad category")


def stamp(value):
    try:
        dt = datetime.fromisoformat(str(value))
        if dt.tzinfo:
            return f"<t:{int(dt.timestamp())}:R>"
    except (TypeError,ValueError,OverflowError,OSError):
        pass
    return "time unknown"


def competitors(scene, facts, evidence, database, searches, market):
    changes = {r["asset_id"]:r.get("favorite_change_14d") for r in database.get("rows",[])}
    history = {r["asset_id"]:r.get("measured") for r in market.get("related",[])}
    groups = [[] for _ in TIERS]
    availability={int(r["id"]):r["isForSale"] for s in searches for r in s["rows"]
                  if type(r.get("isForSale")) is bool}
    for row in evidence.get("background_sample",[]):
        iid = row["asset_id"]
        if not iid:
            continue
        level = tier(scene,facts,row["name"])
        details = []
        if row.get("creator"):
            details.append(clean(row["creator"],42))
        if iid in availability:
            details.append("on sale" if availability[iid] else "off sale")
        for key,fmt in (("favorites","{:,} favorites"),("price","R${:,}")):
            if row.get(key+"_known") and row.get(key) is not None:
                details.append(fmt.format(row[key]))
        g = history.get(iid) or {}
        if type(changes.get(iid)) is int:
            details.append(f"{changes[iid]:+} favorites within 14d")
        elif g and not g["stale"]:
            details.append(f"{g['favorite_delta']:+} favorites / {g['days']:g}d")
        for s in searches:
            hit = s.get("positions",{}).get(iid)
            if hit:
                details.append(f"#{hit[0]} for “{clean(s.get('effective_query',s['query']),42)}” {stamp(hit[1])}")
        link = f"[{clean(row['name'],80)}](https://www.roblox.com/catalog/{iid})"
        groups[level].append(link+"\n"+" · ".join(details or [evidence["sources"][iid]]))
    result = []
    for label,group in zip(TIERS,groups):
        for start in range(0,len(group),5):
            result.extend(pages(label,group[start:start+5],5))
    return result, len(groups[0])


def resolve_scene(notes,draft,query,review,vision):
    known,facts = identify(notes or draft)
    if vision.get("visual_scene_disagreement"):
        known,facts = None,query
    anchor = shorten(review.get("scene") or facts or draft or query,48)
    if not known and facts and len(facts.split())<=5 and not review.get("ip_caution") and not vision.get("visual_scene_disagreement"):
        anchor = shorten(facts,48) or anchor
    return known or Scene(anchor,anchor),facts


def shortlist(notes,draft,query,review,evidence,market,study,vision):
    scene,_ = resolve_scene(notes,draft,query,review,vision)
    return rank(scene,review,evidence,market,study,notes)


def render(notes, query, review, evidence, database, searches, market, learning, study,
           vision, diagnostics, *, explore=False, catalog=False, draft=""):
    from omega_identity import request
    count,angles = request(notes)
    scene,facts=resolve_scene(notes,draft,query,review,vision)
    rivals,direct = competitors(scene,facts,evidence,database,searches,market)
    stored = database.get("rows",[])
    counts = (f"{database['total']:,} indexed · {len(stored):,} stored matches"
              if database.get("status")=="complete" else "Stored index unavailable")
    ids = {row["id"] for s in searches for row in s["rows"]}
    sampled = [s for s in searches if s["pages"]]
    fresh = [s for s in sampled if s["new_pages"]]
    status = ("Live verification unavailable" if not sampled else
              "Cached search only" if not fresh else
              "Live sample" if all(s["status"]=="complete" and s["new_pages"] for s in searches)
              else "Partial live coverage")
    check = max((str(s["observed_at"]) for s in sampled),default=None)
    if any(s["status"]=="rate_limited" for s in searches) and not fresh:
        status = "Live verification unavailable" + (" · cached results" if sampled else "")
    coverage = status + (f" · {len(ids)} sampled · {stamp(check)}" if sampled else "")
    growth_sample = stored
    if scene.identity:
        growth_sample = [r for r in stored if tier(scene,facts,r.get("name") or "")==0]
    moves = [r["favorite_change_14d"] for r in growth_sample if type(r.get("favorite_change_14d")) is int]
    growth = (f"{sum(x>0 for x in moves)}/{len(moves)} stored matches gained favorites (within 14d)"
              if moves else "No paired 14-day observations in stored matches")
    if scene.identity:
        growth = "Direct scene · "+growth
    overview = f"{counts}\n{coverage}\n{growth}"
    market_lines = [overview]
    if not catalog:
        market_lines.append(f"**{direct} direct** among {len(evidence.get('background_sample',[]))} shortlisted titles")
    for s in searches:
        label = "new pages" if s["new_pages"] else "cached" if s["pages"] else "unavailable"
        market_lines.append(f"**{clean(s['query'])}** · {label} · {len(s['rows'])} backgrounds in {s['pages']} pages · {stamp(s['observed_at'])}")
    market_lines.append("Search positions come from sampled API results. Personalization and paid placement are unknown.")
    for angle in market.get("angles",[]):
        creators,n = angle["creator_counts"]
        share = f" · largest creator {angle['top_share']:.0%} of {n} known" if n else ""
        busy = " · crowded sample" if angle["sample_matches"]>=10 else ""
        market_lines.append(f"**{clean(angle['phrase'])}** · {angle['sample_matches']} listed · {angle['recent_30d']} new in 30d · {creators} creators{share}{busy}")
    market_lines.extend(market.get("visibility") or [])
    market_lines.append("Coverage is incomplete. Missing matches do not prove an opening. Favorites cannot establish sales or CTR.")
    growth_lines = [growth,*database.get("history",[])]
    if evidence.get("tiers"):
        market_lines.append("**All unique title matches by relevance**")
        market_lines.extend(f"{label} · {evidence['tiers'][k]}" for k,label in enumerate(TIERS))
    for a in market.get("angles",[]):
        if a.get("median_week") is not None:
            growth_lines.append(f"{clean(a['phrase'])} · median {a['median_week']:+g} favorites / ~7d ({a['weekly_n']} items)")
    if market.get("history_capped"):
        growth_lines.append("Snapshot limit reached. Growth coverage is partial.")
    sales = []
    if study.get("personal") and study.get("verified_assets"):
        sales.append(f"**{study['verified_assets']} assets with verified net · 30 days**\nCurrent titles may differ from wording at purchase.")
        for net,topic,assets,units in study.get("store",[]):
            sales.append(f"**{clean(topic)}** · R${net} verified net · {units} records across {assets} items")
    sales.extend(study.get("private_lines",[]))
    if study.get("ideas") is not None:
        public = dict(study,personal=False)
        growth_lines.extend(format_research(public).splitlines())
    details = [*diagnostics,*study.get("coverage",[]), f"Index · {database.get('status')} · {stamp(database.get('latest_refresh'))}",
               f"Scene research · {market.get('status','unavailable')} · {stamp(market.get('newest_fetch'))}"]
    for s in searches:
        if s.get("retry_in_seconds"):
            details.append(f"Retry after {s['retry_in_seconds']} seconds")
        details.append(f"{clean(s['query'])} · {s['status']} · {clean(s.get('error'))} · {s['rows_seen']} results inspected")
    panels = {"Overview":[]}
    if vision.get("visual_verification_notes"):
        details.extend(clean(n,200) for n in vision["visual_verification_notes"])
    details.extend(f"{clean(k)} · {clean(v)}" for k,v in review.get("passes",{}).items())
    if catalog:
        panels["Overview"] = [card("Background intelligence",overview+"\n\nOpen Growth for market history. See the attached catalog for individual records.",title="Avatar Backgrounds")]
    else:
        ranked = rank(scene,review,evidence,market,study,notes)[:count]
        if not ranked:
            limitation = scene.identity.uncertain if scene.identity and scene.identity.uncertain else ""
            panels["Overview"] = [card("Background intelligence",overview+"\n"+limitation+"\nAdd a specific setting or subject to generate grounded titles.",color=AMBER)]
        else:
            from background_observatory import verification
            title = ranked[0]["title"]
            database["decisions"]=ranked
            market_lines.extend(verification(database,searches,title))
            if title not in database.get("finalists",[]):
                details.append("No dedicated finalist pass confirmed. Check the per-query observations.")
            live_direct=any(tier(scene,facts,r.get("name") or "")==0 for s in fresh for r in s["rows"])
            stored_direct=any(tier(scene,facts,r.get("name") or "")==0 for r in stored)
            confidence = ("Cross-checked sample" if live_direct and stored_direct and
                          database.get("status")=="complete" else "Limited")
            comparison = [f"**Evidence** · {confidence} · editorial judgments only"]
            for row in ranked[:3]:
                axes=row["axes"]
                comparison.append(f"**{clean(row['title'])}**\n{clean(row['why'],195)}\n"
                      f"Search fit {axes['search']:g}/3 · appeal hypothesis {axes['appeal']}/2 · "
                      f"store terms {'supported' if axes['store'] else 'unconfirmed'} · editorial {axes['editorial']:g} pts")
            comparison.append("Lead challenged by up to four rivals on subject fit, hook, store terms, editorial quality and overlap. No click or conversion data.")
            panels["Compare Titles"]=pages("Compare titles",comparison)
            description = scene.copy or shorten(review.get("description"),280) or scene.label
            rights = bool(scene.brand or review.get("ip_caution") or review.get("requested_franchise_used"))
            caution = "Confirm rights to the named setting before publishing." if rights else ""
            action = (f"Try a roleplay angle alongside the scene name for {scene.audience.lower()}." if explore and scene.audience else
                      "Compare the scene name with a personal invitation in Ranked Titles." if explore else
                      "Check the closest competing names before committing." if direct else
                      "Test the clearest scene name first. Keep the price fixed.")
            if not sampled:
                action = "Recheck live competition before publishing."
            alternatives = "\n".join(f"{n}   {clean(r['title'])}" for n,r in enumerate(ranked[1:4],1))
            context = (f"{direct} direct matches in {len(evidence.get('background_sample',[]))} shortlisted listings"
                       if rivals else "No direct comparison available")
            context+=f"\nEvidence · {confidence}"
            if scene.audience:
                context += f"\nAudience hypothesis · {scene.audience}"
            if len(ranked)<count:
                context += f"\n{len(ranked)} of {count} requested names passed relevance and duplication checks."
            text = (f"**{clean(scene.label,70)}**   /   Avatar Background\n{clean(ranked[0]['why'],180)}\n{caution}\n"
                    f"\n**Description**\n{clean(description,190)}\n\n**Backups and alternative**\n{alternatives}"
                    f"\n\n**Market snapshot**\n{overview}\n{context}\n\n**Next move**\n{action}")
            panels["Overview"] = [card("Creative direction" if explore else "Background intelligence",text,
                                       title=clean(title,80),color=AMBER if not sampled else None)]
            items = []
            for n,r in enumerate(ranked,1):
                brand = " · brand dependent" if scene.brand and words(scene.brand)<=words(r["title"]) else ""
                items.append(f"**{n:02}   {clean(r['title'])}**{brand}\n{clean(r['why'],200)}\n")
            panels["Ranked Titles"] = pages("Editorial ranking",items,4)
            strategy = [action, caution]
            identity = scene.identity
            if identity:
                free = next((r for r in ranked if not any(words(alias)<=words(r["title"]) for alias in identity.aliases())),None)
                if free:
                    strategy.append("Without the franchise name · **"+clean(free["title"])+"**. Check location rights separately.")
                panels["Audience"] = pages("Audience",[
                    f"**{clean(identity.franchise)}** · {clean(identity.short)}",
                    "Map or place · "+clean(identity.map or "unspecified"),
                    "Location · "+clean(identity.location or "unspecified"),
                    "Supplied details · "+clean(", ".join(identity.landmarks) or "no additional landmarks"),
                    f"**Hypothesis** · {clean(scene.audience)}. Try shared locations for recognition and return visits for nostalgia.",
                    "Community term · Intel Room / Intelligence Room" if "intel" in identity.location.lower() else "",
                    identity.rights])
            if len(ranked)>1:
                winner,next_best = ranked[:2]
                strategy.append(f"**Why this lead** · {clean(winner['why'])} Runner-up · {clean(next_best['why'])}")
            details.append("Editorial points reward subject coverage, recognition, early placement, intent and brevity. History, store terms, overlap and supply affect final order. No probabilities.")
            details.extend(f"{clean(r['title'])} · {r['fit']:g} editorial · {r['evidence_delta']:+g} adjustments" for r in ranked)
            if facts:
                strategy.append(f"**Creator** · {clean(facts,160)}")
            from background_intelligence import scene_phrase
            image = scene_phrase(vision,"")
            strategy.append("**Image model** · "+(clean(image) if image else "No independent image observations"))
            if vision.get("visual_scene_disagreement"):
                strategy.append("Image observations conflict with the supplied name. Check the setting before use.")
            if scene.audience:
                strategy.append(f"**Audience hypothesis** · {scene.audience}")
            if scene.brand:
                strategy.append(f"Named reference · {scene.brand} / {scene.subject}. For an unbranded route, describe only the visible setting.")
            if draft:
                match = any(draft.casefold()==t.casefold() for t in evidence.get("observed_names",[]))
                strategy.append(f"Draft · {clean(draft)} · "+("sampled title collision" if match else "uniqueness unverified"))
            strategy.extend(["**How to choose**",
                f"Use **{clean(title)}** for recognition. "+(
                f"Try **{clean(ranked[1]['title'])}** if you prefer a different angle." if len(ranked)>1 else ""),
                "Order reflects editorial fit, phrase history, sampled competition and eligible store words. No click data."])
            signals = {sig for row in ranked for sig in row["signals"]}
            if not sales:
                strategy.append("No eligible personal sales evidence available for this report.")
            strategy.extend(sorted(signals) or ["No qualifying historical or store boost for these names."])
            panels["Strategy"] = pages("Strategy",strategy,10)
            panels["Experiments"] = [card("Experiments","**Title test plan**\nRecord the current title, price, placement and verified purchases. Change only the title. Compare equal 14-day windows. Check for missing transactions before interpreting the result.\n\nNo test started. Use Autopsy on the published asset to review eligibility.")]
            short = description
            emotional = f"{scene.subject}. Feels like I never left." if scene.identity else "I saved this little moment for you."
            if scene.subject=="Combine":
                emotional = "I remember when this place was ours."
            search = f"Avatar background featuring {scene.label}."
            if scene.identity and scene.identity.location=="Intel Room":
                search = f"{scene.identity.franchise} · {scene.identity.map} Intelligence Room avatar background."
            copy = "\n".join("```\n"+s.replace("`","’")+"\n```" for s in [title,short,emotional,search])
            panels["Listing Copy"] = [card("Listing copy",copy+"\n"+caution)]
    panels["Competitors"] = rivals
    panels["Marketplace"] = pages("Marketplace",market_lines)
    panels["Growth"] = pages("Growth",growth_lines)
    if learning:
        panels["Growth"].extend(pages("Creator patterns",format_creator_learning(learning).splitlines()[2:]))
    panels["Personal Sales"] = pages("Personal sales",sales)
    panels["Sources"] = pages(database.get("mode","deep")+" · sources",database.get("sources",[]))
    visibility = list(database.get("observatory",[]))+list(market.get("visibility") or [])
    for row in evidence.get("background_sample",[]):
        hits = [(s.get("effective_query",s["query"]),s["positions"][row["asset_id"]][0])
                for s in searches if row["asset_id"] in s.get("positions",{})]
        if hits:
            visibility.append(f"**{clean(row['name'])}** · "+ " · ".join(f"{clean(q,45)} #{n}" for q,n in hits))
    panels["Search Visibility"] = pages("Search visibility",visibility)
    panels["Diagnostics"] = pages("Diagnostics",details)
    return {k:v for k,v in panels.items() if v}
