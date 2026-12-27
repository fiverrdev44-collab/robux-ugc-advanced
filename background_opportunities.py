"""Bounded AssetType 92 opportunity evidence for Avatar Background artwork.

Descriptive listing supply and *measured* favorites changes only. This module
does not estimate sales, search impressions, organic CTR or conversion.
Existing DB connection only; no extra Roblox HTTP calls or database writes.
"""
import re
from datetime import datetime, timedelta, timezone
from statistics import median

from background_intelligence import observations, scene_phrase, _short_text, _is_untrusted_instruction

_MAX_LISTINGS = 160
_MAX_HISTORY = 34 * _MAX_LISTINGS
_NOISE = {
    "a", "an", "and", "are", "at", "background", "avatar", "ugc", "roblox",
    "the", "with", "that", "this", "through", "behind", "inside", "against",
    "from", "into", "peeking", "looking", "under", "over", "scene", "photo",
    "image", "left", "right", "top", "bottom", "dark", "horror",
    "made", "source", "filmmaker", "photopea", "style", "render",
}


def _tokens(text):
    return [t for t in re.findall(r"[a-z0-9]+", str(text or "").lower())
            if len(t) >= 3 and t not in _NOISE]


def scene_angles(vision, notes="", max_angles=6):
    """Use the creator's identified scene plus observed features; never invent."""
    o = observations(vision)
    anchor = scene_phrase(vision, notes)
    # Prefer an explicit descriptive location pair (e.g., security office),
    # rather than a fragment such as "blue security" from creator notes.
    sources = [str(notes or "")[:320], o["search_description"],
               o["visual_summary"]]
    location = None
    for source in sources:
        if _is_untrusted_instruction(source):
            continue
        match = re.search(
            r"\b([a-z]{3,20}\s+(?:office|room|hallway|corridor|forest|"
            r"street|garden|beach|shrine|castle|station))\b",
            source.lower())
        if match:
            location = match.group(1)
            break
    seeds = [location] if location else []
    if anchor and anchor != location:
        seeds.append(anchor)
    for detail in o["distinctive_features"][:4]:
        if detail and not _is_untrusted_instruction(detail):
            words = _tokens(detail)
            if len(words) >= 2:
                seeds.append(" ".join(words[:2]))
    creator = str(notes or "")[:320].lower()
    # A franchise is a creator-identified search angle, not permission to use IP.
    if re.search(r"\bfnaf\b|five nights at freddy", creator) and (location or anchor):
        seeds.append("fnaf " + (location or anchor))
    if len(seeds) < 2 and o["search_description"]:
        words = _tokens(o["search_description"])
        if len(words) >= 2:
            seeds.append(" ".join(words[:2]))
    out, seen = [], set()
    for seed in seeds:
        phrase = " ".join(_tokens(_short_text(seed, 70))[:3])
        if len(phrase.split()) < 2 or phrase in seen:
            continue
        seen.add(phrase)
        out.append(phrase)
        if len(out) >= max(1, min(max_angles, 8)):
            break
    return out


def _date(value):
    if value is None or not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _history_gains(rows, now=None):
    """First/last valid observations >=12h apart; never lifetime favs/age."""
    groups = {}
    for raw in rows[:_MAX_HISTORY]:
        try:
            ident, favs, dt = int(raw[0]), int(raw[1]), _date(raw[2])
        except (IndexError, TypeError, ValueError):
            continue
        if dt is not None and favs >= 0 and (not now or dt <= now):
            groups.setdefault(ident, []).append((dt, favs))
    gains = {}
    for ident, pairs in groups.items():
        pairs.sort(key=lambda p: p[0])
        distinct = []
        for p in pairs:
            if not distinct or p[0] != distinct[-1][0]:
                distinct.append(p)
            else:
                distinct[-1] = p
        if len(distinct) < 2:
            continue
        days = (distinct[-1][0] - distinct[0][0]).total_seconds() / 86400
        if days < 0.5:
            continue
        end, total = distinct[-1]
        windows = {}
        rates = {}
        for length in (1, 3, 7, 14, 30):
            target = end - timedelta(days=length)
            start, base = min(distinct, key=lambda x: abs(x[0] - target))
            span = (end - start).total_seconds() / 86400
            if abs(span - length) <= min(.5, length / 4):
                windows[length] = total - base
                rates[length] = (span, total - base)
        acceleration = None
        if 7 in rates and 14 in rates:
            t, delta = rates[7]
            full, both = rates[14]
            acceleration = round(delta / t - (both - delta) / (full - t), 2)
        gains[ident] = {
            "through": end.isoformat(), "windows": windows,
            "stale": bool(now and now - end > timedelta(hours=48)),
            "week_rate_change": acceleration,
            "observations": len(distinct), "days": round(days, 2),
            "favorite_delta": distinct[-1][1] - distinct[0][1],
            "favorites_per_day": round((distinct[-1][1] - distinct[0][1]) / days, 2),
        }
    return gains


def _observed_number(value):
    return value if type(value) is int and value >= 0 else None


def analyze_stored_backgrounds(cur, vision, notes="", now=None):
    """Two bounded parameterized SELECTs, strictly AssetType 92.

    A zero match in this non-exhaustive sample is UNKNOWN, never a proven gap.
    """
    angles = scene_angles(vision, notes)
    if not angles:
        return {"status": "insufficient_scene", "angles": [], "rows_scanned": 0}
    query_tokens = []
    for angle in angles:
        for token in _tokens(angle):
            if token not in query_tokens:
                query_tokens.append(token)
    patterns = ["%" + t + "%" for t in query_tokens[:9]]
    cur.execute("""
        SELECT id, name,
               CASE WHEN favorite_status IN ('ambiguous_zero', 'missing')
                    THEN NULL ELSE favorite_count END,
               price, created_at, creator_type, creator_id, fetched_at
        FROM items
        WHERE asset_type_id = 92 AND LOWER(name) LIKE ANY(%s)
        ORDER BY (created_at >= NOW() - INTERVAL '30 days') DESC NULLS LAST,
                 favorite_count DESC NULLS LAST, id DESC
        LIMIT %s
    """, (patterns, _MAX_LISTINGS))
    raw_items = cur.fetchall() or []
    items = []
    for raw in raw_items:
        try:
            ident = int(raw[0])
        except (ValueError, TypeError, IndexError):
            continue
        name = _short_text(raw[1], 90)
        if not name or _is_untrusted_instruction(name):
            continue
        fav, price = _observed_number(raw[2]), _observed_number(raw[3])
        items.append({"id": ident, "name": name, "favorites": fav,
                      "price": price, "created": _date(raw[4]),
                      "creator": tuple(raw[5:7]) if len(raw)>6 and all(raw[5:7]) else None,
                      "fetched": _date(raw[7]) if len(raw)>7 else None,
                      "terms": set(_tokens(name))})
    history_rows = []
    # Only inspect known AssetType 92 IDs from the bounded first query.
    if items:
        cur.execute("""
            SELECT item_id, favorite_count, snapshot_at
            FROM (
                SELECT item_id, favorite_count, snapshot_at,
                       row_number() OVER (PARTITION BY item_id ORDER BY snapshot_at DESC, id DESC) AS rn
                FROM item_history
                WHERE item_id = ANY(%s) AND favorite_count >= 0
                  AND snapshot_at BETWEEN NOW() - INTERVAL '33 days' AND NOW()
            ) h WHERE rn <= 34
            ORDER BY item_id, snapshot_at
            LIMIT %s
        """, ([x["id"] for x in items], _MAX_HISTORY))
        history_rows = cur.fetchall() or []
    now = _date(now) or datetime.now(timezone.utc)
    changes = _history_gains(history_rows, now)
    results, related_ids = [], set()
    for phrase in angles:
        words = set(_tokens(phrase))
        matches = [it for it in items if words.issubset(it["terms"])]
        related_ids.update(it["id"] for it in matches)
        recent = sum(1 for it in matches if it["created"]
                     and now - timedelta(days=30) <= it["created"] <= now)
        gains = [changes[it["id"]]["favorite_delta"] for it in matches
                 if it["id"] in changes and not changes[it["id"]]["stale"]]
        creators = [i["creator"] for i in matches if i["creator"]]
        prices = sorted(i["price"] for i in matches if i["price"] is not None)
        fresh = [changes[i["id"]] for i in matches if i["id"] in changes
                 and not changes[i["id"]]["stale"]]
        weekly = [g["windows"][7] for g in fresh if 7 in g["windows"]]
        paired = [g["week_rate_change"] for g in fresh if g["week_rate_change"] is not None]
        movers = sum(1 for gain in gains if gain > 0)
        count = len(matches)
        known_favorites = [it["favorites"] for it in matches if it["favorites"] is not None]
        results.append({
            "phrase": phrase, "sample_matches": count,
            "price_range": (prices[0], median(prices), prices[-1]) if prices else None,
            "creator_counts": (len(set(creators)), len(creators)),
            "top_share": max((creators.count(c) for c in set(creators)), default=0) / max(1,len(creators)),
            "weekly_n": len(weekly), "median_week": median(weekly) if len(weekly)>=5 else None,
            "paired_n": len(paired), "acceleration": median(paired) if len(paired)>=5 else None,
            "recent_30d": recent, "measured_items": len(gains),
            "measured_positive": movers,
            "known_favorites": len(known_favorites),
            "median_favorites": round(median(known_favorites)) if known_favorites else None,
            "sample_status": (
                "no_match_not_proven_gap" if count == 0 else
                "busy_in_sample" if count >= 10 else
                "active_favorite_sample" if movers else
                "listed_no_measured_growth"),
        })
    def priority(it):
        g = changes.get(it["id"], {})
        return (g.get("stale", True), -g.get("windows", {}).get(7, float("-inf")))
    related = [
        {"asset_id": it["id"], "asset_type_id": 92, "name": it["name"],
         "favorites": it["favorites"], "price": it["price"],
         "measured": changes.get(it["id"])}
        for it in sorted(items, key=priority) if it["id"] in related_ids
    ][:5]
    return {
        "status": "ok", "family": "backgrounds", "asset_type_id": 92,
        "rows_scanned": len(items), "capped": len(raw_items) >= _MAX_LISTINGS,
        "history_capped": len(history_rows) >= _MAX_HISTORY,
        "angles": results, "related": related,
        "newest_fetch": max((i["fetched"].isoformat() for i in items if i["fetched"]), default=None),
        "scope": "bounded, incomplete stored titles; no sales/CTR verification",
    }


def visibility(cur, ids):
    """Compare successive nonempty, equal-depth relevance panels per query."""
    if not ids:
        return []
    cur.execute("""
        WITH panels AS (
          SELECT id, query_id, started_at, results_seen,
                 row_number() OVER (PARTITION BY query_id ORDER BY started_at DESC,id DESC) rn
          FROM search_runs WHERE source IN ('background_worker','background_analysis') AND status='completed'
            AND sort_type='Relevance' AND results_seen=30
            AND started_at BETWEEN now()-interval '14 days' AND now()
        )
        SELECT q.query, p.started_at, p.rn, o.item_id, o.position
        FROM panels p JOIN search_queries q ON q.id=p.query_id
        LEFT JOIN search_observations o ON o.run_id=p.id AND o.item_id=ANY(%s)
        WHERE p.rn<=2 ORDER BY p.started_at DESC,o.position
    """, (ids,))
    panels = {}
    for term, stamp, rn, iid, pos in cur.fetchall():
        entry = panels.setdefault(term, {})
        entry.setdefault(rn, (stamp, {}))[1][iid] = pos
    lines = []
    from background_market_worker import DISCOVERY
    discovery = panels.pop(DISCOVERY, {})
    for term, pair in panels.items():
        stamp, current = pair[1]
        previous = pair.get(2, (None, {}))[1]
        for iid, pos in current.items():
            if iid is None:
                continue
            change = (f"was #{previous[iid]}" if iid in previous else
                      "entered top 30" if previous else "no prior panel")
            lines.append(f"• [{iid}](https://www.roblox.com/catalog/{iid}) · {term} "
                         f"#{pos}/30 ({change}) · {stamp:%Y-%m-%d %H:%M %z}")
    if discovery:
        stamp, current = discovery[1]
        prior = discovery.get(2,(None,{}))[1]
        for iid,pos in current.items():
            if iid is not None:
                change = f" (was #{prior[iid]})" if iid in prior else ""
                lines.insert(0,f"• {iid} unfiltered catalog API #{pos}/30{change} · {stamp:%Y-%m-%d %H:%M %z}")
    for iid in ids:
        ranks = [mapping.get(iid) for pair in panels.values() for stamp,mapping in pair.values()]
        if any(ranks):
            hits = sum(1 for rank in ranks if rank and rank<=10)
            lines.append(f"• {iid} measured top-10 share {hits}/{len(ranks)} full pages "
                         f"across {len(panels)} monitored queries (latest two per query, 14d).")
    return lines[:10]


def lookup_background_opportunities(vision, notes="", db_factory=None):
    """Fail-soft wrapper for the existing bot Postgres connection."""
    if db_factory is None:
        from bot_core import get_db
        db_factory = get_db
    try:
        conn = db_factory()
        try:
            cur = conn.cursor()
            try:
                result = analyze_stored_backgrounds(cur, vision, notes)
                try:
                    result["visibility"] = visibility(cur, [x["asset_id"] for x in result.get("related", [])])
                except Exception as exc:
                    print("[background-visibility]", type(exc).__name__, flush=True)
                return result
            finally:
                cur.close()
        finally:
            conn.close()
    except Exception as exc:
        print("[background-opportunities] " + type(exc).__name__, flush=True)
        return {"status": "unavailable", "reason": type(exc).__name__,
                "rows_scanned": 0, "angles": []}


def format_opportunity_evidence(market, limit=5):
    """Discord-safe evidence block; no 'high CTR' or fake validation."""
    m = market if isinstance(market, dict) else {}
    status = m.get("status")
    lines = ["## 🔎 BACKGROUND OPPORTUNITY RESEARCH",
             "_Same-category AssetType 92 stored listings; descriptive research, "
             "not verified customer demand or organic CTR._"]
    if status != "ok":
        lines.append("• Stored background evidence " +
                     ("insufficient" if status == "insufficient_scene"
                      else "unavailable") + "; no gap asserted.")
        return "\n".join(lines)
    lines.append("• Scanned " + str(m.get("rows_scanned", 0)) +
                 " matching stored titles (bounded" +
                 (", capped" if m.get("capped") else "") + ").")
    if m.get("history_capped"):
        lines.append("• The snapshot sample reached its row limit; growth coverage is partial.")
    for x in m.get("angles", [])[:limit]:
        count = x["sample_matches"]
        if count == 0:
            verdict = "not found in sample; demand unknown"
        elif x["sample_status"] == "busy_in_sample":
            verdict = "many listed; look for visual differentiation"
        elif x["measured_positive"]:
            verdict = "measured favorite growth on " + str(x["measured_positive"]) + " items"
        else:
            verdict = "listed; repeat demand not established"
        lines.append("• " + x["phrase"] + ": " + str(count) +
                     " matching title(s), " + str(x["recent_30d"]) +
                     " recent; " + verdict)
    if m.get("visibility"):
        lines.append("**Observed API relevance positions** · paid and personalized placement unknown")
        lines.extend(m["visibility"])
    else:
        lines.append("• No comparable full-page positions available for these listings.")
    lines.append("• This is a LIMITED title sample, not a complete catalog "
                 "or sales dataset. Empty phrases are exploratory, not validated gaps.")
    lines.append("• Choose a visible, relatively distinct hook alongside a "
                 "recognizable scene anchor; validate the name and rights.")
    return "\n".join(lines)
