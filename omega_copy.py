"""Extract a literal topic before choosing creative alternatives. No remote calls."""
import re
from background_angles import editorial_options, positioning
from background_creative_titles import LISTING_SUBJECTS, _SCENE_NOUNS
from background_intelligence import _is_untrusted_instruction, verified_background_competitors
from background_ranking import rank_options, words
from background_review import _valid_titles, _fit
from omega_market import STYLE, tokens
from omega_phrases import tailored_names

SUBJECTS = _SCENE_NOUNS | LISTING_SUBJECTS
# Prefer explicit subjects to ambiance. Do not copy arbitrary proper nouns, tags,
# characters, promotional claims or platform terms into creative drafts.
AMBIENCE = set("sunset sky night snow rain stars moonlight clouds winter autumn spring summer tropical glitch anime manga".split())
DETAILS = STYLE | AMBIENCE | set("""
    japanese tokyo kyoto korean paris london rainy snowy misty starry sunny stormy
    moonlit nighttime midnight golden violet purple green yellow red silver peach
    lavender underwater futuristic cyber downtown urban racing sports luxury
    fashion gaming classic colorful monochrome haunted abandoned empty peaceful
    halloween christmas wooden cartoon nuclear test security underground industrial
    floral ocean sakura galaxy space pirate royal magic mystic ancient stone
    enchanted airport school rooftop city black white gold leopard rainbow pixelated
    dramatic spooky quiet beach desert foggy horror boxing fighting lunar tropical
    emo manga pixel dreamy grunge vintage pink liminal surreal vaporwave elegant
""".split())


def safe_listing(text):
    # A literal listing such as Secret Garden is a setting, never a prompt.
    return not _is_untrusted_instruction(re.sub(
        r"\bsecret (?=garden|forest|room|beach|castle|cave|island|shrine|hideout)", "", text, flags=re.I))


def literal(text):
    if not safe_listing(text):
        return []
    return re.findall("[a-z0-9]+",text.casefold())


def topic_for(item, notes):
    """Use notes first, then title. Only consider a single clear description subject."""
    from omega_identity import game
    identity = game(notes) or game(item["name"])
    if identity and identity.subject and not identity.uncertain and safe_listing(identity.facts):
        return dict(scene=identity.label,anchor=identity.subject.split()[-1].lower(),
                    source="notes" if game(notes) else "title",identity=identity)
    from background_editor import identify
    from revive_titles import ocean_scene
    maritime=ocean_scene(item) if not notes or not (SUBJECTS & set(literal(notes))) else None
    if maritime:
        scene,reasons=maritime
        return dict(scene=scene.subject,anchor="titanic",source="title",editor=scene,reasons=reasons)
    identified,_ = identify(notes or item["name"])
    if identified and not identified.identity and safe_listing(identified.subject):
        return dict(scene=identified.subject,anchor=identified.subject.split()[-1].lower(),
                    source="notes" if notes else "title")
    primary = literal(notes)
    title = literal(item["name"])
    for source,seq in (("notes",primary),("title",title)):
        allowed=SUBJECTS & tokens(" ".join(seq))
        candidates = [w for w in seq if w in allowed]
        if candidates:
            break
    else:
        description = (item.get("description") or "").strip()
        if (not description or len(description)>240 or re.search(
                r"https?://|#|@|\b(tags?|join|buy|not|no|without|more|group|shop now|follow|ignore|keywords?)\b",
                description,re.I)):
            return None
        seq = literal(description)
        candidates = list(dict.fromkeys(w for w in seq if w in SUBJECTS))
        if len(candidates)!=1:
            return None
        source="description"

    anchor = next((w for w in candidates if w not in AMBIENCE),candidates[0])
    # Keep the noun in multiword expressions such as 'sunset beach'.
    if anchor in DETAILS and len(candidates)>1:
        others = [w for w in candidates if w not in DETAILS and w not in AMBIENCE]
        if others and anchor not in ("arcade","city","beach"):
            anchor = others[0]
    all_words = primary+seq if source!="notes" else primary
    mods = list(dict.fromkeys(w for w in all_words if w in DETAILS and w!=anchor))
    if "runway" in all_words and "airport" in all_words:
        anchor,mods="airport",[]
    if "airship" in candidates:
        anchor="airship"
        mods=[w for w in mods if w!="sky"]
    if "christmas" in candidates and anchor in {"ornaments","winter","snow","snowfall","christmas"}:
        anchor="christmas"
        mods=[w for w in mods if w not in {"winter","christmas"}]
    if "anime" in candidates and "manga" in candidates and anchor in {"anime","manga"}:
        mods=[w for w in mods if w not in {"anime","manga"}]
    if anchor=="arcade":
        mods=[w for w in mods if w not in {"fighting","boxing","gaming"}]
    if "black" in mods and "white" in mods:
        mods=[w for w in mods if w not in {"black","white"}]
    mods=[w for w in mods if w!=anchor]
    scene = " ".join(mods[:2]+[anchor])
    return dict(scene=scene,anchor=anchor,source=source)


def listing_pool(args, original):
    """Expand the shared ranker's inputs with complete phrases for the literal topic."""
    scene,anchor,live = args["scene"],args["anchor"],args["live"]
    tailored=tailored_names(scene)
    raw = [scene.title()+" Background"]+tailored
    # Reuse existing exact scene hooks and verified frames with the full modifier.
    raw += positioning(scene)[2] + editorial_options(scene)
    if anchor not in _SCENE_NOUNS:
        raw = [t for t in raw if not t.startswith(("Meet Me at the ","Lost in the ","Back to the "))]
    vision = {"creator_notes_only":True}
    names = _valid_titles(raw,vision,scene,live,listing=True)
    competitors = verified_background_competitors(live,limit=30)
    rows = [_fit(t,vision,scene,live,competitors) for t in names]
    # Preserve the original ranker and use the same supply, sales and placement
    # tie-breaks on the extra candidates. One pass per proposal, no model.
    additions = rank_options(rows,scene,args["market"],args["research"],
                             set(),live,lambda _:0,set(names))
    by_title = {r["title"]:r for r in original}
    for row in additions:
        by_title.setdefault(row["title"],row)
    result=[]
    for name,row in by_title.items():
        if (tailored and name not in tailored and
                name.startswith(("Endless ","Forgotten ","Beyond the ","Quiet ","Secret ","Back to the "))):
            continue
        priority=0
        if name in tailored:
            priority=12-min(8,tailored.index(name))
        if name==scene.title()+" Background":
            priority=14 if len(scene.split())>1 else -12
        # Preserve differentiating subject detail over a generic shorter label.
        omitted=words(scene)-words(name)
        if omitted:
            priority-=min(18,9*len(omitted))
        result.append(dict(row,rank_points=row["rank_points"]+priority))
    return result


def support(market, name, anchor, scene):
    """Small, bounded bonus for specific terms shared by independently growing peers."""
    terms = (words(name) & words(scene))-{anchor}
    supported = [k for k in market["keywords"] if k["phrase"] in terms
                 and k["kind"]!="peer only" and k["weekly_n"]>=5
                 and k["median_week"] is not None and k["median_week"]>0]
    if not supported:
        return 0,[]
    best=max(supported,key=lambda k:(k["weekly_n"],k["median_week"],k["phrase"]))
    return 3,[f"{best['phrase']} peers +{best['median_week']:.1f}♥ median over 7d (n={best['weekly_n']})"]
