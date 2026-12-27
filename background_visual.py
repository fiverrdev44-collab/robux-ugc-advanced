"""Optional public thumbnail comparison, only after scene filtering."""
from io import BytesIO
import re
import time
from functools import lru_cache

import requests
from PIL import Image, ImageOps
from safe_roblox import get, shared_circuit_open, trip_shared_circuit

CDN = re.compile(r"https://[a-z0-9-]+\.rbxcdn\.com/[a-zA-Z0-9/_-]+")
API = "https://thumbnails.roblox.com/v1/assets"


def signature(payload):
    with Image.open(BytesIO(payload), formats=["PNG","JPEG","WEBP","BMP"]) as im:
        if im.width * im.height > 16000000:
            raise ValueError("large image")
        small = ImageOps.contain(im, (96,96)).convert("RGBA")
        canvas = Image.new("RGB", small.size, (128,128,128))
        canvas.paste(small, mask=small.getchannel("A"))
        return canvas.resize((4,4), Image.Resampling.BOX).tobytes()


def distance(a,b):
    return sum(abs(x-y) for x,y in zip(a,b))/(255*len(a))


@lru_cache(maxsize=128)
def _thumbnail(url):
    if not CDN.fullmatch(url):
        raise ValueError("invalid thumbnail origin")
    with requests.get(url, timeout=2, stream=True, allow_redirects=False) as r:
        if r.status_code == 429:
            trip_shared_circuit(r.headers.get("Retry-After"))
        if r.status_code != 200:
            raise ValueError("thumbnail unavailable")
        payload = r.raw.read(524289)
        if len(payload)>524288:
            raise ValueError("large thumbnail")
        return signature(payload)


def compare(payload, competitors):
    ids = [c["asset_id"] for c in competitors[:5] if type(c.get("asset_id")) is int and c["asset_id"]>0]
    if not ids or not payload or shared_circuit_open("thumbnails"):
        return []
    start = time.monotonic()
    target = signature(payload)
    response = get("thumbnails", API, params=dict(assetIds=",".join(map(str,ids)),
                   size="150x150",format="Png",isCircular="false"),timeout=4)
    if response.status_code != 200:
        return []
    ranked = []
    for row in (response.json().get("data") or [])[:5]:
        if time.monotonic()-start>7 or shared_circuit_open("thumbnails"):
            break
        iid, url = row.get("targetId"), row.get("imageUrl")
        if iid not in ids or row.get("state")!="Completed" or not CDN.fullmatch(url or ""):
            continue
        try:
            diff = distance(target, _thumbnail(url))
        except (requests.RequestException, OSError, ValueError):
            continue
        ranked.append((diff, iid, url))
    return sorted(ranked)
