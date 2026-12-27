"""Exercise complete exports, Roblox pagination and end-to-end command routing."""
import asyncio
import gzip
import json
from types import SimpleNamespace
from unittest.mock import patch

import discord
from discord.ext import commands

import background_catalog_scan as scan
import commands_ai


def live_result(query, rows=(), status="complete"):
    return {
        "query": query, "status": status, "pages": 1, "rows_seen": len(rows),
        "rows": list(rows), "error": None, "new_pages": 1,
        "observed_at": "2026-12-10T20:00:00+00:00", "retry_in_seconds": 0,
    }


def _row(asset_id, asset_type=92, **fields):
    return {"id": asset_id, "assetType": asset_type, "name": f"City {asset_id}", **fields}


def _response(rows=(), cursor=None, status=200, retry_after=None):
    return SimpleNamespace(
        status_code=status, retry_after=retry_after, error=None,
        json=lambda: {"data": list(rows), "nextPageCursor": cursor})


def test_marketplace_resumes_after_rate_limit_and_deduplicates():
    live_page = _response([_row(1, price=None), _row(2, 8), _row(3, itemType="Bundle")], "page2")
    next_page = _response([_row(1, price=100), _row(5)])
    with patch.dict(scan._scans, clear=True), \
         patch.object(scan, "safe_get",
                      side_effect=[live_page, _response(status=429, retry_after=10), next_page]) as api, \
         patch.object(scan.time, "monotonic", return_value=100) as clock:
        partial = scan.scan_marketplace("city")
        assert partial["pages"] == 1
        assert partial["status"] == "rate_limited" and partial["retry_in_seconds"] == 10
        assert [row["id"] for row in partial["rows"]] == [1]
        still_waiting = scan.scan_marketplace("city")
        assert still_waiting["rows"] == partial["rows"] and api.call_count == 2
        clock.return_value = 111
        done = scan.scan_marketplace("city")
        assert done["status"] == "complete" and done["pages"] == 2
        assert done["rows_seen"] == 5 and [row["id"] for row in done["rows"]] == [1, 5]
        assert api.call_args.kwargs["params"]["Cursor"] == "page2"
        assert api.call_args.kwargs["params"]["Keyword"] == "city background"
        assert scan.scan_marketplace("CITY")["new_pages"] == 0 and api.call_count == 3


def test_marketplace_continues_after_page_budget_and_rejects_cursor_loop():
    with patch.dict(scan._scans, clear=True), patch.object(
        scan, "safe_get", side_effect=[_response([_row(1)], "c1"), _response([_row(2)], "c1")]
    ) as api:
        partial = scan.scan_marketplace("city", page_budget=1)
        assert partial["status"] == "partial" and partial["pages"] == 1
        looping = scan.scan_marketplace("city", page_budget=1)
        assert looping["status"] == "cursor_loop" and looping["pages"] == 2
        assert api.call_args.kwargs["params"]["Cursor"] == "c1"
        assert [row["id"] for row in looping["rows"]] == [1, 2]


def test_both_exports_preserve_every_record_and_null_fields():
    rows = [{"asset_id": asset_id, "favorite_count": None} for asset_id in range(1, 202)]
    db = {"status": "complete", "total": 201, "latest_refresh": None, "rows": rows}
    report, files = scan.build_report(["city"], db, [
        live_result("city", [_row(101, price=None), _row(1000, favoriteCount=0)], "partial")
    ])
    assert "201 matching records of 201" in report
    assert "1 live IDs also match" in report
    assert "more pages available" in report
    exports = {name: [json.loads(line) for line in gzip.decompress(file.getvalue()).splitlines()]
               for name, file in files}
    assert exports["background-database.jsonl.gz"][1:] == rows
    assert exports["background-marketplace.jsonl.gz"][1]["price"] is None
    assert exports["background-marketplace.jsonl.gz"][2]["favoriteCount"] == 0


def test_discord_background_analyze_returns_titles_and_comparables_in_chat():
    bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
    commands_ai.register_ai_commands(bot)
    messages, files = [], []

    async def send(message=None, *, file=None):
        if message:
            messages.append(message)
        if file:
            files.append(file.filename)
            file.close()

    ctx = SimpleNamespace(message=SimpleNamespace(attachments=[]), send=send)
    db = {"status": "complete", "total": 1, "latest_refresh": None,
          "rows": [{"asset_id": 1, "name": "Retro Arcade Background"}]}
    row = {"id": 1, "assetType": 92, "name": "Retro Arcade Background",
           "favoriteCount": 0, "price": 200}
    def partial_search(query):
        result = live_result(query, [row], status="rate_limited")
        result.update(error="HTTP 429", retry_in_seconds=30)
        return result

    with patch.object(scan, "scan_database", return_value=db) as database, \
         patch.object(scan, "scan_marketplace", side_effect=partial_search) as live, \
         patch("background_opportunities.lookup_background_opportunities",
               return_value={"status": "unavailable"}), \
         patch("category_creator_learning.lookup_creator_learning",
               return_value={"status": "unavailable"}), \
         patch.object(commands_ai, "is_available", return_value=False), \
         patch.object(commands_ai, "analyze_image_for_ugc") as image:
        asyncio.run(bot.get_command("background_analyze").callback(
            ctx, notes="neon arcade with pixel hearts"))
        assert not files
        rendered = "\n".join(messages)
        assert rendered.count("Search-focused title recommendation") == 1
        assert "Arcade" in rendered and "Searchable listing description" in rendered
        assert "Retro Arcade Background" in rendered and "0 favorites" in rendered
        assert "<https://www.roblox.com/catalog/1> · live scan" in rendered
        assert "thumbnail" not in rendered.lower() and "pixel comparison" not in rendered.lower()
        assert "Retry in about 30 seconds" in rendered
        assert "1 matching record of 1" in rendered
        asyncio.run(bot.get_command("background_analyze").callback(ctx, notes="all"))
        asyncio.run(bot.get_command("background_analyze").callback(ctx, notes="neon arcade --export"))
    assert [call.args[0] for call in database.call_args_list] == [
        ["neon arcade with pixel hearts"], ["background"], ["neon arcade"],
    ]
    assert [call.args[0] for call in live.call_args_list] == [
        "neon arcade with pixel hearts", "background", "neon arcade",
    ]
    assert files == ["background-database.jsonl.gz", "background-marketplace.jsonl.gz"] * 2
    image.assert_not_called()


def test_portal_scan_keeps_chamber_identity_when_live_draft_is_unchecked():
    bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
    commands_ai.register_ai_commands(bot)
    messages = []

    async def send(message):
        messages.append(message)

    ctx = SimpleNamespace(message=SimpleNamespace(attachments=[]), send=send)
    scene = "Portal Test Chamber 00"
    draft = "Chamber Zero Background"
    db = {"status": "complete", "total": 3012, "latest_refresh": None, "rows": []}
    related = "Resonance Cascade Test Chamber Background"
    unrelated = [
        "Rick and Morty Green Portal Background",
        "Coraline Spiral Portal Background",
        "Test Silent Dark Christmas Night Background",
    ]
    page = [{"id": n, "assetType": 92, "name": name, "favoriteCount": n * 20}
            for n, name in enumerate([related, *unrelated], 1)]

    def search(query, *, page_budget):
        assert page_budget == 1
        if query == scene:
            result = live_result(query, page, status="rate_limited")
            result.update(error="HTTP 429", retry_in_seconds=30)
            return result
        assert query == draft
        result = live_result(query, status="rate_limited")
        result.update(pages=0, new_pages=0, observed_at=None,
                      error="circuit open", retry_in_seconds=30)
        return result

    market = {
        "status": "ok", "rows_scanned": 2,
        "angles": [{"phrase": "test chamber", "sample_matches": 1,
                    "recent_30d": 1, "measured_positive": 1, "measured_items": 1,
                    "sample_status": "active_favorite_sample"}],
    }
    creators = {
        "status": "observed", "sample_items": 208, "eligible_creators": 6,
        "confidence": "moderate", "leaders": [], "patterns": [],
        "measured_positive": 41, "measured_items": 62,
    }

    def text_model(prompt, **kwargs):
        if "FIRST TITLE:" in prompt:
            assert '"sample_matches": 1' in prompt
            return {
                "winner": "Test Chamber 00 Background",
                "alternatives": ["Chamber Zero Background"],
                "why_winner": "It matches the allowable title set for this catalog item.",
                "description": "This catalog item is listed under the provided name Test Chamber 00 Background. The view presents the creator-specified scene details without independent visual verification.",
            }
        return {"titles": ["Portal Background", "Portal Test Chamber Background"]}

    with patch.object(scan, "scan_database", return_value=db), \
         patch("background_opportunities.lookup_background_opportunities", return_value=market), \
         patch("category_creator_learning.lookup_creator_learning", return_value=creators), \
         patch.object(scan, "scan_marketplace", side_effect=search), \
         patch.object(commands_ai, "is_available", return_value=True), \
         patch("gemini_brain._generate", side_effect=text_model):
        asyncio.run(bot.get_command("background_analyze").callback(
            ctx, notes=f"{scene} | title: {draft}"))

    rendered = "\n".join(messages)
    assert "**Test Chamber 00 Background**" in rendered, rendered
    assert "**Portal Background**" not in rendered
    assert related in rendered
    assert all(name not in rendered for name in unrelated)
    assert "4 unique backgrounds returned before scene filtering" in rendered
    assert "Favorites median" not in rendered
    assert "The live draft search returned no pages. Exact match unverified." in rendered
    assert "Chamber Zero Background: unavailable (circuit open)" in rendered
    for section in (
        "ROBLOX BACKGROUND SEARCH INTELLIGENCE", "Search-focused title recommendation",
        "Live AssetType 92 marketplace checks", "Same-category competitor titles",
        "Searchable listing description", "Image evidence check",
        "BACKGROUND OPPORTUNITY RESEARCH", "CATEGORY CREATOR PATTERN STUDY",
        "Roblox Avatar Background scan",
    ):
        assert section in rendered, section
    assert "Matching stored phrase: test chamber (1 sampled titles; 1 with measured favorite growth)" in rendered
    assert "208 sampled category items · 6 repeat creators" in rendered
    assert "Measured 30d favorite growth: 41 positive / 62" in rendered
    assert "Alternate 1: Chamber Zero Background" in rendered
    assert "catalog item" not in rendered
    assert "provided name" not in rendered
    assert "Portal Test Chamber 00." in rendered


def test_draft_match_absence_requires_dedicated_search_pages():
    draft = "Chamber Zero Background"
    report = scan.format_recommendation
    incomplete = live_result(draft, status="rate_limited")
    complete = live_result(draft)
    assert "Exact match unverified" in report({}, {"an unrelated title"}, draft)
    assert "Search is incomplete" in report({}, set(), draft, searches=[incomplete])
    assert "in the returned draft search" in report({}, set(), draft, searches=[complete])
    assert "An exact title appeared" in report({}, {draft.casefold()}, draft)


if __name__ == "__main__":
    test_marketplace_resumes_after_rate_limit_and_deduplicates()
    test_marketplace_continues_after_page_budget_and_rejects_cursor_loop()
    test_both_exports_preserve_every_record_and_null_fields()
    test_discord_background_analyze_returns_titles_and_comparables_in_chat()
    test_portal_scan_keeps_chamber_identity_when_live_draft_is_unchecked()
    test_draft_match_absence_requires_dedicated_search_pages()
    print("PASS database/Marketplace exports and resumable background scans")
