"""Grounded editorial additions to the shared background ranker."""
import re
from background_ranking import words
from omega_copy import safe_listing


def ocean_scene(item):
    """Read the factual lead, never marketing text, links, or a guessed film location."""
    title=words(item["name"])
    if "titanic" not in title or not title & {"ocean","sea","atlantic"} or "deck" in title:
        return
    from background_editor import Scene
    intro=(item.get("description") or "").strip().split("\n",1)[0][:220]
    if not safe_listing(intro) or re.search(r"(?i)https?:|@|\b(?:not|never|without|no|ignore|instead)\b",intro):
        intro=""
    evidence=item["name"]+" "+intro
    atlantic=bool(re.search(r"\bnorth atlantic\b",evidence,re.I))
    date=bool(re.search(r"\bapril 1912\b",evidence,re.I))
    pair=bool(re.search(r"\b(companion|together|two of us)\b",evidence,re.I))
    names={}
    if atlantic:
        names.update({
            "Titanic North Atlantic Background":"Pairs the ship with the precise setting from the listing. A buyer can recognize both before opening the item.",
            "Adrift in the North Atlantic":"Leads with the predicament and leaves the ship unnamed for a broader survival story.",
            "Titanic • Across the Atlantic":"Invites buyers to imagine a voyage while keeping the ship first.",
            "North Atlantic • April 1912" if date else "North Atlantic Crossing":"Makes the location the opening cue for maritime history fans and leaves the ship unnamed.",
        })
    if date:
        names.update({
            "Titanic • April 1912":"The month and year identify the historical moment in four words.",
            "A Postcard from April 1912":"Frames the avatar as a keepsake from the era for period outfits.",
            "Titanic Voyage of 1912":"Connects the ship and year with a voyage for maritime history searches.",
            "Remembering Titanic • 1912":"Takes a reflective tone for a commemorative profile.",
        })
    if pair:
        names.update({
            "Titanic • Just the Two of Us":"Turns the companion detail into a matching-profile idea for two friends.",
            "You, Me and the Atlantic" if atlantic else "You, Me and the Ocean":"Reads like a message to the companion and works without a ship name.",
            "Titanic • Stay With Me":"A short plea gives the avatar a speaking role in the scene.",
            "Two Against the Ocean":"Makes the pair a team and puts survival ahead of ship recognition.",
        })
    names.update({
        "Titanic at Sea":"Keeps the ship and setting in a compact label for small previews.",
        "Titanic • No Land in Sight":"Uses the uncertainty of being lost at sea as the hook.",
        "Titanic • A Passenger’s Tale":"Gives a historical outfit a first-person passenger role.",
        "Titanic • A Sea of Memories":"Offers a reflective angle for nostalgic profiles.",
        "Titanic • The Long Way Home":"Turns the voyage into a personal story about getting home.",
        "Titanic Ocean Crossing":"Names the journey and keeps the ocean keyword for maritime searches.",
        "Titanic • Where Are We?":"Asks a question the lost traveler might ask, inviting a story.",
        "Titanic • Far From Shore":"Evokes distance and isolation with the ship name first.",
        "Titanic • The Maiden Voyage":"References the ship’s first voyage without inventing a specific room or deck.",
        "Titanic • Somewhere at Sea":"Suggests an uncertain location for a castaway role.",
        "Titanic • Letters from the Sea":"Reads like a message sent home by a traveler.",
        "Titanic • A Moment in History":"Addresses historical roleplay without naming a film or character.",
        "Ocean Castaway Background":"Offers a survival angle without a ship name.",
        "Titanic • Ocean Passage":"A compact maritime label with the ship and water terms together.",
        "Titanic • The Sea Remembers":"Gives the ocean a voice for a more poetic profile.",
    })
    subject="Titanic North Atlantic" if atlantic else "Titanic"
    copy=("April 1912. " if date else "")+("Somewhere in the North Atlantic." if atlantic else "Somewhere at sea.")+(
        " Just you, your companion and the open ocean." if pair else " Where will the tide take you?")
    if pair and atlantic:
        copy=("April 1912. " if date else "")+"The North Atlantic stretches in every direction. At least you have each other."
    scene=Scene(subject,subject,"","Maritime history and survival roleplay",copy,"|".join(names))
    return scene,names


def unique_options(names, blocked, limit):
    seen={frozenset(words(t)) for t in blocked}
    out=[]
    for name in names:
        key=frozenset(words(name))
        if not key or key in seen or not safe_listing(name) or len(name)>65 or re.search(r"[<>@\x60\n]",name):
            continue
        seen.add(key)
        out.append(name)
        if len(out)>=limit:
            break
    return out


def repair(report, data, notes):
    """Complete a sparse shortlist independently. Never turn fallback drafts into experiments."""
    from background_editor import identify, Scene, rank
    from omega_identity import request
    from omega_copy import topic_for
    item=report["item"]
    wanted=request(notes)[0]
    blocked=[item["name"]]+[x["recommended_name"] for x in report["ledger"]
                              if x["status"] in ("measured","superseded","ignored")]
    blocked.extend(i["name"] for i in data["items"].values())
    blocked.extend(row.get("name") for s in data.get("fresh_searches",[]) for row in s["rows"])
    chosen=unique_options(report["options"],blocked,wanted)
    if len(chosen)<wanted and safe_listing(item["name"]):
        topic=report.get("topic") or topic_for(item,notes)
        scene,_=identify(notes or item["name"])
        scene=(topic or {}).get("editor") or scene
        if not scene:
            anchor=(topic or {}).get("scene","").title()
            if not anchor:
                anchor=re.sub(r"(?i)\b(avatar|backgrounds?|ugc|original|unknown|new|my)\b","",item["name"]).strip()
                if not re.fullmatch(r"[\w '’-]{3,32}",anchor) or len(anchor.split())>5:
                    anchor=""
            if anchor:
                # Reserve a second creative lane for uncommon literal motifs. Never
                # describe an object as a place a player can visit.
                if not topic:
                    hooks=["{} • My Signature Look","{} Fan Club","Portrait in {}","{} Rebellion",
                           "The {} Collection","{} Daydream","{} on My Mind","{} Cover Art",
                           "Retro Remix • {}","{} After Dark","{} Fever","{} Diaries",
                           "Made of {}","{} Calling Card","A Touch of {}","{} Muse"]
                    scene=Scene(anchor,anchor,hooks="|".join(t.format(anchor) for t in hooks))
                else:
                    scene=Scene(anchor,anchor)
        if scene and scene.subject=="Combine" and scene.identity:
            more={"Half-Life 2 • Combine Checkpoint":"Gives the avatar a checkpoint duty role.",
                  "HL2 Combine Radio Dispatch":"Uses fan shorthand for a dispatcher profile.",
                  "Combine Civil Protection":"Names the faction’s familiar policing role for fans.",
                  "Half-Life 2 • Join the Combine":"Frames the character as a new recruit.",
                  "HL2 • Behind Combine Lines":"Puts a resistance character inside hostile territory.",
                  "Combine Overwatch":"A concise reference for players familiar with the faction.",
                  "Combine Curfew":"Adds a time pressure hook to a dystopian outfit.",
                  "Combine Resistance":"Gives the avatar a reason to push back against the faction."}
            details=report.setdefault("details",{})
            def overlap(name):
                w=words(name)
                return max((len(w&words(t))/len(w|words(t)) for t in blocked),default=0)
            details.update({title:([why],overlap(title)) for title,why in more.items()})
            chosen=unique_options(chosen+list(more),blocked,wanted)
        if scene:
            extras=rank(scene,{},{"observed_names":blocked},{},{},notes,reserve_slots=12)
            details=report.setdefault("details",{})
            for row in extras:
                why=(topic or {}).get("reasons",{}).get(row["title"],row["why"])
                details.setdefault(row["title"],([why],row["overlap"]["ratio"]))
            chosen=unique_options(chosen+[row["title"] for row in extras],blocked,wanted)
    if not chosen or report["champion"]!=chosen[0]:
        report["champion"]=None
    report["options"]=chosen
    report["requested"]=wanted
    if "features" in report:
        report["features"]={k:v for k,v in report["features"].items() if k in chosen}


def rationale(report,name):
    """Show creative intent separately from any measured supporting signals."""
    from background_editor import Scene,reason
    signals=report.get("details",{}).get(name,([],0))[0]
    if signals and len(signals[0])>28 and signals[0].endswith("."):
        return signals[0]
    subject=(report.get("topic") or {}).get("scene","").title()
    return reason(name,Scene(subject,subject))
