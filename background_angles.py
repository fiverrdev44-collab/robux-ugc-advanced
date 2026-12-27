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
    return False
