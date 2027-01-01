"""Bounded Avatar Background discovery and daily observation collection.

Uses the existing rate-limited read-only catalog transports and the existing
items/item_history schema. Never infers creation time or growth from discovery.
No new Discord command, migration, credentials, or AI call is required.
"""
import threading
import json
import time

from creator_identity import catalog_identity
from safe_roblox import get as safe_get, shared_circuit_open
from time_utils import ensure_utc, utc_now

SEARCH_URL = "https://catalog.roblox.com/v1/search/items/details"
DETAILS_URL = "https://economy.roblox.com/v2/assets/{}/details"
FAVORITES_URL = "https://catalog.roblox.com/v1/catalog/items/{}/details?itemType=Asset"
ASSET_TYPE = 92
# General terms run every cycle; rotating scene seeds expand beyond one query.
DISCOVERY = "[catalog discovery]"
GENERAL = ("avatar background", "background")
SCENES = ("city", "forest", "room", "street", "sky", "meme", "horror",
          "game", "beach", "space", "garden", "school", "office", "castle",
          "landscape", "anime", "retro", "map", "cozy", "ocean", "arcade",
          "desert", "mountain", "neon", "fashion", "luxury", "kawaii", "liminal",
          "photography", "fantasy", "nostalgia", "runway", "winter", "summer",
          "halloween", "spring", "tf2", "2fort", "portal test chamber", "halo infinite",
          "half-life 2", "japanese arcade", "paparazzi", "overwatch",
          "payday 2 bank heist", "ultrakill elevator", "titanic deck", "strawberry milk",
          "counter strike", "gmod", "halo landscape", "tf2 intel room")
MAX_SEARCH_PAGES = 12
REFRESH_LIMIT = 120
DATE_LIMIT = 8
_LOCK = threading.Lock()


def _integer(value, maximum=2147483647):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if 0 <= n <= maximum else None


def _normalize(raw, now):
    if not isinstance(raw, dict):
        return None
    if raw.get("itemType") and str(raw["itemType"]).lower() != "asset":
        return None
    kind = raw.get("assetType", raw.get("assetTypeId", raw.get("asset_type_id")))
    if str(kind) != "92":
        return None
    iid = _integer(raw.get("id"), 9223372036854775807)
    name = raw.get("name")
    if not iid or not isinstance(name, str) or not name.strip():
        return None
    created = ensure_utc(raw.get("itemCreatedUtc") or raw.get("created_at"))
    if created and created > now:
        created = None
    identity = catalog_identity(raw)
    return dict(id=iid, name=name[:500],
                description=str(raw.get("description") or "")[:5000],
                favorite_count=_integer(raw.get("favoriteCount",
                                                raw.get("favorite_count"))),
                price=None if raw.get("price_missing") else _integer(raw.get("price")),
                creator_name=str(raw.get("creatorName") or raw.get("creator_name") or "")[:200],
                created_at=created, **identity)


def _fetch_favorite_count(item_id):
    """Read catalog favoriteCount when the batch response omits it.

    Zero is a valid observation. Only a missing field triggers this fallback;
    rate limits and unavailable responses remain unknown, never zero.
    """
    if shared_circuit_open("catalog_details"):
        return None
    try:
        response = safe_get(
            "catalog_details", FAVORITES_URL.format(int(item_id)), timeout=10)
        if response.status_code != 200:
            return None
        payload = response.json() or {}
        value = payload.get("favoriteCount")
        if value is None:
            return None
        return _integer(value)
    except Exception:
        return None


def _queries(now):
    slot = int(now.timestamp()) // (6 * 3600)
    offset = (slot * 4) % len(SCENES)
    # A cooldown may end the cycle after a single page. Preserve a scene
    # observation before spending the remaining budget on deeper discovery.
    scenes = [(SCENES[(offset + i) % len(SCENES)] + " background", "Relevance")
              for i in range(4)]
    return scenes[:1] + [(term, "Relevance") for term in GENERAL] + scenes[1:] + [
        (term, 3) for term in GENERAL]


def plan_cycle(cur, now):
    """Revisit productive panels and explore unseen scenes without replaying a restart."""
    cur.execute("""
        SELECT q.query, max(r.started_at), count(*),
               bool_or(coalesce((r.filters->>'pressured')::boolean,false)
                        AND r.started_at>now()-interval '18 hours'),
               avg((r.filters->>'matches')::float)
        FROM search_runs r JOIN search_queries q ON q.id=r.query_id
        WHERE r.source='background_worker' AND r.status='completed'
          AND r.started_at BETWEEN now()-interval '14 days' AND now()
        GROUP BY q.query
    """)
    history = {q:(stamp,n,pressure,yield_count) for q,stamp,n,pressure,yield_count in cur.fetchall()}
    pressure = any(r[2] for r in history.values())
    def age(q):
        return (now-history[q][0]).total_seconds()/3600 if q in history else float("inf")
    terms = [s+" background" for s in SCENES]
    terms += ["neon arcade background", "fashion runway background", "liminal hallway background",
              "kawaii bedroom background", "rainy city background", "moonlit shrine background"]
    slot = int(now.timestamp())//21600
    shift = slot % len(terms)
    rotation = terms[shift:] + terms[:shift]
    fresh = [q for q in rotation if age(q)>=6]
    # Twice daily prioritize a repeatable sample. Reserve the other slots for breadth.
    revisits = [q for q in fresh if q in history and age(q)>=18]
    revisits.sort(key=lambda q: (history[q][1]>1, -(history[q][3] or 0), -age(q)))
    explore = sorted(fresh,key=age,reverse=True)
    if age(DISCOVERY)>=24 and (not pressure or slot%4==0):
        first = [DISCOVERY]
    elif slot%2 and revisits:
        first = revisits[:1]
    else:
        first = explore[:1]
    queue = list(dict.fromkeys(first + explore[:2] + revisits[:2] +
                               [q for q in GENERAL if age(q)>=6] + explore))
    planned = [(q,"Relevance") for q in queue[:6]] + [(q,3) for q in GENERAL]
    return planned, 1 if pressure else MAX_SEARCH_PAGES


def refresh_budget(prior):
    """Recover one batch at a time. Do not increase load after an empty refresh."""
    if prior.get("deferred") or (prior.get("refresh_failures") and not prior.get("refreshed")):
        return 30
    return min(REFRESH_LIMIT, prior.get("refresh_budget",REFRESH_LIMIT)+30)


def batch_outcomes(failed):
    """The client maps failures to item IDs. Never emit those IDs or raw errors."""
    counts={"batch_rate_limited":0,"batch_circuit":0,"batch_missing":0,
            "batch_denied":0,"batch_server":0,"batch_other":0}
    for reason in (failed or {}).values():
        key={"rate limited":"batch_rate_limited","circuit open":"batch_circuit",
             "404":"batch_missing","not found (batch)":"batch_missing",
             "HTTP 403":"batch_denied","HTTP 401":"batch_denied"}.get(str(reason))
        if key is None:
            key="batch_server" if str(reason).startswith("HTTP 5") else "batch_other"
        counts[key]+=1
    return counts


def discover(now, get=None, circuit=None, samples=None, plan=None, cursor_book=None, telemetry=None):
    if telemetry is None:
        telemetry={}
    telemetry.update(search_429=0,search_failure_status=0,search_invalid=0,search_exception=0)
    live = get is None
    get = get or safe_get
    circuit = circuit or shared_circuit_open
    deadline = time.monotonic() + 90
    found, requests, failures = {}, 0, 0
    queries, budget = plan if plan is not None else (_queries(now), MAX_SEARCH_PAGES)
    for keyword, sort in queries:
        cursor, seen = None, set()
        key = f"{keyword}:{sort}"
        saved = (cursor_book or {}).get(key,{})
        if saved.get("expires",0)<now.timestamp():
            saved = {}
        for _ in range(2 if keyword in GENERAL else 1):
            if requests >= budget:
                return found, requests, failures, False
            if live and requests and not circuit("catalog_search"):
                # Avoid a burst on the shared Oracle egress. The scheduled
                # worker sleeps off the event loop, without a DB connection.
                time.sleep(min(6, max(0, deadline-time.monotonic())))
            if time.monotonic() >= deadline or requests >= MAX_SEARCH_PAGES or circuit("catalog_search"):
                return found, requests, failures, True
            params = {"Keyword": keyword, "SortType": sort, "Limit": 30}
            if keyword == DISCOVERY:
                del params["Keyword"]
            if cursor:
                params["Cursor"] = cursor
            requests += 1
            try:
                response = get("catalog_search", SEARCH_URL, params=params,
                               timeout=max(.1,min(12,deadline-time.monotonic())))
                if response.status_code!=200:
                    telemetry["search_failure_status"]=int(response.status_code)
                if response.status_code==429:
                    telemetry["search_429"]+=1
                if response.status_code in (0, 429):
                    return found, requests, failures + 1, True
                if response.status_code in (401,403):
                    return found,requests,failures+1,False
                if response.status_code != 200:
                    if cursor_book is not None and cursor and response.status_code==400:
                        cursor_book.pop(key,None)
                    failures += 1
                    break
                body = response.json()
                if not isinstance(body, dict) or not isinstance(body.get("data"), list):
                    telemetry["search_invalid"]+=1
                    failures += 1
                    break
            except Exception:
                telemetry["search_exception"]+=1
                failures += 1
                break
            hits = []
            for position, raw in enumerate(body["data"], 1):
                row = _normalize(raw, now)
                if row is None:
                    continue
                hits.append((position, row.copy()))
                old = found.get(row["id"])
                if old:
                    # Keep observed fields when another result omits them.
                    for field in ("created_at", "favorite_count", "price",
                                "creator_id", "creator_type", "creator_verified"):
                        if row[field] is None:
                            row[field] = old[field]
                found[row["id"]] = row
            if samples is not None and cursor is None and sort == "Relevance":
                samples.append((keyword, utc_now(), len(body["data"]), hits))
            following = body.get("nextPageCursor")
            if cursor_book is not None and keyword in GENERAL:
                # Always observe the first page. Resume only the second request.
                if not isinstance(following,str) or not following or following==cursor or len(following)>2048:
                    cursor_book.pop(key,None)
                    break
                if cursor is None and saved.get("cursor"):
                    following = saved["cursor"]
                cursor_book[key] = dict(cursor=following,expires=now.timestamp()+86400)
            cursor = following
            if not cursor or not isinstance(cursor, str) or cursor in seen:
                break
            seen.add(cursor)
    return found, requests, failures, False


def store_visibility(cur, samples, pressured=False, source="background_worker"):
    """First-page relevance panels only. Keep original mixed-category positions."""
    from psycopg2.extras import execute_values
    for query, stamp, size, hits in samples:
        cur.execute("""
            INSERT INTO search_queries (query,family,source,enabled)
            VALUES (%s,'backgrounds','background_worker',false)
            ON CONFLICT(query) DO UPDATE SET updated_at=now() RETURNING id
        """, (query,))
        qid = cur.fetchone()[0]
        cur.execute("""
            INSERT INTO search_runs(query_id,started_at,finished_at,status,endpoint,
                sort_type,filters,pages,results_seen,source)
            VALUES (%s,%s,%s,'completed',%s,'Relevance',%s::jsonb,1,%s,%s)
            RETURNING id
        """, (qid,stamp,stamp,SEARCH_URL,json.dumps(dict(keyword=None if query==DISCOVERY else query,
               surface="catalog_default" if query==DISCOVERY else "keyword",limit=30,
               matches=len(hits),pressured=pressured,retained_asset_type=92,
               locale="unspecified",placement="unknown")),size,source))
        rid = cur.fetchone()[0]
        if hits:
            execute_values(cur, """
                INSERT INTO search_observations(run_id,query_id,item_id,position,page,
                    name,favorite_count,price,is_exact,observed_at) VALUES %s
                ON CONFLICT (run_id,item_id) DO NOTHING
            """, [(rid,qid,r["id"],pos,1,r["name"],r["favorite_count"],r["price"],
                   r["name"].casefold()==query.casefold(),stamp) for pos,r in hits])
    return len(samples)


def store_rows(cur, rows):
    """Store fresh observations; existing UTC-day uniqueness stays intact."""
    snapshots = 0
    for row in rows:
        cur.execute("""
            INSERT INTO items (id, name, description, favorite_count, price,
                creator_name, creator_id, creator_type, creator_verified,
                asset_type_id, created_at, fetched_at, favorite_status)
            VALUES (%(id)s, %(name)s, %(description)s, %(favorite_count)s,
                %(price)s, %(creator_name)s, %(creator_id)s, %(creator_type)s,
                %(creator_verified)s, 92, %(created_at)s, CURRENT_TIMESTAMP,
                CASE WHEN %(favorite_count)s IS NULL THEN 'missing' ELSE 'known' END)
            ON CONFLICT (id) DO UPDATE SET
                name = EXCLUDED.name,
                description = COALESCE(NULLIF(EXCLUDED.description, ''), items.description),
                favorite_count = COALESCE(EXCLUDED.favorite_count, items.favorite_count),
                favorite_status = CASE WHEN EXCLUDED.favorite_count IS NULL
                    THEN items.favorite_status ELSE 'known' END,
                price = COALESCE(EXCLUDED.price, items.price),
                creator_name = COALESCE(NULLIF(EXCLUDED.creator_name, ''), items.creator_name),
                creator_id = COALESCE(EXCLUDED.creator_id, items.creator_id),
                creator_type = COALESCE(EXCLUDED.creator_type, items.creator_type),
                creator_verified = COALESCE(EXCLUDED.creator_verified, items.creator_verified),
                asset_type_id = 92,
                created_at = COALESCE(items.created_at, EXCLUDED.created_at),
                fetched_at = CURRENT_TIMESTAMP
        """, row)
        if row["favorite_count"] is not None:
            cur.execute("""
                INSERT INTO item_history (item_id, favorite_count, total_sales, price)
                VALUES (%(id)s, %(favorite_count)s, NULL, %(price)s)
                ON CONFLICT DO NOTHING
            """, row)
            snapshots += max(0, cur.rowcount)
    return snapshots


def due_ids(cur, limit=REFRESH_LIMIT):
    """Reserve capacity independent of generic popularity/top-item limits."""
    cur.execute("""
        WITH due AS (
        SELECT i.id, i.created_at, h.last_at,
               row_number() OVER (ORDER BY
                  CASE WHEN i.created_at>=now()-interval '30 days' AND h.last_at>=now()-interval '7 days'
                       THEN 0 ELSE 1 END,
                  h.last_at ASC NULLS LAST, i.id) AS revisit
        FROM items i LEFT JOIN LATERAL (
            SELECT max(h.snapshot_at) AS last_at FROM item_history h
            WHERE h.item_id = i.id AND h.favorite_count IS NOT NULL
        ) h ON TRUE
        WHERE i.asset_type_id = 92
          AND (h.last_at IS NULL OR
               (h.last_at AT TIME ZONE 'UTC')::date <
               (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date)
        )
        SELECT id FROM due i
        ORDER BY CASE WHEN revisit<=%s AND last_at>=now()-interval '7 days'
                        AND created_at>=now()-interval '30 days' THEN 0 ELSE 1 END,
                 CASE WHEN mod(floor(extract(epoch from now())/21600)::bigint,4)=0 THEN 0
                      WHEN i.created_at >= NOW() - INTERVAL '30 days'
                      THEN 0 WHEN i.created_at IS NULL THEN 1 ELSE 2 END,
                 last_at ASC NULLS FIRST, md5(i.id::text || current_date::text)
        LIMIT %s
    """, (limit//3,limit))
    return [r[0] for r in cur.fetchall()]


def missing_dates(cur, now):
    cur.execute("""
        SELECT id FROM items WHERE asset_type_id = 92 AND created_at IS NULL
        ORDER BY md5(id::text || %s) LIMIT %s
    """, (str(int(now.timestamp()) // (6 * 3600)), DATE_LIMIT))
    return [r[0] for r in cur.fetchall()]


def _with_db(factory, fn):
    conn = factory()
    try:
        cur = conn.cursor()
        try:
            value = fn(cur)
            conn.commit()
            return value
        finally:
            cur.close()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def run_cycle(db_factory=None, batch_fn=None):
    if not _LOCK.acquire(blocking=False):
        return {"status": "already_running"}
    try:
        if db_factory is None:
            from bot_core import get_db as db_factory
        now = utc_now()
        samples = []
        try:
            plan = _with_db(db_factory, lambda c: plan_cycle(c, now))
        except Exception as exc:
            print("[background-plan]",type(exc).__name__,flush=True)
            plan = (_queries(now),1)
        from omega_scanner import state, record
        try:
            book = _with_db(db_factory,state)
        except Exception:
            book = {}
        telemetry={"date_429":0,"date_failures":0,"details_received":0,"details_rejected":0}
        found, requests, failures, deferred = discover(now,samples=samples,plan=plan,cursor_book=book.setdefault("cursors",{}),telemetry=telemetry)
        successful = requests-failures
        def new_count(cur):
            cur.execute("SELECT count(*) FROM items WHERE id=ANY(%s) AND asset_type_id=92",(list(found),))
            return len(found)-cur.fetchone()[0]
        new_assets = _with_db(db_factory,new_count) if found else 0
        snapshots = _with_db(db_factory, lambda c: store_rows(c, found.values()))
        try:
            visibility = _with_db(db_factory, lambda c: store_visibility(c, samples, deferred)) if samples else 0
        except Exception as exc:
            print("[background-visibility] failed", type(exc).__name__, flush=True)
            visibility = 0
            failures += 1
        fallback_deadline = time.monotonic() + 90
        refreshed, dates, date_requests, refresh_failures = 0, 0, 0, 0
        verified=[]
        target=refresh_budget(book.get("metrics",{}))
        if not shared_circuit_open("catalog_details"):
            ids = _with_db(db_factory,lambda cur:due_ids(cur,target))
            if ids:
                if batch_fn is None:
                    from roblox_batch_client import fetch_many_items_sync as batch_fn
                items, _failed = batch_fn(ids, max_batch=30, rate_per_min=30,
                                          max_concurrency=1)
                telemetry.update(batch_outcomes(_failed))
                telemetry["details_received"]=len(items or {})
                if telemetry["batch_circuit"] or telemetry["batch_rate_limited"]:
                    deferred=True
                rows = []
                favorite_fallback_requests = 0
                favorite_fallback_failures = 0
                for iid, detail in (items or {}).items():
                    try:
                        item_id = int(iid)
                    except (TypeError, ValueError):
                        continue
                    if item_id not in ids or not isinstance(detail, dict):
                        continue
                    normalized_detail = dict(detail, id=item_id)
                    observed_favs = normalized_detail.get(
                        "favorite_count", normalized_detail.get("favoriteCount"))
                    if (observed_favs is None and favorite_fallback_requests < 12
                            and time.monotonic() < fallback_deadline
                            and not shared_circuit_open("catalog_details")):
                        favorite_fallback_requests += 1
                        observed_favs = _fetch_favorite_count(item_id)
                        if observed_favs is None:
                            favorite_fallback_failures += 1
                        else:
                            normalized_detail["favorite_count"] = observed_favs
                    row = _normalize(normalized_detail, utc_now())
                    if row is not None:
                        rows.append(row)
                telemetry["details_rejected"]=len(items or {})-len(rows)
                snapshots += _with_db(db_factory, lambda c: store_rows(c, rows))
                refreshed = sum(r.get("favorite_count") is not None for r in rows)
                refresh_failures = len(ids) - refreshed
        if not shared_circuit_open("catalog_details"):
            missing = _with_db(db_factory, lambda c: missing_dates(c, now))
            for iid in missing:
                if shared_circuit_open("catalog_details"):
                    break
                date_requests += 1
                try:
                    response = safe_get("catalog_details", DETAILS_URL.format(iid), timeout=10)
                    if response.status_code==429:
                        telemetry["date_429"]+=1
                    if response.status_code in (0, 429):
                        deferred=True
                        break
                    if response.status_code != 200:
                        continue
                    body = response.json() or {}
                    if not isinstance(body, dict):
                        continue
                    created = ensure_utc(body.get("Created"))
                    if str(body.get("AssetTypeId")) == "92" and created and created <= utc_now():
                        verified.append((created, iid))
                except Exception:
                    continue
            if verified:
                def update(cur):
                    for row in verified:
                        cur.execute("UPDATE items SET created_at=%s WHERE id=%s "
                                    "AND asset_type_id=92 AND created_at IS NULL", row)
                    return len(verified)
                dates = _with_db(db_factory, update)
        telemetry["date_failures"]=date_requests-len(verified)
        result = {**telemetry,"refresh_budget":target,"new_assets":new_assets,"successful_pages":successful,
                "unique_per_page":round(len(found)/successful,2) if successful else None,
                "status": "partial" if deferred or failures or refresh_failures or telemetry["date_failures"] or shared_circuit_open("catalog_details") else "ok",
                "page_budget": plan[1], "visibility_panels": visibility, "search_requests": requests, "search_failures": failures,
                "discovered": len(found), "refreshed": refreshed,
                "refresh_failures": refresh_failures,
                "favorite_fallback_requests": locals().get("favorite_fallback_requests", 0),
                "favorite_fallback_failures": locals().get("favorite_fallback_failures", 0),
                "new_daily_snapshots": snapshots, "dates_filled": dates,
                "date_requests": date_requests,
                "deferred": deferred or shared_circuit_open("catalog_details")}
        try:
            _with_db(db_factory,lambda c:record(c,book,result,now))
        except Exception as exc:
            print("[background-cycle] metrics unavailable",type(exc).__name__,flush=True)
            result["status"]="metrics_unavailable"
        try:
            from background_feedback import checkpoints
            result["checkpoints"] = _with_db(db_factory,checkpoints)
        except Exception as exc:
            print("[background-cycle] checkpoint unavailable",type(exc).__name__,flush=True)
        return result
    finally:
        _LOCK.release()


if __name__ == "__main__":
    print(run_cycle(), flush=True)


def save_analysis_pages(searches, factory):
    """Persist only first pages actually received on this invocation."""
    panels, rows = [], {}
    for result in searches:
        first = result.get("_first_page")
        if not first:
            continue
        term, iso, size, raw_hits = first
        stamp = ensure_utc(iso)
        if not stamp or not term or len(term)>160:
            continue
        hits = []
        for pos,raw in raw_hits:
            row = _normalize(raw,stamp)
            if row:
                rows[row["id"]] = row
                hits.append((pos,row))
        panels.append((" ".join(term.casefold().split()),stamp,size,hits))
    if not panels:
        return 0
    def save(cur):
        store_rows(cur,rows.values())
        return store_visibility(cur,panels,source="background_analysis")
    return _with_db(factory,save)
