"""Creator identity, query planning and editorial game directions. No permission inference."""
from dataclasses import dataclass
import re
from background_ranking import words
from description_quality import fact_source

# Longest alias first. Map/location fields require explicit creator or listing text.
GAMES = {
    "PAYDAY 2": ("PD2", ("payday 2","pd2"), "heist roleplay"),
    "ULTRAKILL": ("ULTRAKILL", ("ultrakill",), "arcade shooters"),
    "Counter-Strike": ("CS", ("counter strike 2","counter strike","cs2","cs go","csgo"), "team shooters"),
    "Garry's Mod": ("GMod", ("garry s mod","garrys mod","gmod"), "sandbox gaming"),
    "Team Fortress 2": ("TF2", ("team fortress 2","tf2"), "team shooters"),
    "Half-Life 2": ("HL2", ("half life 2","hl2"), "story shooters"),
    "Portal": ("Portal", ("portal 2","portal"), "puzzle games"),
    "Halo Infinite": ("Halo", ("halo infinite","halo"), "arena shooters"),
    "Overwatch": ("Overwatch", ("overwatch 2","overwatch"), "team shooters"),
}
LOCATIONS = ("Bank Heist","Elevator","Landscape","Intelligence Room","Intel Room","Living Quarters","Relaxation Vault",
             "Test Chamber","City 17","Combine","Arcade","Ringworld","Blue Beacon")
DIRECTIONS = ("minimalist","nostalgia","franchise","location","community","storytelling","search","gamer")
NUMBERS = dict(zip("one two three four five six seven eight nine ten eleven".split(),range(1,12)))


@dataclass(frozen=True)
class Game:
    franchise: str
    supplied: str
    short: str
    map: str
    location: str
    audience: str
    facts: str
    landmarks: tuple
    uncertain: str = ""
    rights: str = "Commercial permission unverified"

    @property
    def subject(self):
        return " ".join(filter(None,(self.map,self.location)))

    @property
    def label(self):
        return (self.supplied+" "+self.subject).strip()

    def aliases(self):
        return list(dict.fromkeys([self.supplied,self.franchise,self.short]))


def request(text):
    count = re.search(r"\b(\d{1,2}|"+'|'.join(NUMBERS)+r")\s+(?:(?:distinct|creative|new|ranked|minimalist|nostalgia|franchise|location|gamer|search|community|storytelling)(?:-focused)? )*(titles?|names?|alternatives?|options?)\b",text,re.I)
    n = 11
    if count:
        raw = count[1].lower()
        n = int(raw) if raw.isdigit() else NUMBERS[raw]
        n += int(count[2].lower().startswith("alternative"))
    angles = tuple(a for a in DIRECTIONS if re.search(r"\b"+a+r"[- ]?(?:focused|led|angles?|titles?|style)\b",text,re.I))
    return min(25,max(1,n)),angles


def extract(text):
    text = re.sub(r"(?i)^(?:quick|deep|omega)\s+", "", text.strip())
    text = re.sub(r"(?i)\s+--(?:omega|deep|quick|export)\b","",text)
    text = re.sub(r"(?i)^(?:please )?(?:create|generate|give me|rank|write|suggest|find) [^.]{0,100}?(?:titles?|names?|options?|alternatives?) (?:for|about) ","",text)
    text = re.sub(r"(?i)^(?:please )?(?:analy[sz]e|research|review) (?:my |this |the )?(?:background[: ]+)?","",text)
    text = re.split(r"(?i)(?:\s+and\s+|[.,;!?|\n]\s*|\s+)(?:please )?(?:rank|generate|compare|suggest|analy[sz]e|research|give me|write|include|use|keep|put|create|focus on|prioriti[sz]e|i want|i need|\d+ (?:titles|options))\b",text)[0]
    return fact_source(text)


def normalized(text):
    return re.sub(r"[^a-z0-9]+"," ",text.casefold()).strip()


def game(text):
    facts = extract(text)
    norm = normalized(facts)
    matches = []
    for name,(short,aliases,genre) in GAMES.items():
        for alias in aliases:
            if re.search(r"\b"+alias+r"\b",norm):
                if name=="Portal" and not re.search(r"\b(chamber|aperture|quarters|vault|portal 2|glados)\b",norm):
                    continue
                if name=="Halo Infinite" and alias=="halo" and not re.search(r"\b(vallaheim|valhalla|ringworld|infinite|landscape)\b",norm):
                    continue
                matches.append((name,short,alias,genre))
                break
    if not matches:
        return None
    name,short,alias,genre = matches[0]
    supplied = name if normalized(name)==alias else short if alias==short.lower() else alias.title()
    supplied={"cs go":"CS:GO","csgo":"CSGO","cs2":"CS2","counter strike 2":"Counter-Strike 2",
              "garry s mod":"Garry's Mod","garrys mod":"Garry's Mod"}.get(alias,supplied)
    if alias in ("halo","portal 2","overwatch 2"):
        name = supplied
    conflict = len(matches)>1 or re.search(r"\b(not|without|avoid|exclude|instead|unrelated)\b",norm)
    if conflict:
        return Game(name,supplied,short,"","","",facts,(),"Confirm the game and location before naming.")
    rest = re.sub(r"\b"+alias.replace(" ",r"[^a-zA-Z0-9]+")+r"\b"," ",facts,flags=re.I)
    rest = re.split(r"(?i)\b(?:with|featuring|showing|from|inspired|at night|where|near|behind)\b|[.,;|]",rest)[0]
    rest = re.sub(r"(?i)\b(?:avatar|backgrounds?|backdrop|multiplayer|scene|setting|map|game|the|a|an|of|in|for|my|roblox|ugc)\b"," ",rest)
    rest = " ".join(rest.strip(" :-").split())
    location = ""
    chamber = re.search(r"(?i)\btest chamber\s*0*\d+\b",rest)
    if chamber:
        location = chamber.group().title()
    else:
        location = next((l for l in LOCATIONS if re.search(r"\b"+l+r"\b",rest,re.I)),"")
    place = re.sub(re.escape(location),"",rest,flags=re.I).strip() if location else rest
    place = re.sub(r"(?i)\b2fort\b","2Fort",place)
    place = re.sub(r"(?i)harvest (and|&) trustee","Harvest & Trustee",place)
    if len(place.split())>4 or not re.fullmatch(r"[\w &\x27’-]{0,42}",place):
        place = ""
    if place.islower():
        place = place.title()
    landmarks = tuple(x for x in ("briefcase","ringworld","mountains","pine trees","blue beacon","neon","snow","rain") if x in norm)
    return Game(name,supplied,short,place,location,genre,facts,landmarks)


def classify(g,name):
    other = game(name)
    if not g or g.uncertain:
        return 4
    tokens = words(name)
    same = other and other.franchise==g.franchise and not other.uncertain
    # A portal as an object or a shared generic room is not a game match.
    if g.supplied=="Portal" and {"rick","morty"} & tokens:
        return 4
    focus = words(g.subject)
    def canonical(w):
        return {"intel" if t=="intelligence" else str(int(t)) if t.isdigit() and len(t)<6 else t for t in w}
    aligned = focus and canonical(focus)<=canonical(tokens)
    if same and (aligned or g.franchise=="ULTRAKILL" and "elevator" in tokens and "elevator" in focus):
        return 0
    if g.franchise=="ULTRAKILL" and not same and tokens & focus <= {"red","black"}:
        return 4

    if same or (aligned and g.map and not other and len(focus)>1):
        return 1
    if other and other.audience==g.audience or (g.audience.endswith("shooters") and tokens & {"fps","shooter","multiplayer"}):
        return 2
    common = (focus | words(g.facts)) & tokens - words(g.supplied)
    return 3 if any(len(w)>2 for w in common) else 4


def queries(g, primary, draft=""):
    candidates = [primary,draft]
    if g and not g.uncertain:
        if g.franchise=="PAYDAY 2" and g.location=="Bank Heist":
            candidates += ["PAYDAY 2 Bank Heist","Bank Heist","PAYDAY 2","Harvest and Trustee" if "Trustee" in g.map else "",
                           "Payday","Heist","Bank Robbery","Getaway"]
        if g.franchise=="ULTRAKILL":
            candidates += ["ULTRAKILL",g.location]
        candidates += [g.subject,g.short+" "+g.map,g.map,g.location,*g.aliases()]
        if "intel" in g.location.lower():
            candidates += ["Intel Room","Intelligence Room"]
        if g.map.lower()=="vallaheim":
            candidates += ["Valhalla","Halo Ringworld","Ringworld"]
        candidates += list(g.landmarks)
    else:
        parts = primary.split()
        candidates += [" ".join(parts[-2:])," ".join(parts[:2]),parts[-1] if parts else ""]
    result = {}
    for q in candidates:
        q = " ".join(q.split())[:80]
        if q:
            result.setdefault(q.casefold(),q)
    return list(result.values())


def game_pool(g):
    """Independent buyer hypotheses. Each line has its own benefit and tradeoff."""
    s,b,m = g.subject,g.supplied,g.map or g.location
    if not s or g.uncertain:
        return []
    from background_lanes import specialty,expand
    key=specialty(g)
    if key:
        return list(expand(g,key))
    if s=="Combine":
        return [(g.label+" Background","franchise","The faction and game name distinguish it from an ordinary verb. Requires permission."),
                ("HL2 Combine Patrol","community","Short game shorthand fits a patrol outfit. Less accessible to new players."),
                ("Under Combine Rule","storytelling","Suggests life under occupation. Leaves out the game name."),
                ("Combine Recruitment","gamer","Invites players to pick a side. Less useful for exact searches."),
                ("Half-Life 2 • Combine Territory","search","Pairs the title with a faction theme. Takes more preview space.")]
    rows = [
        (g.label+" Background","franchise","Names the game and setting up front for exact recognition. Requires permission."),
        (f"{b} {m} After Hours","storytelling","Frames a familiar place as a private hangout. Less literal for map searches."),
        (f"Back to {m}","nostalgia","Speaks to returning players. New players may miss the reference."),
        (f"{s} Background","location","Keeps the full location visible in a short preview. Drops the game name."),
        (f"{g.franchise} • {m}","search","Spells out the game for players who skip abbreviations. Costs preview space."),
        (f"Meet Me at {m}","community","An invitation for matching profiles. Relies on shared map knowledge."),
        (f"{m}","minimalist","Makes the place name the entire hook. Gives little genre context."),
        (f"Remember {m}?","nostalgia","A question invites a memory. Less precise than a labeled setting."),
        (f"A Postcard From {m}","storytelling","Treats the profile as a souvenir. The location appears later."),
        (f"{b} • Inside {s}","location","Places the avatar inside the world. Slightly longer than the label."),
    ]
    if g.short!=b:
        rows.append((f"{g.short} {s}","community","The familiar abbreviation leaves room for the setting. Newcomers may prefer the full name."))
    if g.audience.endswith("shooters") and g.map:
        rows.extend([
            (f"{m} Match Point","gamer","Targets competitive outfits. Implies tension rather than a quiet visit."),
            (f"{m} Spawn Crew","community","Offers a squad identity. Less suited to solo nostalgia."),
            (f"One More Round on {m}","gamer","Uses player language about replaying a map. The map name comes last."),
            (f"{b} {m} Home Turf","franchise","Suggests loyalty to a favorite map. Uses a sports metaphor."),
        ])
    if g.location in ("Intel Room","Intelligence Room"):
        full = (g.map+" Intelligence Room").strip()
        rows[0]=(f"{b} {full} Background","search","Full objective name plus game shorthand serves both map and room searches. Longer on mobile.")
        rows += [(f"Guard the Intel • {m}","gamer","Makes the buyer the defender. Omits the full room name."),
                 ("Capture the Intel","gamer","Puts the buyer on offense with the objective in player shorthand."),
                 ("Last Defense of the Intel","storytelling","Frames a last stand for players who defend the objective."),
                 ("Intel Room Overtime","community","Recalls a tied match for competitive players."),
                 ("Behind Enemy Lines • Intel Room","gamer","Places the avatar in the other team's base without claiming a map."),
                 ("Intelligence Room Lockdown","location","A security roleplay angle without franchise wording. Loses map specificity.")]
    if g.audience=="puzzle games":
        rows.extend([(f"{s} Perfect Run","gamer","Appeals to players who replay puzzles for mastery. Less about the room itself."),
                     (f"{s} Run Log","community","A puzzle journal for completionists. Less direct for casual players."),
                     (f"{s} • Test Subject","gamer","Gives the avatar a puzzle role. Leaves out the game title."),
                     (f"Escape {s}","storytelling","Turns the setting into a challenge. Less useful for exact searches."),
                     (f"{b} {s} Reboot","nostalgia","Suggests another attempt. Can feel technical.")])
    if g.map.lower()=="vallaheim" and {"mountains","ringworld"}<=set(g.landmarks):
        rows.append(("Mountains Beneath the Ringworld","location","Uses only supplied landmarks. No direct game keyword."))
    return rows
