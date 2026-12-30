"""Read-only AssetType 92 inventory and resumable public Marketplace search."""
import gzip
import io
import json
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from statistics import median

from requests import RequestException

from execution_policy import check_cancelled
from live_market import SEARCH_URL
from safe_roblox import get as safe_get

ASSET_TYPE = 92
PAGES_PER_INVOCATION = 8
_SCAN_TIME_SECONDS = 18
_PAGE_SIZE = 30
_FINISHED_CACHE_SECONDS = 300
_ACTIVE_CACHE_SECONDS = 3600
_QUEUE_SIZE = 12
_scans = OrderedDict()
_scan_lock = threading.Lock()


@dataclass
class _Scan:
    cursor: str | None = None
    cursors: set = field(default_factory=set)
    items: dict = field(default_factory=dict)
    positions: dict = field(default_factory=dict)
    first_page: tuple | None = None
    pages: int = 0
    rows_seen: int = 0
    status: str = "partial"
    error: str | None = None
    retry_at: float = 0.0
    touched: float = 0.0
    observed_at: str | None = None


def _serial(data):
    return json.dumps(data, ensure_ascii=False, default=str)


def make_export(name, metadata, rows):
    """JSON Lines preserves nulls and raw Marketplace fields verbatim."""
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as archive:
        archive.write((_serial({"scan": metadata}) + "\n").encode("utf-8"))
        for row in rows:
            check_cancelled()
            archive.write((_serial(row) + "\n").encode("utf-8"))
    output.seek(0)
    return name, output


def _asset_id(raw):
    if not isinstance(raw, dict):
        return None
    if raw.get("itemType") and str(raw["itemType"]).casefold() != "asset":
        return None
    if str(raw.get("assetType", raw.get("assetTypeId"))) != str(ASSET_TYPE):
        return None
    value = raw.get("id")
    try:
        if not isinstance(value, (int, str)) or isinstance(value, bool):
            return None
        asset_id = int(value)
    except ValueError:
        return None
    return asset_id if 0 < asset_id < 2**63 else None


def _result(keyword, state, pages_fetched, now):
    return {
        "_first_page": state.first_page if pages_fetched and state.pages==pages_fetched else None,
        "query": keyword, "status": state.status, "pages": state.pages,
        "new_pages": pages_fetched, "rows_seen": state.rows_seen,
        "observed_at": state.observed_at, "error": state.error,
        "retry_in_seconds": max(0, round(state.retry_at - now)),
        "rows": list(state.items.values()), "positions": dict(state.positions),
    }


def scan_marketplace(keyword, page_budget=PAGES_PER_INVOCATION, *, literal=False):
    """Advance one query without skipping a page after a deferred request."""
    keyword = keyword.strip()
    search = keyword if literal or re.search(r"\bbackgrounds?\b",keyword,re.I) else f"{keyword} background"
    key = ("=" if literal else "")+keyword.casefold()
    if not _scan_lock.acquire(blocking=False):
        return _result(keyword, _Scan(status="busy"), 0, time.monotonic())
    try:
        now = time.monotonic()
        state = _scans.pop(key, None)
        terminal = ("complete", "cursor_rejected", "cursor_loop")
        if state is None or (
            state.status in terminal and now - state.touched >= _FINISHED_CACHE_SECONDS
        ) or now >= max(state.touched + _ACTIVE_CACHE_SECONDS, state.retry_at + 60):
            state = _Scan(touched=now)
        _scans[key] = state
        while len(_scans) > _QUEUE_SIZE:
            _scans.popitem(last=False)
        if state.status in terminal or now < state.retry_at:
            return dict(_result(keyword, state, 0, now),effective_query=search)

        start_pages = state.pages
        state.status, state.error = "partial", None

        deadline = time.monotonic() + _SCAN_TIME_SECONDS
        for _ in range(page_budget):
            check_cancelled()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            params = {"Keyword": search, "Limit": _PAGE_SIZE, "SortType": "Relevance"}
            if state.cursor:
                params["Cursor"] = state.cursor
            try:
                response = safe_get("catalog_search", SEARCH_URL, params=params,
                                    timeout=min(8, remaining))
            except RequestException as exc:
                state.status, state.error = "unavailable", type(exc).__name__
                break
            code = response.status_code
            if code != 200:
                state.error = f"HTTP {code}" if code else (response.error or "Request deferred")
                if code == 429 or (code == 0 and getattr(response, "deferred", False)):
                    state.status = "rate_limited"
                    delay = getattr(response, "retry_after", None)
                    state.retry_at = time.monotonic() + (30 if delay is None else max(1, delay))
                elif code == 400 and state.cursor:
                    state.status = "cursor_rejected"
                else:
                    state.status = "unavailable"
                break
            try:
                body = response.json()
            except ValueError:
                body = None
            if not isinstance(body, dict) or not isinstance(body.get("data"), list):
                state.status, state.error = "unavailable", "Invalid catalog response"
                break
            cursor = body.get("nextPageCursor")
            if cursor is not None and not isinstance(cursor, str):
                state.status, state.error = "unavailable", "Invalid catalog cursor"
                break
            page = body["data"]
            state.rows_seen += len(page)
            state.pages += 1
            state.observed_at = datetime.now(timezone.utc).isoformat()
            if state.pages==1:
                state.first_page = (search, state.observed_at, len(page),
                                    [(i,raw) for i,raw in enumerate(page,1) if _asset_id(raw)])
            for pos, raw in enumerate(page, state.rows_seen-len(page)+1):
                asset_id = _asset_id(raw)
                if asset_id is not None:
                    state.positions.setdefault(asset_id, (pos, state.observed_at))
                    state.items[asset_id] = raw
            if not cursor:
                state.status = "complete"
                break
            if cursor in state.cursors:
                state.status = "cursor_loop"
                break
            state.cursors.add(cursor)
            state.cursor = cursor
        state.touched = time.monotonic()
        return dict(_result(keyword, state, state.pages - start_pages, state.touched),effective_query=search)
    finally:
        _scan_lock.release()


def check_background_title(title):
    """Validate a Chain candidate against verified, resumable AssetType 92 results."""
    search = scan_marketplace(title, page_budget=2)
    rows = search["rows"]
    draft = title.strip().casefold()
    exact = sum(isinstance(row.get("name"), str) and row["name"].strip().casefold() == draft
                for row in rows)
    return {
        "ok": bool(search["pages"]), "results": len(rows),
        "rows_seen": search["rows_seen"], "pages": search["pages"], "exact": exact,
        "partial": search["status"] != "complete",
        "error": search["error"], "search_status": search["status"],
    }


_STOP = {"avatar", "background", "backgrounds", "roblox", "the", "with", "and"}


def _terms(query):
    return [word for word in dict.fromkeys(re.findall(r"[^\W_]+", query.casefold()))
            if word not in _STOP]


def scan_database(keywords, db_factory=None):
    """Scan every matching row using one read-only snapshot of the stored catalog."""
    if db_factory is None:
        from bot_core import get_research_db as db_factory

    conditions, params = [], []
    for keyword in keywords:
        tokens = _terms(keyword)
        if not tokens:
            conditions, params = [], []
            break
        conditions.append("(LOWER(concat_ws(' ', i.name, i.description)) LIKE ALL(%s))")
        params.append([f"%{word}%" for word in tokens])
    where = " AND (" + " OR ".join(conditions) + ")" if conditions else ""

    conn = db_factory()
    try:
        conn.set_session(readonly=True, isolation_level="REPEATABLE READ")
        with conn.cursor() as cur:
            cur.execute("SELECT count(*), max(fetched_at) FROM items WHERE asset_type_id = 92")
            total, refreshed = cur.fetchone()
        with conn.cursor(name="background_inventory") as cur:
            cur.execute("""
                SELECT i.id AS asset_id, i.name, i.description, i.asset_type_id,
                       i.creator_id, i.creator_type, i.creator_name, i.creator_verified,
                       i.price, i.favorite_count, i.favorite_status,
                       i.created_at, i.updated_at, i.fetched_at, i.total_sales AS stored_total_sales,
                       first_obs.snapshot_at AS first_observation_14d,
                       last_obs.snapshot_at AS last_observation_14d,
                       CASE WHEN last_obs.snapshot_at > first_obs.snapshot_at
                            THEN last_obs.favorite_count - first_obs.favorite_count
                       END AS favorite_change_14d
                FROM items AS i
                LEFT JOIN LATERAL (
                    SELECT snapshot_at, favorite_count FROM item_history
                    WHERE item_id = i.id AND favorite_count >= 0
                      AND snapshot_at BETWEEN NOW() - INTERVAL '14 days' AND NOW()
                    ORDER BY snapshot_at ASC LIMIT 1
                ) AS first_obs ON TRUE
                LEFT JOIN LATERAL (
                    SELECT snapshot_at, favorite_count FROM item_history
                    WHERE item_id = i.id AND favorite_count >= 0
                      AND snapshot_at BETWEEN NOW() - INTERVAL '14 days' AND NOW()
                    ORDER BY snapshot_at DESC LIMIT 1
                ) AS last_obs ON TRUE
                WHERE i.asset_type_id = 92
            """ + where + " ORDER BY i.id", params)
            rows = []
            while True:
                check_cancelled()
                batch = cur.fetchmany(500)
                if not batch:
                    break
                columns = [field.name for field in cur.description]
                rows.extend(dict(zip(columns, row)) for row in batch)
        return {"status": "complete", "total": total, "latest_refresh": refreshed, "rows": rows}
    finally:
        conn.close()


_LIVE_STATUS = {
    "complete": "Roblox returned its last page for this search",
    "partial": "more pages available. Repeat the same search to continue",
    "rate_limited": "Roblox paused the scan",
    "cursor_loop": "Roblox repeated a page cursor",
    "cursor_rejected": "Roblox rejected the saved cursor",
    "unavailable": "request failed. Repeat the same search to retry",
    "busy": "another Marketplace scan is running",
}


def _known_median(label, values):
    values = [value for value in values if type(value) is int and value >= 0]
    if not values:
        return None
    return f"{label} median {median(values):,g} ({len(values):,} known)"


def competitor_evidence(queries, database, searches, *, identity=None):
    """Use the same observed assets for the naming review and the chat report."""
    from background_intelligence import verified_background_competitors

    rows, sources = {}, {}
    for row in database.get("rows", []):
        asset_id = row["asset_id"]
        sources[asset_id] = "stored"
        rows[asset_id] = {
            "name": row.get("name"), "asset_id": asset_id, "asset_type_id": ASSET_TYPE,
            "creator": row.get("creator_name"), "price": row.get("price"),
            "creator_id": row.get("creator_id"), "creator_type": row.get("creator_type"),
            "favorites": (row.get("favorite_count")
                          if row.get("favorite_status") not in {"missing", "ambiguous_zero"}
                          else None),
        }
    for search in searches:
        for row in search["rows"]:
            asset_id = int(row["id"])
            sources[asset_id] = "live scan"
            rows[asset_id] = {
                "name": row.get("name"), "asset_id": asset_id, "asset_type_id": ASSET_TYPE,
                "creator": row.get("creatorName"), "price": row.get("price"),
                "creator_id": row.get("creatorTargetId", row.get("creatorId")),
                "creator_type": row.get("creatorType"),
                "favorites": row.get("favoriteCount"),
            }

    primary_terms = set(_terms(queries[0])) if queries else set()
    search_terms = {word for query in queries for word in _terms(query)}

    def relevance(row):
        terms = set(_terms(row["name"]))
        favorites = row["favorites"] if type(row["favorites"]) is int else -1
        return (-len(primary_terms & terms), -len(search_terms & terms),
                -favorites, row["asset_id"])

    candidates = sorted(
        (row for row in rows.values() if isinstance(row["name"], str) and row["name"].strip()),
        key=relevance,
    )
    if identity:
        from omega_identity import classify
        for row in candidates:
            row["level"] = classify(identity,row["name"])
        candidates.sort(key=lambda r:r["level"])
    checks = []
    for search in searches:
        pages = search["pages"]
        checks.append({
            "query": search.get("effective_query",search["query"]), "positions": search.get("positions", {}),
            "status": "ok" if pages else "unavailable",
            "sampled_results": search["rows_seen"],
            "asset_type_92_matches": len(search["rows"]),
            "pages": pages,
            "cached": not search.get("new_pages"),
            "observed_at": search.get("observed_at"),
            "partial_error": (search.get("error") or _LIVE_STATUS[search["status"]]
                              if search["status"] != "complete" and pages else None),
            "error": search.get("error") or _LIVE_STATUS[search["status"]],
            "retry_in_seconds": search.get("retry_in_seconds", 0),
        })
    evidence = {"observed_names": [r["name"] for r in candidates], "ok": bool(candidates), "background_sample": candidates,
                "sources": sources, "search_checks": checks}
    evidence["background_sample"] = verified_background_competitors(evidence, limit=30)
    if identity:
        from collections import Counter
        evidence["tiers"] = Counter(r["level"] for r in candidates)
        for row in evidence["background_sample"]:
            row["level"] = rows[row["asset_id"]]["level"]
    return evidence, {str(row.get("name") or "").strip().casefold() for row in candidates}


def format_recommendation(review, observed_names, draft="", *, searches=()):
    """Present the decision and the evidence readers can use in Discord."""
    from discord.utils import escape_markdown

    from background_review import format_multi_pass_review

    lines = [format_multi_pass_review(review)]
    if review.get("status") == "ok" and review["winner"].casefold().strip() in observed_names:
        lines.append("• An exact recommended title already appears in the observed listings.")
    if draft:
        draft_key = draft.casefold().strip()
        dedicated = next((search for search in searches
                          if search["query"].casefold().strip() == draft_key), None)
        if draft_key in observed_names:
            text = "An exact title appeared in the observed listings."
        elif not dedicated or not dedicated["pages"]:
            text = "The live draft search returned no pages. Exact match unverified."
        elif dedicated["status"] != "complete":
            text = "No exact match on the pages returned for the draft. Search is incomplete."
        else:
            text = "No exact match appeared in the returned draft search."
        lines.append(f"• **Your draft** · {escape_markdown(draft)} · {text}")
    return "\n".join(lines)


def build_report(queries, database, searches, *, include_exports=True, scene_search=False,
                 include_search_details=True):
    """Keep summary and export metadata explicit about the two scopes."""
    database_rows = database.get("rows", [])
    live = {int(row["id"]): row for search in searches for row in search["rows"]}
    stored_ids = {int(row["asset_id"]) for row in database_rows}
    lines = ["## Roblox Avatar Background scan · AssetType 92"]
    exports = []
    if database["status"] == "complete":
        matches = len(database_rows)
        record = "record" if matches == 1 else "records"
        lines.append(f"**Database** · {matches:,} matching {record} of "
                     f"{database['total']:,} stored backgrounds")
        observed = [
            delta for row in database_rows
            if type(delta := row.get("favorite_change_14d")) is int
        ]
        if observed:
            gaining = sum(delta > 0 for delta in observed)
            lines.append(f"• {gaining:,} of {len(observed):,} listings with repeat observations "
                         "inside the last 14 days gained favorites. Durations vary.")
        if database["latest_refresh"]:
            lines.append(f"• Latest catalog refresh · {database['latest_refresh']:%Y-%m-%d %H:%M UTC}")
        if include_exports:
            metadata = {key: value for key, value in database.items() if key != "rows"}
            exports.append(make_export("background-database.jsonl.gz",
                                       {**metadata, "queries": queries, "matched": matches},
                                       database_rows))
    else:
        lines.append("**Database** · unavailable")

    scope = "returned before scene filtering" if scene_search else "observed"
    lines.append(f"**Live Marketplace** · {len(live):,} unique backgrounds {scope}")
    if not scene_search:
        medians = [
            _known_median("Price in Robux", (row.get("price") for row in live.values())),
            _known_median("Favorites", (row.get("favoriteCount") for row in live.values())),
        ]
        if any(medians):
            lines.append("• " + " · ".join(value for value in medians if value))
    for search in searches if include_search_details else ():
        description = _LIVE_STATUS[search["status"]]
        if search["status"] == "rate_limited":
            description += (". The next page is saved for retry" if search["pages"]
                            else " before this search returned its first page")
        lines.append(f"• {search['query']} · {search['pages']} page(s), "
                     f"{search['rows_seen']:,} catalog results inspected, "
                     f"{len(search['rows']):,} backgrounds · {description}")
        if search["observed_at"] and not search.get("new_pages"):
            lines.append("  Last saved observation · " + search["observed_at"])
        if search["retry_in_seconds"]:
            lines.append(f"  Retry in about {search['retry_in_seconds']} seconds.")
        if search["error"]:
            lines.append("  " + search["error"])
    if database["status"] == "complete" and live:
        lines.append(f"• {len(stored_ids & live.keys()):,} live IDs also match the database scan.")
    if include_exports and any(search["pages"] for search in searches):
        coverage = [{**{key: value for key, value in search.items() if key not in ("rows","_first_page")},
                     "matched": len(search["rows"])} for search in searches]
        exports.append(make_export("background-marketplace.jsonl.gz",
                                   {"searches": coverage, "unique_backgrounds": len(live)},
                                   live.values()))
    lines.append("_Live counts and favorites reflect the pages Roblox returned._")
    return "\n".join(lines), exports
