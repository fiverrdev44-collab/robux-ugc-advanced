import os
import sys
import requests
import time
import json
import hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from psycopg2.extras import execute_values
from database import get_db_connection, setup_database
from creator_identity import catalog_identity, has_creator_type
from safe_roblox import get as safe_get, shared_circuit_open
from execution_policy import _parse_retry_after


def log(msg):
    print(msg, flush=True)


# ============================================================
# COOKIE POOLING
# ------------------------------------------------------------
# Reads ROBLOSECURITY_COOKIE_1 .. _5 (falls back to single
# ROBLOSECURITY_COOKIE if numbered ones aren't set).
# Only the first configured cookie is used. The scanner does not
# rotate accounts or sessions to evade per-account/IP rate limits.
# ============================================================
COOKIES = []
for i in range(1, 6):
    c = os.getenv(f"ROBLOSECURITY_COOKIE_{i}")
    if c:
        COOKIES.append(c.strip())

if not COOKIES:
    single = os.getenv("ROBLOSECURITY_COOKIE")
    if single:
        COOKIES.append(single.strip())

if not COOKIES:
    raise ValueError("No ROBLOSECURITY_COOKIE configured!")

# ============================================================
# ENDPOINTS
# ------------------------------------------------------------
# The /details endpoint is REQUIRED for Category+Subcategory
# filtering. Without /details, the API silently ignores filters
# and returns generic items (which is why emotes never showed up).
# ============================================================
CATALOG_APIS = [
    "https://catalog.roblox.com/v1/search/items/details",
]

# Category 11 = Accessories, 3 = Clothing, 4 = BodyParts,
# 12 = AvatarAnimations (includes Emotes), 5 = Gear,
# 13 = CommunityCreations (UGC landing category)
# Broad category 4 requests return HTTP 400. Keep targeted searches.
CATEGORIES = [11, 3, 12, 5, 13]
SORT_TYPES = [0, 1, 2, 3, 4, 5]

# ============================================================
# THROUGHPUT
# ------------------------------------------------------------
# One primary authenticated session; the shared scheduler enforces the
# endpoint budget and concurrency. Workers are deliberately capped and do not
# scale with the number of configured cookies.
# ============================================================
WORKERS_PER_COOKIE = 3
WORKERS = WORKERS_PER_COOKIE

DELAY = 0.4                # legacy value; shared scheduler owns pacing
MAX_PAGES_PER_QUERY = 6
HTTP_TIMEOUT = 10
MAX_429_RETRIES = 0        # 429s are deferred to the shared circuit
QUERY_TIMEOUT = 60

# Roblox catalog constants
EMOTE_CATEGORY = 12
EMOTE_SUBCATEGORY = 39
COMMUNITY_CATEGORY = 13

SALES_TYPE_FOR_SALE = 1
ASSET_TYPE_EMOTE = 61

# ============================================================
# ID BOUNDS — CRITICAL FIX
# ------------------------------------------------------------
# Modern Roblox catalog IDs (including ALL UGC emotes created
# since 2023) are 13-15 digits (10^12 – 10^15). The old
# MAX_VALID_ID of 10^10 silently rejected every emote before
# it could be saved.
# ============================================================
MIN_VALID_ID = 1_000_000
MAX_VALID_ID = 100_000_000_000_000_000   # 10^17

# ============================================================
# SESSIONS
# ------------------------------------------------------------
# One primary authenticated session. Configured cookie pools are retained for
# compatibility, but the scanner never rotates accounts to evade a 429.
# ============================================================
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.roblox.com/",
    "Origin": "https://www.roblox.com",
}

SESSIONS = []
for cookie in COOKIES:
    s = requests.Session()
    s.cookies.set(".ROBLOSECURITY", cookie, domain=".roblox.com", secure=True)
    s.headers.update(HEADERS)
    SESSIONS.append(s)

def get_session():
    """Return the single primary authenticated session (never rotates)."""
    return SESSIONS[0]


UGC_KEYWORDS = [
    "hat", "hair", "face", "shirt", "pants", "jacket", "shoe", "wing", "tail",
    "ear", "horn", "crown", "chain", "necklace", "backpack", "bag", "sword",
    "pet", "cute", "emo", "goth", "y2k", "pastel", "cyber", "kawaii", "fluffy",
    "bear", "cat", "dog", "dragon", "angel", "demon", "robot", "armor", "cape",
    "mask", "glasses", "bandage", "coquette", "grunge", "vampire", "fairy"
]

CLASSIC_KEYWORDS = [
    "t-shirt", "tshirt", "shirt", "pants", "jeans", "hoodie", "sweater",
    "jacket", "plaid", "flannel", "preppy", "grunge", "y2k", "emo", "goth",
    "aesthetic", "streetwear", "casual", "dress", "skirt", "shorts", "cargo",
    "denim", "leather", "sports", "jersey", "varsity", "anime", "kawaii"
]

EMOTE_KEYWORDS = [
    "dance", "floss", "griddy", "dab", "moonwalk", "shuffle", "renegade",
    "wave", "spin", "twirl", "kick", "bounce", "jump", "walk", "run",
    "gangnam", "salsa", "ballet", "breakdance", "krump", "hiphop",
    "twist", "robot", "vogue", "stanky", "dougie", "whip", "nae nae",
    "milky", "milkshake", "tiktok",
    "clap", "cheer", "salute", "pose", "flex", "point", "thumbsup",
    "peace", "handshake", "hug", "highfive", "heart",
    "kiss", "wink", "nod", "shrug", "pray",
    "laugh", "cry", "rage", "angry", "sad", "happy", "silly", "cringe",
    "shy", "confused", "shock", "surprised", "smile",
    "idle", "sit", "crouch", "sleep", "meditate", "levitate", "float",
    "hover", "fly", "swim", "victory", "defeat", "fall",
    "cat", "dog", "bunny", "bear", "panda", "fox", "wolf", "dragon",
    "frog", "monkey", "penguin", "duck",
    "anime", "naruto", "dragonball", "jujutsu", "demon slayer", "onepiece",
    "kpop", "blackpink", "bts", "twice", "korean", "japanese",
    "jojo", "goku", "luffy", "gojo",
    "sigma", "rizz", "skibidi", "ohio", "gyatt", "mewing", "aura",
    "sus", "ratio", "goat", "slay", "bussin", "fanum", "cap", "yeet", "bruh",
    "emote", "expression", "gesture", "reaction", "animation",
    "greeting", "hello", "goodbye", "welcome", "swag", "hype", "party",
    "groove", "sway", "smooth", "savage", "epic", "goofy",
    "russian", "slav", "bollywood",
    "retro", "among", "imposter", "fortnite", "minecraft", "fnaf",
    "twerk", "shmoney",
    "smug", "crying", "sobbing", "dying", "dead", "ghost",
    "boxing", "karate", "taekwondo", "kungfu", "punch",
]

PRICE_RANGES = [(0, 0), (1, 10), (11, 50), (51, 100), (101, 500), (501, 10000)]


def is_valid_asset_id(iid):
    """Reject bundle IDs, user IDs, timestamps, and any other garbage."""
    try:
        n = int(iid)
    except (TypeError, ValueError):
        return False
    return MIN_VALID_ID <= n <= MAX_VALID_ID


def accepts_catalog_item(item, expected_asset_type):
    """Fail closed on unknown catalog type when a typed discovery is requested."""
    if not is_asset_item(item):
        return False
    actual = item.get("assetType")
    if actual is None:
        actual = item.get("assetTypeId")
    return str(actual) == str(expected_asset_type)


def is_asset_item(item):
    """
    Accept items the API marks as Asset.
    Reject bundles/universes which have different itemTypes.
    """
    if not isinstance(item, dict):
        return False
    item_type = (item.get("itemType") or "").lower()
    if item_type and "asset" not in item_type:
        return False
    return is_valid_asset_id(item.get("id"))


def get_dynamic_keywords():
    log("🧠 Loading learned keywords...")
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT keyword FROM learned_keywords ORDER BY score DESC LIMIT 100")
        rows = cur.fetchall()
        cur.close()
        conn.close()
        existing = set(UGC_KEYWORDS + CLASSIC_KEYWORDS + EMOTE_KEYWORDS)
        dynamic = [row[0] for row in rows if row[0] and row[0] not in existing][:80]
        log(f"🧠 Loaded {len(dynamic)} learned keywords.")
        return dynamic
    except Exception as e:
        log(f"⚠️ Learned keywords error: {e}")
        return []


class RejectedQuery(Exception):
    """Roblox rejected these parameters or a saved cursor."""


def try_api(api_url, params, *, start_cursor=None, start_pages=0,
            on_page=None, on_defer=None, before_request=None, page_details=None, raise_rejected=False):
    """
    Fetch one query's worth of results across pagination.

    All physical requests go through the shared safe_roblox transport. A 429
    or an already-open shared circuit returns partial results instead of
    rotating cookies or issuing a local retry storm.
    """
    session = get_session()
    found = set()
    cursor = start_cursor
    pages = start_pages
    filter_asset_type = params.get("_asset_type_filter")
    if filter_asset_type is not None:
        filter_asset_type = int(filter_asset_type)

    while pages < MAX_PAGES_PER_QUERY:
        if shared_circuit_open("catalog_search"):
            if on_defer:
                on_defer(None)
            return found, False
        if before_request:
            before_request()
        if shared_circuit_open("catalog_search") and before_request:
            if on_defer:
                on_defer(None)
            return found, False
        p = {k: v for k, v in params.items() if k != "_asset_type_filter"}
        if cursor:
            p["cursor"] = cursor
        try:
            resp = safe_get(
                "catalog_search", api_url, params=p, session=session,
                timeout=HTTP_TIMEOUT)
        except Exception as exc:
            log(f"[scanner] Request failed: {type(exc).__name__}")
            return found, False
        if resp.status_code != 200:
            log(f"[scanner] HTTP {resp.status_code}; "
                f"error={getattr(resp, 'error', None)}; "
                f"retry_after={getattr(resp, 'retry_after', None)}")
            if raise_rejected and resp.status_code == 400:
                raise RejectedQuery(bool(cursor))
            if on_defer and (resp.status_code == 429 or
                             getattr(resp, "error", None) == "circuit open"):
                on_defer(getattr(resp, "retry_after", None) or
                         _parse_retry_after(getattr(resp, "headers", {}).get("Retry-After")))
            return found, False

        try:
            data = resp.json()
            if not isinstance(data, dict) or not isinstance(data.get("data"), list):
                log("[scanner] Invalid catalog response shape")
                return found, False
            page_ids = set()
            if page_details is not None:
                page_details.clear()
            for item in data.get("data", []):
                if not is_asset_item(item):
                    continue
                if filter_asset_type is not None:
                    actual_type = item.get("assetType")
                    if actual_type is None:
                        actual_type = item.get("assetTypeId")
                    if str(actual_type) != str(filter_asset_type):
                        continue
                page_ids.add(int(item["id"]))
                if page_details is not None:
                    page_details[int(item["id"])] = item

            found.update(page_ids)
            cursor = data.get("nextPageCursor")
            pages += 1
        except Exception as exc:
            log(f"[scanner] Request failed: {type(exc).__name__}")
            return found, False

        # Persistence is outside the transport exception handler: DB errors
        # must fail the job, not be misclassified as rate-limit deferrals.
        done = not cursor or pages >= MAX_PAGES_PER_QUERY
        if on_page:
            on_page(page_ids, cursor, pages, done)
        if done:
            return found, True

    return found, True


def scan_query(params):
    for api_url in CATALOG_APIS:
        found, success = try_api(api_url, params)
        if found:
            return found
    return set()


def build_all_queries():
    log("🔨 Building query list...")
    queries = []

    # Dedicated background discovery, bounded to one query.
    # Private hint is removed before HTTP; results require assetType 92.
    queries.append({
        "keyword": "avatar background",
        "sortType": 3, "limit": 30,
        "_asset_type_filter": 92,
    })

    # ---- General category sweeps ----
    for cat in CATEGORIES:
        for sort in SORT_TYPES:
            queries.append({
                "category": cat,
                "sortType": sort,
                "limit": 30,
                "salesTypeFilter": SALES_TYPE_FOR_SALE,
            })

    # ---- Dedicated emote discovery ----
    for sort in SORT_TYPES:
        queries.append({
            "category": EMOTE_CATEGORY,
            "subcategory": EMOTE_SUBCATEGORY,
            "sortType": sort,
            "limit": 30,
            "salesTypeFilter": SALES_TYPE_FOR_SALE,
        })

    for kw in EMOTE_KEYWORDS[:60]:
        queries.append({
            "keyword": kw,
            "category": EMOTE_CATEGORY,
            "subcategory": EMOTE_SUBCATEGORY,
            "sortType": 2,
            "limit": 30,
            "salesTypeFilter": SALES_TYPE_FOR_SALE,
        })

    for min_p, max_p in PRICE_RANGES:
        queries.append({
            "category": EMOTE_CATEGORY,
            "subcategory": EMOTE_SUBCATEGORY,
            "minPrice": min_p,
            "maxPrice": max_p,
            "sortType": 2,
            "limit": 30,
            "salesTypeFilter": SALES_TYPE_FOR_SALE,
        })

    # ---- Alternative emote path: assetType=61 ----
    for sort in [0, 2, 3]:
        queries.append({
            "assetType": ASSET_TYPE_EMOTE,
            "sortType": sort,
            "limit": 30,
            "salesTypeFilter": SALES_TYPE_FOR_SALE,
        })

    # ---- General keyword sweeps ----
    all_keywords = sorted(set(UGC_KEYWORDS + CLASSIC_KEYWORDS + EMOTE_KEYWORDS))
    for kw in all_keywords:
        for sort in [0, 2]:
            queries.append({
                "keyword": kw,
                "sortType": sort,
                "limit": 30,
                "salesTypeFilter": SALES_TYPE_FOR_SALE,
            })

    # ---- Price-band sweeps ----
    for min_p, max_p in PRICE_RANGES:
        queries.append({
            "minPrice": min_p,
            "maxPrice": max_p,
            "sortType": 2,
            "limit": 30,
            "salesTypeFilter": SALES_TYPE_FOR_SALE,
        })

    # ---- Learned keywords ----
    for kw in get_dynamic_keywords():
        queries.append({
            "keyword": kw,
            "sortType": 2,
            "limit": 30,
            "salesTypeFilter": SALES_TYPE_FOR_SALE,
        })

    log(f"🔨 Built {len(queries)} queries.")
    return queries


def _item_row(iid, d):
    favs = d.get("favorite_count")
    identity = catalog_identity(d)
    return (iid, (d.get("name") or "")[:500], favs, d.get("price") or 0,
            (d.get("description") or "")[:5000],
            (d.get("creator_name") or "")[:200],
            identity["creator_id"], identity["creator_type"],
            identity["creator_verified"],
            d.get("asset_type_id") or 0,
            ("known" if favs is not None else "missing"))


def _upsert_items(cur, rows, has_type):
    """Persist batch-client rows without erasing known creator identity."""
    if has_type:
        template = ("(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                    "CURRENT_TIMESTAMP)")
        sql = """
            INSERT INTO items (id, name, favorite_count, price, description,
                               creator_name, creator_id, creator_type,
                               creator_verified, asset_type_id,
                               favorite_status, fetched_at)
            VALUES %s
            ON CONFLICT (id) DO UPDATE SET
                favorite_count = EXCLUDED.favorite_count,
                favorite_status = EXCLUDED.favorite_status,
                price = EXCLUDED.price,
                description = EXCLUDED.description,
                name = EXCLUDED.name,
                creator_name = COALESCE(NULLIF(EXCLUDED.creator_name, ''),
                                        items.creator_name),
                creator_id = COALESCE(EXCLUDED.creator_id, items.creator_id),
                creator_type = COALESCE(EXCLUDED.creator_type,
                                        items.creator_type),
                creator_verified = COALESCE(EXCLUDED.creator_verified,
                                            items.creator_verified),
                asset_type_id = EXCLUDED.asset_type_id,
                fetched_at = CURRENT_TIMESTAMP
        """
        values = rows
    else:
        template = ("(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                    "CURRENT_TIMESTAMP)")
        sql = """
            INSERT INTO items (id, name, favorite_count, price, description,
                               creator_name, creator_id, creator_verified,
                               asset_type_id, favorite_status, fetched_at)
            VALUES %s
            ON CONFLICT (id) DO UPDATE SET
                favorite_count = EXCLUDED.favorite_count,
                favorite_status = EXCLUDED.favorite_status,
                price = EXCLUDED.price,
                description = EXCLUDED.description,
                name = EXCLUDED.name,
                creator_name = COALESCE(NULLIF(EXCLUDED.creator_name, ''),
                                        items.creator_name),
                creator_id = COALESCE(EXCLUDED.creator_id, items.creator_id),
                creator_verified = COALESCE(EXCLUDED.creator_verified,
                                            items.creator_verified),
                asset_type_id = EXCLUDED.asset_type_id,
                fetched_at = CURRENT_TIMESTAMP
        """
        values = [(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[8], r[9],
                   r[10]) for r in rows]
    execute_values(cur, sql, values, template=template, page_size=100)


def scan_id_window(cur, count=600):
    """Monotonic ID stepping: probe the next asset-ID window in 30-item batches.

    Roblox asset IDs increase over time, so walking forward from the highest
    known ID finds new catalog items without search pagination. Valid metadata
    is upserted directly; the cursor is persisted so empty windows advance.
    """
    from roblox_batch_client import fetch_id_window_sync

    cur.execute("select coalesce(max(id), 0) from items")
    max_items = int(cur.fetchone()[0] or 0)
    cur.execute("select coalesce(max(id), 0) from discovered_items")
    max_disc = int(cur.fetchone()[0] or 0)
    cur.execute("select pattern_value from creator_patterns where pattern_key = %s",
                ("scanner_id_cursor",))
    row = cur.fetchone()
    cursor = int(row[0]) if row and str(row[0]).isdigit() else 0
    start = max(max_items, max_disc, cursor, MIN_VALID_ID - 1) + 1
    count = max(30, min(int(count), 3000))

    found, failed = fetch_id_window_sync(start, count, max_batch=30,
                                         rate_per_min=90, max_concurrency=3)
    rows = [_item_row(iid, d) for iid, d in found.items()
            if is_valid_asset_id(iid)]
    if rows:
        _upsert_items(cur, rows, has_creator_type(cur))

    # Never move past a window containing transport failures. Successful rows
    # are safe to upsert again on retry.
    if any(reason != "not found (batch)" for reason in failed.values()):
        return start, len(rows), len(failed)

    cur.execute("""
        INSERT INTO creator_patterns (pattern_key, pattern_value, updated_at)
        VALUES (%s, %s, CURRENT_TIMESTAMP)
        ON CONFLICT (pattern_key) DO UPDATE SET
            pattern_value = EXCLUDED.pattern_value,
            updated_at = CURRENT_TIMESTAMP
    """, ("scanner_id_cursor", str(start + count - 1)))
    return start, len(rows), len(failed)


def _query_key(query):
    return hashlib.sha256(json.dumps(query, sort_keys=True).encode()).hexdigest()


CHECKPOINT_KEY = "scanner_query_checkpoint_v2"
PAGE_KEY = "scanner_page_checkpoint_v3"
COOLDOWN_KEY = "scanner_cooldown_v3"
PAUSED_KEY = "scanner_paused_queries_v1"


def _read_pattern(cur, key):
    cur.execute("SELECT pattern_value FROM creator_patterns WHERE pattern_key=%s",
                (key,))
    row = cur.fetchone()
    return row[0] if row else None


def _write_pattern(cur, key, value):
    cur.execute("""INSERT INTO creator_patterns (pattern_key, pattern_value, updated_at)
                   VALUES (%s,%s,CURRENT_TIMESTAMP)
                   ON CONFLICT (pattern_key) DO UPDATE SET
                   pattern_value=EXCLUDED.pattern_value, updated_at=CURRENT_TIMESTAMP""",
                (key, value))


def _read_state(cur, key):
    value = _read_pattern(cur, key)
    if not value:
        return {}
    state = json.loads(value)
    if not isinstance(state, dict):
        raise ValueError(f"Invalid scanner state: {key}")
    return state


def _cooldown_delay(previous_strikes, retry_after):
    # Conservative fallback, exponential on repeated interrupted queries.
    # Never shorten an explicit upstream Retry-After deadline.
    fallback = min(3600, 300 * 2 ** min(4, max(0, previous_strikes)))
    return max(fallback, float(retry_after or 0))


def _store_details(cur, details):
    """Insert complete catalog results only. The queue handles all other IDs."""
    rows = []
    for iid, item in sorted(details.items()):
        kind = item.get("assetType") or item.get("assetTypeId")
        price, favs = item.get("price"), item.get("favoriteCount")
        if not (item.get("itemType") == "Asset"
                and type(kind) is int and 0 < kind <= 1000
                and type(price) is int and 0 <= price <= 1_000_000
                and type(favs) is int and 0 <= favs <= 10_000_000_000
                and all(isinstance(item.get(k), str) for k in
                        ("name", "description", "creatorName"))
                and item["name"].strip() and item["creatorName"].strip()):
            continue
        identity = catalog_identity(item)
        if not identity["creator_id"] or not identity["creator_type"]:
            continue
        rows.append(_item_row(iid, dict(identity, name=item["name"],
                    description=item["description"], creator_name=item["creatorName"],
                    price=price, favorite_count=favs, asset_type_id=kind)))
    if not rows:
        return 0
    cur.execute("SAVEPOINT catalog_insert")
    try:
        execute_values(cur, """
            INSERT INTO items (id, name, favorite_count, price, description,
                creator_name, creator_id, creator_type, creator_verified,
                asset_type_id, favorite_status, fetched_at)
            VALUES %s ON CONFLICT (id) DO NOTHING""", rows,
            template="(" + ",".join(["%s"] * 11) + ",CURRENT_TIMESTAMP)",
            page_size=len(rows))
        return cur.rowcount
    except Exception as exc:
        cur.execute("ROLLBACK TO SAVEPOINT catalog_insert")
        log(f"[scanner] details queued for enrichment ({type(exc).__name__})")
        return 0
    finally:
        cur.execute("RELEASE SAVEPOINT catalog_insert")


def run_scanner(*, scheduled=False):
    log("Scanner started")
    setup_database()
    queries = build_all_queries()
    if not queries:
        raise RuntimeError("No discovery queries configured")
    # Deduplicate exact queries without changing the existing priority order.
    queries = list({_query_key(q): q for q in queries}.values())
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT pg_try_advisory_lock(%s)", (73109201,))
        if not cur.fetchone()[0]:
            raise RuntimeError("Another scanner is running")
        keys = [_query_key(q) for q in queries]
        key = _read_pattern(cur, CHECKPOINT_KEY)
        # Migrate a checkpoint inside the removed six-query sweep.
        if key not in keys and key in {
            _query_key(dict(category=4, sortType=sort, limit=30,
                            salesTypeFilter=SALES_TYPE_FOR_SALE))
            for sort in SORT_TYPES
        }:
            key = next((k for k, q in zip(keys, queries)
                        if q.get("category") == 12), None)
            log("[scanner] moved rejected category 4 checkpoint to next category")
        offset = keys.index(key) if key in keys else 0
        saved = _read_state(cur, PAGE_KEY)
        cooldown = _read_state(cur, COOLDOWN_KEY)
        paused = _read_state(cur, PAUSED_KEY)
        # Learned keywords can disappear between runs.
        paused = {k: value for k, value in paused.items() if k in keys}
        strikes = max(0, int(cooldown.get("strikes", 0)))
        remaining = float(cooldown.get("until", 0)) - time.time()
        conn.commit()
        if remaining > 0:
            log(f"[scanner] DEFERRED: persisted cooldown; remaining={remaining:.0f}s")
            return scheduled
        completed = new_count = 0
        skipped = pages_saved = 0
        max_queries = max(1, min(len(queries), int(os.getenv("SCANNER_QUERY_BUDGET", "120"))))
        # No startup burst. Increase spacing after repeated rate limits.
        interval = max(6.0, float(os.getenv("SCANNER_MIN_INTERVAL", "6")),
                       min(30.0, 6.0 * 2 ** min(strikes, 3)))
        last_request = None

        def before_request():
            nonlocal last_request
            if last_request is not None:
                time.sleep(max(0, interval - (time.monotonic() - last_request)))
            last_request = time.monotonic()

        started = time.monotonic()
        for step in range(max_queries):
            # Leave time for the final query and the workflow's pipeline lock.
            if time.monotonic() - started >= 4500:
                log(f"[scanner] TIME BUDGET: completed={completed}, inserted={new_count}")
                return False
            idx = (offset + step) % len(queries)
            key = keys[idx]
            cursor, pages = None, 0
            resume = saved if saved.get("key") == key else paused.get(key, {})
            if resume:
                p = resume.get("pages", 0)
                c = resume.get("cursor")
                if isinstance(p, int) and 0 < p < MAX_PAGES_PER_QUERY and isinstance(c, str) and c:
                    cursor, pages = c, p
            # Persist the current key even if the first request fails.
            _write_pattern(cur, CHECKPOINT_KEY, key)
            conn.commit()
            deferred = False
            latest = resume
            details = {}

            def on_page(ids, next_cursor, page_count, done):
                nonlocal new_count, latest, pages_saved
                if ids:
                    rows = [(i,) for i in sorted(ids)]
                    execute_values(cur, "INSERT INTO discovered_items (id) VALUES %s ON CONFLICT (id) DO NOTHING",
                                   rows, page_size=len(rows))
                    new_count += cur.rowcount
                direct = _store_details(cur, details)
                if key in paused:
                    del paused[key]
                    _write_pattern(cur, PAUSED_KEY, json.dumps(paused))
                log(f"[scanner] query={idx+1} page={page_count} valid_ids={len(ids)} direct_items={direct}")
                if done:
                    _write_pattern(cur, CHECKPOINT_KEY, keys[(idx + 1) % len(keys)])
                    _write_pattern(cur, PAGE_KEY, "{}")
                    _write_pattern(cur, COOLDOWN_KEY, "{}")
                elif next_cursor:
                    latest = {"key": key, "cursor": next_cursor, "pages": page_count}
                    _write_pattern(cur, PAGE_KEY, json.dumps(latest))
                else:
                    _write_pattern(cur, PAGE_KEY, "{}")
                conn.commit()
                pages_saved += 1

            def on_defer(retry_after):
                nonlocal deferred
                deferred = True
                delay = _cooldown_delay(strikes, retry_after)
                _write_pattern(cur, COOLDOWN_KEY, json.dumps({
                    "until": time.time() + delay, "strikes": strikes + 1, "key": key}))
                # A repeatedly throttled query must not monopolize the feed.
                # Park its cursor atomically and stop all requests until cooldown.
                if len(keys) > 1 and strikes and cooldown.get("key", key) == key:
                    if latest:
                        paused[key] = latest
                    _write_pattern(cur, PAUSED_KEY, json.dumps(paused))
                    _write_pattern(cur, PAGE_KEY, "{}")
                    _write_pattern(cur, CHECKPOINT_KEY, keys[(idx + 1) % len(keys)])
                    log(f"[scanner] parked query {idx+1}, next={(idx+1) % len(keys)+1}")
                conn.commit()
                log(f"[scanner] DEFERRED: cooldown={delay:.0f}s")

            try:
                _, ok = try_api(CATALOG_APIS[0], queries[idx],
                                start_cursor=cursor, start_pages=pages,
                                on_page=on_page, on_defer=on_defer,
                                before_request=before_request, page_details=details,
                                raise_rejected=True)
            except RejectedQuery as exc:
                # Discard only this rejected cursor. Revisit on the next sweep.
                paused.pop(key, None)
                _write_pattern(cur, PAUSED_KEY, json.dumps(paused))
                _write_pattern(cur, PAGE_KEY, "{}")
                _write_pattern(cur, CHECKPOINT_KEY, keys[(idx + 1) % len(keys)])
                conn.commit()
                saved = {}
                skipped += 1
                log(f"[scanner] WARNING HTTP 400 query={idx+1} "
                    f"category={queries[idx].get('category')} cursor={exc.args[0]} "
                    f"next={(idx+1) % len(keys)+1}")
                if skipped >= 3 and not pages_saved:
                    raise RuntimeError("Three rejected queries without a saved page")
                continue
            if not ok:
                if deferred:
                    log(f"[scanner] DEFERRED at query {idx+1}/{len(queries)}; "
                        f"completed={completed}, inserted={new_count}; checkpoint retained")
                    # The scheduled unit of work is durable page progress.
                    # Keep strict completion semantics for programmatic callers.
                    if scheduled and pages_saved:
                        log(f"[scanner] PARTIAL: saved {pages_saved} pages before cooldown")
                        return True
                    return False
                raise RuntimeError(f"Discovery failed at query {idx+1}/{len(queries)}; "
                                   f"completed={completed}, inserted={new_count}; checkpoint retained")
            saved = {}
            strikes = 0
            completed += 1
            log(f"[scanner] completed {completed}/{max_queries}; new IDs={new_count}")
        if skipped and not pages_saved:
            raise RuntimeError("All attempted queries rejected")
        log(f"[scanner] skipped={skipped} pages_saved={pages_saved}")
        log(f"[scanner] Completed {completed} queries; inserted {new_count} new IDs")
        return True
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    try:
        if not run_scanner(scheduled=True):
            log("[scanner] INCOMPLETE: progress saved for the next scheduled run")
            sys.exit(75)
    except Exception as e:
        log(f"❌ FATAL: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
