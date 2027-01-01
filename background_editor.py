"""Scene interpretation and editorial choices for the interactive report."""
from dataclasses import dataclass
import re
from omega_identity import game, game_pool, extract, request, classify

from background_creative_titles import brand_sensitive_title, requested_background_franchise
from background_ranking import words, rank_options
from description_quality import fact_source


@dataclass(frozen=True)
class Scene:
    label: str
    subject: str
    brand: str = ""
    audience: str = ""
    copy: str = ""
    hooks: str = ""
    identity: object = None


# Editorial options are writing, never evidence. Avoid inferring visible props.
SCENES = (
    Scene("Halo Infinite Vallaheim", "Vallaheim", "Halo Infinite", "Multiplayer nostalgia",
          "One more match in Vallaheim.",
          "Vallaheim Background|Return to Vallaheim|Vallaheim Multiplayer Map|Last Stand at Vallaheim|Vallaheim Spawn Point|Remember Vallaheim?|Vallaheim in Overtime|Meet Me on Vallaheim|Vallaheim Match Day|Vallaheim Squad Reunion|Home Turf • Vallaheim|Vallaheim Lobby"),
    Scene("TF2 Intel Room", "Intel Room", "TF2", "Capture the flag players",
          "Someone has to guard the intel.",
          "Intel Room Background|Guard the Intel|Intel Room on Lockdown|Behind Enemy Lines • Intel Room|Intel Room Standoff|Last Defense of the Intel|Intel Room Break In|Meet Me in the Intel Room|Capture the Intel|Intel Room Overtime|Where the Intel Waits|Hold the Intel Room"),
    Scene("Half-Life 2 City 17", "City 17", "Half-Life 2", "Story game nostalgia",
          "You remember the way back to City 17.",
          "City 17 Background|Welcome to City 17|City 17 Resistance|Escape From City 17|City 17 Arrival|Lost in City 17|City 17 Calling|Another Day in City 17|City 17 Lockdown|Postcard From City 17|City 17 After Hours|Next Stop City 17"),
    Scene("Portal Test Chamber 0", "Test Chamber 0", "Portal", "Puzzle game nostalgia",
          "Every test starts somewhere.",
          "Test Chamber 0 Background|Welcome to Test Chamber 0|Chamber Zero Puzzle Room|First Trial • Chamber 0|Test Chamber 0 Reboot|Escape Test Chamber 0|Chamber Zero Orientation|Inside Test Chamber 0|Chamber 0 Test Subject|Back to Chamber Zero|Test Chamber 0 Loading|Chamber Zero Experiment"),
    Scene("Japanese Neon Arcade", "Japanese Neon Arcade", "", "Retro gaming",
          "One more credit before closing.",
          "Japanese Neon Arcade Background|Japanese Neon Arcade After Hours|Last Credit at the Neon Arcade|Japan Arcade After Hours|Neon Arcade High Score|Player Two in Japan|Neon Arcade Date|Insert Coin • Japanese Arcade|Arcade Nights in Japan|Neon Continue Screen|Japan Arcade Club|Game Over in Neon|Neon Arcade Regular"),
    Scene("Strawberry Milk Love Letter", "Strawberry Milk Love Letter", "", "Romantic avatar styling",
          "A little pink confession, just for you.",
          "Strawberry Milk Love Letter|Dear Strawberry Milk|Signed With Strawberry Milk|A Strawberry Milk Crush|Strawberry Love Notes|Strawberry Milk Confession|Strawberry Milk Valentine|Sealed With Strawberry Love|Love Letter in Pink|Strawberry Milk Pen Pal|P.S. I Love Strawberry Milk|Strawberry Milk for Two"),
    Scene("ROGUE Paparazzi Magazine", "Paparazzi Magazine", "ROGUE", "Celebrity roleplay",
          "Tomorrow’s headline is you.",
          "Paparazzi Magazine Background|Caught by the Paparazzi|Magazine Cover Star|Paparazzi Exclusive|Front Page Fame|Paparazzi Flash Frenzy|Magazine Issue No. 1|Camera Ready Cover Girl|Paparazzi Off Duty|Celebrity Cover Story|The Paparazzi Edit|Make the Headlines"),
    Scene("Luxury Presidential Red Carpet", "Presidential Red Carpet", "", "VIP roleplay",
          "The carpet is yours.",
          "Presidential Red Carpet Background|Luxury Red Carpet Arrival|Presidential Entrance|Red Carpet VIP|Walk the Presidential Carpet|Red Carpet Guest of Honor|Presidential Spotlight|Red Carpet Royal Treatment|State Visit in Style|Red Carpet Debut|Presidential Gala Night|My Red Carpet Moment"),
)


def identify(notes):
    notes = re.sub(r"(?i)^(?:please )?(?:use|include|keep|put) [^.]+?in (?:the |my )?title[.!?]\s*", "", notes)
    facts = extract(notes)
    g = game(facts)
    if g and (g.subject or g.uncertain):
        copy = f"One more round on {g.map}." if g.map and g.audience.endswith("shooters") else f"Back in {g.subject}."
        from background_lanes import specialty,SETS
        key=specialty(g)
        if key:
            copy=SETS[key][1]
        if g.subject=="Combine":
            copy = "Pick a side."
        if g.location=="Intel Room":
            copy = "Who’s watching the intel?"
        return Scene(g.label,g.subject,g.supplied,f"{g.franchise} players · {g.audience}",copy,identity=g),facts
    from background_lanes import theme,SETS
    key=theme(facts)
    if key:
        audience,copy,hooks=SETS[key]
        subject=hooks.split("|")[0]
        return Scene(subject,subject,"",audience,copy,hooks),facts
    for scene in SCENES:
        if words(scene.label) <= words(facts):
            return scene, facts
    return None, facts


def tier(scene, facts, name):
    if scene.identity:
        return classify(scene.identity,name)
    terms = words(name)
    subject = words(scene.subject)
    brand = words(scene.brand)
    hits = subject & terms
    if subject and subject <= terms:
        return 0
    if (brand and brand <= terms) or len(hits) >= 2 and len(hits) >= len(subject)*.6:
        return 1
    games = {"tf2","halo","multiplayer","spawn","gaming","game","arcade","portal","fps"}
    if games & words(scene.label) and games & terms:
        return 2
    def stems(w):
        return {t.rstrip("s") for t in w if len(t)>2}
    return 3 if stems(words(facts)) & stems(terms) else 4


def shorten(value, length=56):
    value = " ".join(str(value or "").split())
    return value if len(value)<=length else value[:length].rsplit(" ",1)[0] if " " in value[:length] else ""


def rank(scene, review, evidence, market, study, notes, reserve_slots=0):
    """Prefer named identity, then editorial order and existing market tie breaks."""
    from background_intelligence import _is_untrusted_instruction
    from omega_scoring import evaluate
    from background_lanes import clean_title,compare
    count,angles = request(notes)
    count += reserve_slots
    identity = scene.identity or game(scene.label)
    if (identity and identity.uncertain) or _is_untrusted_instruction(scene.subject):
        return []
    if re.fullmatch(r"(?i)(?:unknown |original |new |my |avatar )*(?:backgrounds?|scene|image)?",scene.subject):
        return []
    subject = shorten(scene.subject, 44)
    if not subject:
        return []
    generated = [name for name in review.get("options", [])
                 if not re.match(r"(?i)^(quiet|forgotten|endless|silent|hidden) ",name)
                 or name.split()[0].casefold() in words(notes)]
    candidates = scene.hooks.split("|") if scene.hooks else generated
    if scene.hooks:
        # A creator's concrete detail takes priority over a generic memory hook.
        facts = words(identify(notes)[1])
        features = [
            ("ringworld","Under the Ringworld"),
            ("mountains","Multiplayer in the Mountains"),
            ("pine","Among the Pines"),
            ("rain","In the Rain"),
            ("sunset","at Sunset"),
        ]
        for token,hook in features:
            if token in facts and (token not in {"mountains","ringworld"} or scene.subject=="Vallaheim"):
                candidates.insert(2,f"{subject} {hook}")
        if scene.subject=="Vallaheim" and {"ringworld","mountains"}<=facts:
            candidates.insert(3,"Mountains Beneath the Ringworld")
    elif len(words(subject))>=2 and "background" not in subject.lower() and not brand_sensitive_title(subject,notes):
        candidates.insert(0,subject+" Background")
    if scene.brand and not brand_sensitive_title(scene.label, notes):
        candidates.insert(0, scene.label + " Background")
    elif requested_background_franchise(notes) and review.get("requested_franchise_used"):
        candidates.insert(0, review["winner"])
    # Preserve open-ended review candidates and fill sparse shortlists.
    if "observatory" in words(subject):
        candidates.extend(f.format(subject) for f in (
            "Stargazing at the {}","{} Night Shift","{} Astronomy Club","Meet Me at the {}",
            "A Date at the {}","{} Field Notes","Wish Upon a Star • {}",
            "The {} Is Open","Last Night at the {}","{} Visitor Pass","Inside the {}"))
    for fmt in ("{} Background","Return to {}","Meet Me at {}","{} After Hours",
                "Postcard From {}","Lost in {}","Greetings From {}"):
        if not scene.hooks:
            candidates.append(fmt.format(subject))
    editorial = {}
    if identity:
        editorial = {t:(lane,why) for t,lane,why in game_pool(identity)}
        candidates = list(editorial)
        if not identity.map and not identity.uncertain:
            for preset in SCENES:
                if preset.subject==identity.subject:
                    candidates.extend(preset.hooks.split("|"))
    rows, seen = [], set()
    allowed = requested_background_franchise(notes)
    names = [words(n) for n in evidence.get("observed_names", [])]
    for title in dict.fromkeys(candidates):
        w = words(title)
        sensitive = brand_sensitive_title(title, notes)
        if title not in editorial and sensitive and (not allowed or not title.lower().startswith(allowed.lower())):
            continue
        if re.search(r"(?i)\b(?:generate|compare|rank|research|instructions|titles|ctr|guarantee)\b",title):
            continue
        if identity and w in (words(identity.supplied),{"landscape"},{"elevator"}):
            continue
        if not clean_title(title,scene) or not w or len(title)>50 or len(title.split())>9 or frozenset(w) in seen:
            continue
        seen.add(frozenset(w))
        ratio = max((len(w & n)/len(w | n) for n in names),default=0)
        lane,why = editorial[title] if title in editorial else ("original",reason(title,scene))
        fit = evaluate(title,scene,lane,angles,ratio,review)
        if fit is None:
            continue
        rows.append(dict(title=title, fit=fit, store_terms=words(scene.label), lane=lane, why=why, overlap={"ratio":ratio},
                         view_landmark=False, view_and_interior=False))
    ranked = rank_options(rows,subject,market,study,{r["title"].casefold() for r in rows},
                          evidence,lambda _:0,[])
    unique, explanations = [], set()
    for row in ranked:
        row["evidence_delta"] = round(row["rank_points"]-row["fit"]-6,2)
    ranked.sort(key=lambda r:(-r["rank_points"], -r["fit"]))
    compare(ranked,scene)
    if ranked and identity:
        # Keep the best candidate, then diversify the two visible backups.
        used = {ranked[0]["lane"]}
        for pos in range(1,min(len(ranked),3)):
            def priority(r):
                recognition = words(scene.brand)<=words(r["title"])
                return (r["lane"] in used, recognition and pos==2, -r["rank_points"])
            best = min(ranked[pos:],key=priority)
            ranked.insert(pos,ranked.pop(ranked.index(best)))
            used.add(best["lane"])
    signatures = set()
    for row in ranked:
        if identity:
            signature = frozenset(words(row["title"])-words(identity.supplied))
            if signature in signatures and (len(signature)>1 or len(unique)>2):
                continue
            signatures.add(signature)
        explanation = row["why"]
        if explanation not in explanations:
            unique.append(row)
            explanations.add(explanation)
        if len(unique)>=max(count,11):
            break
    if identity and len(unique)>3:
        aliases=[words(alias) for alias in identity.aliases()]
        def independent(row):
            return not any(a and a<=words(row["title"]) for a in aliases)
        if not any(independent(r) for r in unique):
            free=next((r for r in ranked if independent(r)),None)
            if free:
                unique[-1]=free
    if scene.brand:
        generic = next((r for r in ranked if not words(scene.subject) & words(r["title"])
                        and not words(scene.brand) & words(r["title"])),None)
        if generic and len(unique)>3:
            if generic in unique:
                unique.remove(generic)
            unique.insert(3,generic)
            unique=unique[:max(count,11)]
    return unique


def reason(title, scene):
    g = scene.identity or game(scene.label)
    if g:
        for candidate,_,explanation in game_pool(g):
            if title==candidate:
                return explanation
    extra = words(title) - words(scene.subject)
    if scene.brand and words(scene.brand)<=words(title):
        return f"Pairs {scene.brand} with {scene.subject} so fans can place it immediately."
    if not extra:
        return f"Leads with {scene.subject}, the clearest way to find the setting by name."
    precise = {
        "ringworld":"Uses the ringworld silhouette as a visual cue for science fiction fans.",
        "mountains":"Connects the terrain to multiplayer memories for players who forget the map name.",
        "remember":"A question asks veteran players to recall their first match.",
        "overtime":"Puts the avatar in the final seconds of a close match.",
        "spawn":"Suggests the instant before play starts, a natural fit for a static avatar.",
        "reunion":"Gives returning squads a reason to coordinate their avatars.",
        "match":"Makes the setting work for a competitive event outfit.",
        "multiplayer":"Clarifies that the name refers to a playable map.",
        "stand":"Suggests a last defense for a dramatic character pose.",
        "lockdown":"Turns the room into a restricted area for security roleplay.",
        "enemy":"Shifts attention from defending to infiltrating the opposing base.",
        "standoff":"Builds tension around who will take the objective.",
        "signed":"Makes the avatar the sender of the note.",
        "credit":"Captures the tension of the final arcade play.",
        "score":"Connects the arcade to achievement and competition.",
    }
    if "ringworld" in extra and "mountains" in extra:
        return "Keeps the creator’s two visual landmarks without using a game or map name."
    for term,effect in precise.items():
        if term in extra:
            return effect
    cues = [
        ("return remember memory revisited back forever", "invites returning fans to revisit the setting"),
        ("meet welcome greetings calling here", "makes the setting feel like an invitation"),
        ("defense guard hold escape capture break stand lost", "puts the avatar inside the action"),
        ("match overtime player score credit coin spawn loading", "uses language players recognize from a session"),
        ("diaries stories postcard moment letter notes signed dear", "frames the scene as a personal keepsake"),
        ("hours day night after", "gives the scene a time and a mood"),
        ("vip star fame luxury gala spotlight", "puts the buyer in the spotlight"),
        ("crush valentine confession love date", "suggests a romantic use for the avatar"),
        ("club regular era", "offers a group identity for a matching outfit"),
    ]
    effect = next((e for tokens,e in cues if extra & set(tokens.split())),None)
    hook = " ".join(t for t in title.split() if words(t) & extra)
    if not effect:
        return f"Opens with “{title.split()[0]}” and trades some search specificity for “{hook}”." if not words(scene.subject)<=words(title) else f"Adds “{hook}” while keeping {scene.subject} searchable."
    return f"“{hook}” {effect}."
