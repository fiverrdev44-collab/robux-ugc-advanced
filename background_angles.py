"""Additional editorial options, gated by literal subject and normal title validation."""
import re

# Copy and mood suggestions describe the buyer's persona, never sales outcomes.
LANES = {
    "grassland": ("Open-world exploration", "All this space. Yours.",
        "Grassland Escape|Endless Grassland|Quiet Grassland|Grassland Daydream|"
        "Lost in the Grassland|Grassland Retreat|Grassland Hideaway|Grassland Freedom"),
    "shrine": ("Fantasy exploration", "A quiet place between worlds.",
        "Hidden Shrine|Shrine of Wishes|Quiet Shrine|Shrine Sanctuary|"
        "Forgotten Shrine|Shrine of Dreams|Secret Shrine|Shrine Retreat"),
    "arcade": ("Gamer nostalgia", "One more game. Then we go.",
        "Arcade Afterglow|Player Two Arcade|Last Credit Arcade|Arcade High Score|"
        "Meet Me at the Arcade|Arcade Replay|Arcade Escape|Arcade Fever|Classic Arcade"),
    "runway": ("Fashion and status", "Your turn. Own the walk.",
        "Runway Debut|Front Row Runway|Runway Encore|Runway Muse|"
        "Runway Spotlight|Final Walk Runway|Runway Attitude|Runway Icon|Runway Moment"),
    "magazine": ("Editorial fashion", "Off duty. Still cover material.",
        "Cover Star Magazine|Magazine Cover Look|Magazine Muse|Fashion Magazine Edit|"
        "Magazine Cover Debut|Magazine Style Issue|Magazine Headliner|Magazine Spotlight|Magazine Icon"),
    "bedroom": ("Personal space", "My room. My rules.",
        "Bedroom Hideaway|Bedroom Daydream|Bedroom Sanctuary|Bedroom Reset|"
        "Quiet Bedroom|Bedroom Escape|Bedroom Comfort Zone|Bedroom Mood|Bedroom Retreat"),
    "hallway": ("Liminal mystery", "Keep walking. It feels familiar.",
        "Endless Hallway|Forgotten Hallway|Hallway to Nowhere|Hallway Echoes|"
        "Silent Hallway|Lost in the Hallway|Hallway Loop|Hallway Between Worlds|Hallway Mystery"),
    "security office": ("Suspense", "Try looking away.",
        "Security Office Shift|Security Office Watch|Silent Security Office|"
        "Security Office Lockdown|Security Office Suspense|Security Office Duty|"
        "Security Office Mystery|Security Office Tension|Forgotten Security Office"),
    "underwater city": ("Fantasy exploration", "Take the long way down.",
        "Underwater City Escape|Hidden Underwater City|Underwater City Dreams|"
        "Underwater City Overlook|Forgotten Underwater City|Beyond the Underwater City|"
        "Underwater City Depths|Lost Underwater City|Underwater City Sanctuary"),
}


def positioning(anchor):
    for key, (audience, copy, names) in LANES.items():
        if re.search(r"\b" + key + r"\b", (anchor or "").lower()):
            return audience, copy, [name+" Background" for name in names.split("|")]
    return "Scene-led self-expression", "", []


def approved_phrase(title, source):
    # Permit only the complete curated phrase, never arbitrary combinations
    # of these words in model output.
    for key, (_, _, names) in LANES.items():
        if re.search(r"\b" + key + r"\b", source.lower()):
            if title.removesuffix(" Background") in names.split("|"):
                return "Fashion" not in title or "fashion" in source.lower()
    # Only exact templates with literal anchor words from the supplied scene.
    text = title.removesuffix(" Background")
    present = set(re.findall("[a-z0-9]+",source.lower()))
    for key, hooks in SCENE_HOOKS.items():
        if not set(key.split())<=present:
            continue
        if text in hooks.split("|"):
            return True
        first, _, rest = text.partition(" ")
        if rest in hooks.split("|") and rest.lower().startswith(key+" ") and (
                first.lower()+" "+key) in source.lower():
            return True
    for frame in FRAMES:
        left, right = frame.split("{}")
        if text.startswith(left) and text.endswith(right):
            anchor = text[len(left):len(text)-len(right)].lower()
            if (1<=len(anchor.split())<=3 and anchor in source.lower()
                    and set(anchor.split())<=present):
                return True
    return False


# Closed editorial phrases. An option may add mood or a point of view,
# never a new object, place, brand, time of day or performance claim.
SCENE_HOOKS = {
    "cafe": "Cafe Regular|Corner Cafe|Cafe Crush|Cafe Study Break|Cafe Closing Time|Meet Me at the Cafe|Cafe First Date|Cafe for Two|Cafe Slow Living|Cafe Day Off|Cafe Hangout|Cafe Comfort Zone",
    "lobby": "Lobby Check In|Lobby Lounge|Meet Me in the Lobby|Lobby Waiting Game|Lobby Getaway|Lobby Arrival|Lobby Rendezvous|Lobby Intermission|Lobby Layover|Lobby People Watching|Lobby Stopover",
    "sky": "Sky High|Sky of Wishes|Head in the Sky|Sky Dreamer|Sky Without Limits|Sky Chaser|Sky of Memories|Sky Escape|Sky Above Us|Sky Serenity|Sky Forever",
    "house": "House Next Door|House of Memories|My First House|House Rules|Back at the House|House on Repeat|Dream House|House Party Mood|Quiet House|House of Secrets|House of Nostalgia",
    "garden": "Secret Garden|Garden Romance|Garden of Wishes|Garden Hideaway|Garden Stroll|Garden of Memories|Garden Picnic Mood|Garden Escape|Garden Reverie|Meet Me in the Garden|Garden Serenity",
    "test chamber": "Test Chamber Trial|Test Chamber Reset|Test Chamber Escape|Test Chamber Protocol|Test Chamber Countdown|Test Chamber Retry|Final Test Chamber|Test Chamber Training|Test Chamber Breakout|Inside the Test Chamber|Test Chamber Challenge",
    "castle": "Castle of Dreams|Castle Escape|Castle Heir|Royal Castle|Castle of Secrets|Castle Quest|Lost Castle|Castle of Wishes|Castle Homecoming|Castle Hideaway|Castle Legend",
    "street": "Street Style|Street Stories|Street Rush|Street Memories|Street Wanderer|Street Lookbook|Street Daydream|Street Stroll|Street Portrait|Street Rhythm|Street Getaway",
    "room": "Room to Breathe|Room of Dreams|Quiet Room|Room Reset|Room to Myself|My Favorite Room|Room of Memories|Room for Two|Room to Hide|Room of Secrets|Room Away From Home",
    "space": "Space Explorer|Space Odyssey|Lost in Space|Space Drifter|Space Holiday|Space Walk|Space of My Own|Space Dreams|Deep Space|Space Mission|Space Beyond",
    "ocean": "Ocean Breeze|Ocean Getaway|Ocean of Dreams|Ocean Air|Ocean Wanderer|Ocean Calm|Ocean Retreat|Ocean of Memories|Endless Ocean|Ocean Reverie|Ocean Solitude",
    "studio": "Studio Session|Studio Debut|Studio Muse|Studio Portrait|Studio Day Off|Studio Lookbook|Studio Take Two|Studio Spotlight|Studio Edit|Inside the Studio|Studio Signature",

    "arcade": "Arcade Free Play|One More Arcade Round|Arcade Rematch|Arcade Victory Lap|Arcade Game Over|Arcade Rivalry",
    "magazine": "Magazine Cover Story|Magazine Cover Mood|Magazine Front Page|Inside the Magazine|Magazine Style Diary|Magazine Cover Debut",
    "runway": "Runway Ready|Own the Runway|Runway First Look|Runway Walk of Fame|Runway Showstopper|Runway Lookbook",
    "bedroom": "Bedroom Diaries|Bedroom Hideout|Bedroom Sweet Dreams|Bedroom Staycation|Bedroom Offline|Bedroom Me Time",
    "hallway": "Hallway Deja Vu|Wrong Hallway|Hallway Exit Unknown|Hallway Detour|Hallway That Never Ends|Hallway Out of Time",
    "security office": "Security Office On Call|Security Office Overtime|Security Office Last Shift|Security Office Vigil|Security Office Alone",
    "underwater city": "Underwater City Dive|Underwater City at Rest|Underwater City Afterglow|Underwater City Secrets|Underwater City Getaway",
    "forest": "Forest Hideout|Forest Daydream|Lost in the Forest|Into the Forest|Forest Retreat|Secret Forest|Forest of Wishes|Forest Reverie|Forest Solitude|Forest Wanderer|Forest Lullaby",
    "city": "City Escape|City Keepsake|Meet Me in the City|City of Dreams|City State of Mind|City Wanderer|City Rush|Off Duty in the City|City Postcard|City Diaries|City Getaway",
    "beach": "Beach Getaway|Beach Daydream|Beach Postcard|Barefoot at the Beach|Beach Break|Beach Holiday|Beach Memories|Meet Me at the Beach|Beach Chill|Beach Hideaway|Endless Beach",
    "shrine": "Shrine of Echoes|Shrine Pilgrimage|Shrine of Memories|Shrine of Silence|Shrine Wishes",
    "grassland": "Grassland Wanderer|Grassland Memories|Grassland of Dreams|Grassland Getaway|Grassland Pause",
}
FRAMES = ("Beyond the {}", "Lost in the {}", "{} Daydream", "{} Diaries",
          "{} Escape", "Meet Me at the {}", "{} Memories", "Quiet {}",
          "{} Postcard", "Forgotten {}", "{} State of Mind", "Secret {}",
          "{} Reverie", "Endless {}", "My {}", "{} Hideaway",
          "{} Afterglow", "Back to the {}", "{} Stories", "{} Solitude")


def editorial_options(anchor, frames=True):
    anchor = (anchor or "").lower().strip()
    if not anchor or len(anchor.split())>3:
        return []
    key = next((k for k in SCENE_HOOKS if anchor==k or anchor.endswith(" "+k)),None)
    hooks = SCENE_HOOKS.get(key,"").split("|")
    names = [name+" Background" for name in hooks if name]
    # For compound scenes, keep the distinguishing modifier on some hooks.
    if key and key!=anchor and not anchor.startswith("the "):
        for name in hooks:
            if name and name.startswith(key.title()+" ") and len(name.split())<=4:
                names.append(name.replace(key.title(),anchor.title(),1)+" Background")
    if not frames:
        return names
    return names + [
        frame.format(anchor.title())+" Background" for frame in FRAMES]
