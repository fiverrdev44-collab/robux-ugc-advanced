"""Frozen offline benchmark. Compare JSON snapshots, never scores against CTR."""
import json
from background_editor import identify, rank, Scene
from background_review import build_multi_pass_review
from background_ranking import words

CASES = [
    ("TF2 2Fort Intel Room","TF2 2Fort"), ("TF2 Upward","TF2 Upward"),
    ("TF2 Hightower","TF2 Hightower"), ("Half-Life 2 City 17","City 17"),
    ("Half-Life 2 Combine","Half-Life 2 Combine"), ("Portal Test Chamber 00","Test Chamber 00"),
    ("Portal Living Quarters","Living Quarters"), ("Halo Infinite Vallaheim","Halo Infinite Vallaheim"),
    ("Overwatch Hanamura Arcade","Hanamura"), ("Japanese Neon Arcade","Japanese Arcade"),
    ("Strawberry Milk Love Letter","Strawberry Milk"),("ROGUE Paparazzi Magazine","Paparazzi Magazine"),
    ("Presidential Red Carpet","Red Carpet"),("Moonlit Clockwork Garden","Clockwork Garden"),
    ("Unknown original background",""), ("TF2 Badwater Basin","Badwater Basin"),
    ("Halo Infinite Recharge","Recharge"), ("Amber Glass Observatory","Glass Observatory"),
]

def evaluate():
    output=[]
    for label,key in CASES:
        review=build_multi_pass_review({"creator_notes_only":True},None,label,{},None,None)
        scene=identify(label)[0] or Scene(label,label)
        rows=rank(scene,review,{}, {}, {},label)
        titles=[r["title"] for r in rows]
        top=titles[0] if titles else ""
        output.append(dict(scene=label,recognized=bool(scene.brand),winner=top,
                           retains=words(key)<=words(top) if key else None,
                           unique=len({frozenset(words(n)) for n in titles}),titles=titles))
    return output

if __name__=="__main__":
    print(json.dumps(evaluate(),ensure_ascii=False,indent=2))
