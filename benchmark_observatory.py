"""Frozen metadata-only benchmark, rerunnable on either revision. No production calls."""
import time
import json
import re
from statistics import median
from background_dashboard import render
from background_editor import identify, Scene, tier
from background_ranking import words
from background_review import build_multi_pass_review

CASES = [
 ("PAYDAY 2 Harvest & Trustee Bank Heist","PAYDAY 2 Bank Heist","PAYDAY 2 Harvest and Trustee Bank Heist","Money Rain"),
 ("ULTRAKILL red elevator","ULTRAKILL Elevator","ULTRAKILL Elevator","Red Sky"),
 ("Portal Test Chamber 00","Portal Chamber 00","Portal Test Chamber 0","Rick and Morty Green Portal"),
 ("Portal Living Quarters","Portal Living Quarters","Portal Living Quarters","Portal to Space"),
 ("TF2 Intelligence Room","TF2 Room","Team Fortress 2 Intel Room","Office Room"),
 ("Half-Life 2 City 17","Half-Life 2 City 17","HL2 City 17","Anime City"),
 ("Halo landscape","Halo Landscape","Halo Landscape","Angel Halo"),
 ("Titanic midnight deck","Titanic Deck","Titanic Deck at Midnight","Moonlit Sea"),
 ("Pink strawberry milk love letters","Strawberry Milk","Pink Strawberry Milk Love Letters","Milk"),
 ("Japanese neon arcade","Japanese Arcade","Japanese Neon Arcade","Arcade Carpet"),
 ("Paparazzi magazine cover","Paparazzi Magazine","Paparazzi Magazine Cover","Fashion"),
 ("Unknown original background","","",""),
]

def bench():
    output=[]
    for label,key,good,bad in CASES:
        scene=identify(label)[0] or Scene(label,label)
        review=build_multi_pass_review({"creator_notes_only":True},None,label,{},None,None)
        timers=[]
        for _ in range(5):
            start=time.perf_counter()
            panels=render(label,label,review,{},dict(status="complete",total=0,rows=[]),[],{},{},{},{},[])
            timers.append(1000*(time.perf_counter()-start))
        top=panels["Overview"][0].title or ""
        titles=[m for page in panels.get("Ranked Titles",[]) for m in re.findall(r"\*\*\d+   (.+?)\*\*",page.description)]
        distinct=len({frozenset(words(t)) for t in titles})
        output.append(dict(label=label,winner=top,retained=(words(key)<=words(top) if key else not top),
             direct_positive=tier(scene,label,good)==0 if good else None,
             direct_negative=tier(scene,label,bad)==0 if bad else None,
             total=len(titles),distinct=distinct,ms=round(median(timers),2),
             max_embed=max(len(e) for p in panels.values() for e in p),titles=titles))
    return output

if __name__=="__main__":
    print(json.dumps(bench(),ensure_ascii=False,indent=2))
