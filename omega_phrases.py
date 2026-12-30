"""Exact subject-specific editorial frames. No generated facts or performance claims."""

GROUPS = (
    ("arcade", "{} High Score|Last Credit at the {}|{} Replay|Player Two at the {}|"
     "{} Nostalgia|{} Rematch|{} Fever|One More Round at the {}|Meet Me at the {}|{} Game Over|{} Rivalry|{} Encore"),
    ("runway magazine", "{} Debut|{} Muse|Front Row at the {}|{} Spotlight|{} Icon|"
     "{} Lookbook|{} Attitude|Made for the {}|{} Star|{} Encore|{} Moment|{} Edit"),
    ("cat cats kitten kittens dog dogs puppy bunny rabbit hamster shark bear panda fox capybara penguin frog wolf horse",
     "{} Energy|{} Club|{} Charm|{} Sidekick|{} Mischief|Just a {}|{} Mood|"
     "{} Diaries|{} Craze|{} Comfort Zone|{} Takeover|{} Obsession|{} Vibes|My Favorite {}"),
    ("gradient pattern print plaid stripes checkerboard checker texture marble leopard black white monochrome",
     "{} Edit|{} Statement|{} Signature|{} Mood|{} Collection|{} Revival|{} Lookbook|"
     "Pure {}|{} Essentials|{} Fever|{} Obsession|{} Crush|{} Style Diary|{} Aesthetic"),
    ("sky moon sunset night stars clouds aurora star cloud galaxy horizon moonlight space lightning storm",
     "Under the {}|{} Afterglow|Wish Upon the {}|{} Reverie|Chasing the {}|"
     "{} Lullaby|{} Solitude|Dreaming of the {}|{} Forever|{} Serenity|{} Calling|Lost in the {}"),
    ("forest garden beach ocean lake tropical waterfall island meadow mountains mountain valley desert river woods",
     "{} Getaway|{} Hideaway|Postcard From the {}|{} Retreat|{} Wanderer|{} Daydream|"
     "Meet Me at the {}|{} Solitude|{} Escape|{} Serenity|Back to the {}|{} Memories"),
    ("car cars motorcycle bike", "{} Club|{} Fever|Dream {}|{} Showcase|{} Lifestyle|"
     "{} Obsession|{} Collection|{} Era|{} Spotlight|{} Lookbook|{} Attitude|{} Goals"),
    ("aircraft airplane airplanes airport jet train subway airship ship boat",
     "{} Departure|{} Journey|{} Getaway|{} Travel Diary|{} Wanderlust|{} Arrival|"
     "Next Stop {}|{} Adventure|{} Escape|{} Layover|{} Memories|{} Bound"),
    ("cathedral castle temple shrine church ruins palace mansion dungeon",
     "{} Echoes|{} Sanctuary|{} of Secrets|{} Legend|Forgotten {}|{} of Wishes|"
     "Beyond the {}|{} of Dreams|{} Mystery|{} of Silence|{} Reverie|{} of Memories"),
    ("christmas winter snowfall snow summer autumn halloween spring",
     "{} Wishes|{} Cheer|{} Countdown|{} Nostalgia|{} Magic|{} Holiday|{} Traditions|"
     "{} Season|{} Getaway|{} Memories|{} Spirit|{} Daydream"),
    ("anime comic manga painting portrait", "{} Cover Story|{} Main Character|{} Era|"
     "{} Diaries|{} Mood|{} Spotlight|{} Edit|{} Obsession|{} Fan Club|{} Fever|{} Daydream|{} Drama"),
    ("money cash", "{} Goals|{} on My Mind|{} Dreams|Chasing {}|{} Mood|{} Talk|"
     "{} Obsession|{} Moves|{} Fever|Show Me the {}|{} Mentality|{} Diaries"),
    ("bedroom room", "{} Comfort Zone|{} Reset|My Favorite {}|{} Hideaway|{} Diaries|"
     "{} Daydream|{} Retreat|{} Sanctuary|{} Sweet Dreams|{} Staycation|{} Mood|{} Me Time"),
    ("station", "Next Stop {}|{} Arrival|{} Layover|{} Rendezvous|{} Bound|{} Departure|"
     "{} Calling|Mystery at the {}|{} Escape|{} Stories|{} Diaries|Return to the {}"),
    ("city street alley rooftop", "{} Stories|{} Wanderer|{} Rush|{} State of Mind|{} Mood|"
     "{} Diaries|Postcard From the {}|{} Stroll|{} Getaway|{} Romance|{} Daydream|Lost in the {}"),
)

FRAMES = {w:frames.split("|") for subjects,frames in GROUPS for w in subjects.split()}


def tailored_names(scene):
    parts=scene.lower().split()
    if not parts or len(parts)>3:
        return []
    scene=" ".join(parts)
    subject=parts[-1]
    out=[]
    for frame in FRAMES.get(subject,[]):
        if frame=="Just a {}" and subject.endswith("s"):
            continue
        if subject=="magazine" and "the {}" in frame:
            continue
        if subject=="tropical" and "the {}" in frame:
            continue
        out.append(frame.format(scene.title())+" Background")
    return out
