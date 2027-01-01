"""Scene-specific creative directions. Source labels only, no model or network calls."""
import re
from background_ranking import words

# Each direction represents an editorial hypothesis, never an observation.
SETS = {
    "bank": ("Heist roleplay","Everything was going to plan.",
        "Bank Heist|Heist Gone Loud|Harvest & Trustee|The Getaway Crew|Bank Heist Briefing|One Last Heist|Inside the Bank|Heist in Progress|The Bank Job|On the Clock|Bank Heist Crew|Closing Time at the Bank|Vault Dreams|Heist Crew Reunion"),
    "elevator": ("Arcade shooter fans","Going down.",
        "Elevator|Red Elevator|Going Down|Elevator Descent|Next Stop Below|Between Floors|Elevator Ride|Down Another Level|One Floor Deeper|Red Elevator Lobby|Doors Closing|Endless Descent|The Last Elevator|Elevator Intermission"),
    "landscape": ("Science fiction fans","I remember that view.",
        "Landscape|Beyond the Horizon|A Familiar View|Scenic Overlook|Distant Worlds|Back to the Horizon|Landscape Postcard|A World Apart|Horizon Watch|Far From Home|A Moment Between Matches|The Scenic Route|Where We Landed"),
    "titanic": ("Maritime history","Meet me on deck at midnight.",
        "Titanic Midnight Deck|Midnight Aboard Titanic|Titanic Deck Diaries|Titanic Deck at Night|A Walk on Titanic|A Midnight Crossing|Titanic Night Watch|Titanic After Dark|Postcard From Titanic|Titanic Deck Rendezvous|Ocean Liner at Midnight|Titanic Passenger Deck|Titanic at Sea"),
    "press": ("Celebrity roleplay","Off the record. On the cover.",
        "Paparazzi Magazine Cover|Paparazzi Cover Story|Front Page Fame|Paparazzi Exclusive|Magazine Cover Star|Caught by the Paparazzi|Fashion Press Pass|Paparazzi Issue No. 1|My Magazine Debut|Celebrity Cover Shoot|Paparazzi Off Duty|Cover Story Confidential|The Paparazzi Edit"),
    "letters": ("Romantic avatar styling","I wrote the pink one for you.",
        "Strawberry Milk Love Letters|Dear Strawberry Milk|Strawberry Milk Valentine|Love Letters in Pink|Strawberry Milk Confession|Sealed With Strawberry Love|Strawberry Pen Pal|A Strawberry Milk Crush|Strawberry Milk for Two|Signed With Strawberry Milk|P.S. I Love Strawberry Milk|Strawberry Love Notes|Pink Letters to You"),
    "pastel": ("Romantic room styling","Stay a little longer.",
        "Romantic Pastel Room|Pastel Room for Two|Pastel Hideaway|A Date in Pastel|My Pastel Retreat|Pastel Room Diaries|Pastel Room Crush|Love in a Pastel Room|Our Pastel Corner|Pastel Room Daydream|Inside My Pastel Room|Pastel Sweethearts"),
    "liminal": ("Liminal nostalgia","Have we been here before?",
        "Liminal Space|Between Places|Liminal Déjà Vu|Nowhere in Particular|Liminal Waiting Game|Somewhere I Remember|Liminal Interlude|Exit Unknown|A Place Between Dreams|Lost in Liminal Space|The In Between|No One Else Here"),
}

def theme(text):
    w = words(text)
    if {"titanic","midnight","deck"}<=w:
        return "titanic"
    if {"strawberry","milk","letters"}<=w:
        return "letters"
    if {"paparazzi","magazine"}<=w and "rogue" not in w:
        return "press"
    if {"romantic","pastel","room"}<=w:
        return "pastel"
    if "liminal" in w and w<= {"liminal","space","spaces","original"}:
        return "liminal"


def specialty(g):
    w=words(g.subject)
    if g.franchise=="PAYDAY 2" and {"bank","heist"}<=w:
        return "bank"
    if g.franchise=="ULTRAKILL" and "elevator" in w:
        return "elevator"
    if g.franchise=="Halo" and "landscape" in w:
        return "landscape"


def expand(g,key):
    """Cross topic-specific hooks with distinct name formats for later filtering."""
    hooks=SETS[key][2].split("|")
    focal=hooks[0]
    if key=="bank":
        yield "Bank Heist • The Getaway","location","A roleplay getaway without using the game or bank name."
    if key=="landscape":
        yield "Science Fiction Vista","location","A genre-first option without the franchise. Use only for a science fiction setting."
    if key=="elevator":
        yield "Going Down • Red Elevator" if "red" in words(g.subject) else "Going Down • Elevator", "location","A short elevator pun for buyers outside the game community."
    yield g.label+" Background","location","Keeps every supplied place name. It takes more room in search previews."
    for hook in hooks:
        if "Harvest" in hook and not {"harvest","trustee"}<=words(g.subject):
            continue
        if "Red" in hook and "red" not in words(g.subject):
            continue
        if hook in ("Red Elevator Lobby","Vault Dreams","Endless Descent"):
            continue
        if hook==focal:
            yield f"{g.supplied} {hook} Background","search",f"Pairs the supplied game with “{hook}” for a direct search. Leaves out secondary details."
        else:
            yield f"{g.supplied} • {hook}","franchise",f"Fans see the game first. “{hook}” gives them a role or moment to recognize."
        yield f"{hook} • {g.supplied}","storytelling",f"Leads with “{hook}” for casual browsers. The game name appears later."
        if words(hook) & words(g.subject) and "Harvest" not in hook:
            yield hook+" Background","location",f"Uses “{hook}” without the game name. Broader appeal depends on the setting alone."
        if hook not in (focal,"Going Down","Harvest & Trustee") and not words(hook)&words(focal) and key!="landscape":
            yield f"{focal} • {hook}","community",f"Combines the setting with “{hook}” for a roleplay profile without naming a franchise."


def compare(rows,scene):
    """Challenge the leader on independent criteria. Require a clear majority to reorder."""
    focus = words(scene.subject)
    brand = words(scene.brand)
    for row in rows:
        title=row["title"]
        w=words(title)
        specific=len(w&focus)/max(1,len(focus))
        familiar=bool(brand and brand<=w)
        row["axes"] = {
            "search": round(specific+int(familiar)+int(bool(focus & words(" ".join(title.split()[:3])))),2),
            "appeal": int(bool(w-focus-brand))+int(2<=len(title.split())<=6),
            "store": int(any("verified-net" in s for s in row["signals"])),
            "editorial": row["fit"],
            "distinct": round(1-row["overlap"]["ratio"],2),
        }
    for challenger in rows[1:5]:
        leader=rows[0]
        wins=sum(challenger["axes"][k]>v for k,v in leader["axes"].items())
        if wins>=4 and challenger["rank_points"]>=leader["rank_points"]-3:
            rows.insert(0,rows.pop(rows.index(challenger)))
    return rows


def clean_title(title,scene):
    extra=words(title)-words(scene.label)
    if extra & {"ultimate","epic","stunning","generic","viral","animated","official","licensed","authorized","guaranteed"}:
        return False
    return not re.search(r"[!?]{2}|https?://|[<>@]|\bbackgrounds? background\b",title,re.I)
