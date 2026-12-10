"""Bounded pixel comparisons for verified Avatar Background thumbnails."""
from io import BytesIO
from time import monotonic
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageOps
import requests

from safe_roblox import get as safe_get

THUMBNAILS_URL = "https://thumbnails.roblox.com/v1/assets"
MAX_CANDIDATES = 6
MAX_THUMBNAIL_BYTES = 512 * 1024


def _image(payload, max_pixels):
    try:
        with Image.open(BytesIO(payload), formats=("PNG", "JPEG", "BMP", "WEBP")) as source:
            if source.width * source.height > max_pixels:
                return None
            picture = ImageOps.exif_transpose(source).convert("RGBA")
            alpha = picture.getchannel("A")
            box = alpha.point(lambda value: 255 if value >= 96 else 0).getbbox()
            if not box:
                return None
            picture = picture.crop(box)
            backdrop = Image.new("RGBA", picture.size, (25, 25, 25, 255))
            return Image.alpha_composite(backdrop, picture).convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def _fingerprint(picture, shape):
    # Compare low-frequency colors and luminance layout in a common crop.
    return ImageOps.fit(picture, shape, Image.Resampling.LANCZOS).tobytes()


def _distance(art, other):
    # Roblox may pad the artwork or serve a square crop. Compare the same
    # field of view for both, allowing the reference's displayed aspect ratio.
    ratio = other.width / other.height
    shape = (max(6, min(16, round(10 * ratio))), 10)
    first = _fingerprint(art, shape)
    second = _fingerprint(other, shape)
    return sum(abs(a - b) for a, b in zip(first, second)) / len(first)


def _get_thumbnail(url, deadline):
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.username or parsed.password
                or parsed.port not in (None, 443)
                or not (parsed.hostname or "").endswith(".rbxcdn.com")):
            return None, False
        remaining = deadline - monotonic()
        if remaining <= 0:
            return None, False
        with requests.get(url, stream=True, allow_redirects=False,
                          timeout=min(3, remaining)) as response:
            if response.status_code != 200:
                return None, response.status_code == 429
            data = bytearray()
            for chunk in response.iter_content(chunk_size=16384):
                data.extend(chunk)
                if len(data) > MAX_THUMBNAIL_BYTES or monotonic() >= deadline:
                    return None, False
        return _image(data, 1024 * 1024), False
    except (ValueError, requests.RequestException):
        return None, False


def _comparison_board(art, ranked):
    tiles = [("Your artwork", art)] + [
        (f"Match {index}", image) for index, (_, image, _) in enumerate(ranked, 1)
    ]
    board = Image.new("RGB", (640, 204 * ((len(tiles) + 1) // 2)), "#191a1f")
    text = ImageDraw.Draw(board)
    for index, (label, picture) in enumerate(tiles):
        column, row = index % 2, index // 2
        x, y = column * 320 + 8, row * 204 + 8
        frame = ImageOps.pad(picture, (304, 166), color="#222329",
                             method=Image.Resampling.LANCZOS)
        board.paste(frame, (x, y))
        text.text((x, y + 173), label, fill="#ffffff")
    output = BytesIO()
    board.save(output, format="PNG")
    output.seek(0)
    return output


def compare_thumbnails(payload, candidates):
    """Compare a bounded sample. A missing thumbnail never counts as a mismatch."""
    art = _image(payload, 16 * 1024 * 1024)
    if art is None:
        return {"status": "invalid_image", "rows": [], "attempted": 0}

    by_id = {}
    for candidate in candidates:
        item_id = candidate.get("asset_id")
        if (candidate.get("asset_type_id") == 92 and type(item_id) is int
                and 0 < item_id < 2**63):
            by_id.setdefault(item_id, candidate)
        if len(by_id) == MAX_CANDIDATES:
            break
    result = {"status": "unavailable", "rows": [], "attempted": len(by_id), "compared": 0}
    if not by_id:
        return result

    response = safe_get("background_thumbnails", THUMBNAILS_URL,
                        params={"assetIds": ",".join(map(str, by_id)), "size": "420x420",
                                "format": "Png", "isCircular": "false"}, timeout=6)
    if response.status_code != 200:
        return result
    body = response.json()
    if not isinstance(body, dict) or not isinstance(body.get("data"), list):
        return result

    seen, matches = set(), []
    deadline = monotonic() + 9
    for row in body["data"]:
        if not isinstance(row, dict) or row.get("state") != "Completed":
            continue
        asset_id, url = row.get("targetId"), row.get("imageUrl")
        if (type(asset_id) is not int or asset_id not in by_id or asset_id in seen
                or not isinstance(url, str)):
            continue
        seen.add(asset_id)
        picture, limited = _get_thumbnail(url, deadline)
        if picture is not None:
            matches.append((_distance(art, picture), picture, by_id[asset_id]))
        if limited or monotonic() >= deadline:
            break
    if matches:
        ranked = sorted(matches, key=lambda match: (match[0], match[2]["asset_id"]))[:3]
        result.update(status="ok", compared=len(matches), rows=[x[2] for x in ranked],
                      board=_comparison_board(art, ranked))
    return result
