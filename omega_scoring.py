"""Bounded editorial weights. No prediction of buyer activity."""
import os
import re
from background_ranking import words

def weight(key,default):
    try:
        return max(0,min(default*2,int(os.getenv("VANTA_WEIGHT_"+key,default))))
    except ValueError:
        return default


def evaluate(title,scene,lane,angles,overlap,review):
    tokens = re.findall(r"[a-z0-9]+",title.lower())
    subject = words(scene.subject)
    t = words(title)
    if (len(tokens)!=len(set(tokens)) and any(tokens.count(x)>1 for x in t if len(x)>2)
            or re.search(r"(?i)\b(generic|endless|forgotten|quiet|luxury black fashion)\b",title)
            and not t<=subject):
        return
    if not subject or not t & subject and lane=="original" and not scene.hooks:
        return
    if not scene.brand and len(subject)==1 and len(t)==1 and subject <= {"mountain","room","gaming","sky","scene"}:
        return
    recall = len(t & subject)/len(subject)
    brand = words(scene.brand)
    score = weight("SUBJECT",18)*recall + (weight("BRAND",9) if brand and brand<=t else 0)
    score += weight("EARLY",4) if subject & set(tokens[:3]) else 0
    score += weight("INTENT",4) if "background" in tokens or lane=="search" else 0
    score += weight("ANGLE",6) if lane in angles else 0
    score += weight("CLARITY",3) if 2<=len(tokens)<=6 else -max(0,len(tokens)-6)
    if title==review.get("winner") and lane=="original":
        score+=2
    if scene.identity and scene.identity.location=="Bank Heist" and {"bank","heist"}<=t and brand<=t:
        score+=max(0,10-len(tokens))
    if scene.identity and scene.identity.location=="Intel Room" and "intelligence" in t:
        score+=weight("ALIAS",13)
    return round(score-3*overlap,2)
