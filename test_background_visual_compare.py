"""Regression coverage for actual thumbnail pixels and the Discord review route."""
import asyncio
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from discord.ext import commands
import discord
from PIL import Image, ImageDraw

import background_visual_compare as visual
import commands_ai
import commands_advanced
from background_review import format_creator_review, parse_review_request
from chain import run_chain


def _scene(background):
    image = Image.new("RGB", (240, 135), background)
    ImageDraw.Draw(image).rectangle((152, 12, 170, 130), fill="#dedad1")
    return image


def _png(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _row(asset_id, asset_type=92):
    return {"asset_id": asset_id, "asset_type_id": asset_type,
            "name": f"City Background {asset_id}"}


def test_visual_ranking_uses_pixels_and_category():
    art = _scene("#7b5d45")
    distractor = _scene("#1b64b0")
    base = "https://tr.rbxcdn.com/"
    response = SimpleNamespace(status_code=200, json=lambda: {"data": [
        {"state": "Completed", "targetId": 1, "imageUrl": base + "one"},
        {"state": "Completed", "targetId": 2, "imageUrl": base + "two"},
        {"state": "Completed", "targetId": 3, "imageUrl": base + "hat"},
        {"state": "Pending", "targetId": 4, "imageUrl": base + "unready"},
    ]})
    with patch.object(visual, "safe_get", return_value=response) as metadata, \
         patch.object(visual, "_get_thumbnail", side_effect=[(distractor, False), (art, False)]) as download:
        result = visual.compare_thumbnails(_png(art),
                                           [_row(1), _row(2), _row(3, 8), _row(4), _row(2)])
    assert metadata.call_args.kwargs["params"]["assetIds"] == "1,2,4"
    assert download.call_count == 2
    assert [row["asset_id"] for row in result["rows"]] == [2, 1]
    assert result["compared"] == 2 and result["attempted"] == 3
    with Image.open(result["board"]) as board:
        assert board.size == (640, 408)


def test_thumbnail_fetch_is_bounded_and_fails_closed():
    with patch.object(visual.requests, "get") as get:
        for url in ("http://tr.rbxcdn.com/image", "https://rbxcdn.com.example.org/image",
                    "https://user@tr.rbxcdn.com/image", "https://tr.rbxcdn.com:8080/image"):
            assert visual._get_thumbnail(url, visual.monotonic() + 1) == (None, False)
        get.assert_not_called()
        response = get.return_value.__enter__.return_value
        response.status_code = 429
        assert visual._get_thumbnail("https://tr.rbxcdn.com/image", visual.monotonic() + 1) == (None, True)
        assert not get.call_args.kwargs["allow_redirects"]
        response.status_code = 200
        response.iter_content.return_value = [b"0" * (visual.MAX_THUMBNAIL_BYTES + 1)]
        assert visual._get_thumbnail("https://tr.rbxcdn.com/image", visual.monotonic() + 1) == (None, False)
    assert visual.compare_thumbnails(b"invalid image", [_row(1)])["status"] == "invalid_image"


def test_title_review_flags_collision_and_preserves_creator_wording():
    scene, title = parse_review_request("sunny cartoon house | title: Blue House Background")
    report = format_creator_review({}, scene, title, {
        "ok": True, "background_sample": [
            {**_row(1), "name": "Blue House Background", "favorites": 0, "favorites_known": False},
            {**_row(2, 8), "name": "Blue House Background"},
        ]
    }, {}, {})
    assert "**Your title** · Blue House Background" in report
    assert "Exact wording already appears" in report
    assert "0 favorites" not in report


def test_background_chain_routes_to_review_without_title_generation():
    bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
    commands_ai.register_ai_commands(bot)
    commands_advanced.register_advanced_commands(bot, get_db=None)
    messages = []
    async def send(message):
        messages.append(message)
    ctx = SimpleNamespace(message=SimpleNamespace(attachments=[]), send=send)
    with patch("gemini_brain._generate") as generate, \
         patch("gemini_brain.extract_keywords") as intent, \
         patch("convergence_live.verify_niche", return_value={"ok": False, "error": "HTTP 429"}) as lookup, \
         patch("background_opportunities.lookup_background_opportunities", return_value={}), \
         patch("category_creator_learning.lookup_creator_learning", return_value={}):
        asyncio.run(bot.get_command("chain").callback(
            ctx, args="backgrounds:cartoon house | title: Blue House Background"))
        assert run_chain("sunny cartoon house avatar background")["background_review"]
    generate.assert_not_called()
    intent.assert_not_called()
    assert [call.args[0] for call in lookup.call_args_list] == ["cartoon house", "Blue House Background"]
    assert "**Your title** · Blue House Background" in "\n".join(messages)
    assert "HTTP 429" in "\n".join(messages)


def test_discord_review_sends_the_comparison_board():
    class Attachment:
        async def read(self):
            return _png(_scene("#655941"))

    bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
    commands_ai.register_ai_commands(bot)
    messages, files = [], []
    async def send(message=None, *, file=None):
        if file:
            files.append(file)
        if message:
            messages.append(message)
    ctx = SimpleNamespace(message=SimpleNamespace(attachments=[Attachment()]), send=send)
    image = _scene("#655941")
    same = _row(92)
    result = {
        "status": "ok", "attempted": 1, "compared": 1, "rows": [same],
        "board": visual._comparison_board(image, [(0.0, image, same)]),
    }
    with patch.object(commands_ai, "is_available", return_value=False), \
         patch("convergence_live.verify_niche", return_value={
             "ok": True, "background_sample": [same, _row(8, 8)],
         }), \
         patch("background_opportunities.lookup_background_opportunities", return_value={}), \
         patch("category_creator_learning.lookup_creator_learning", return_value={}), \
         patch.object(visual, "compare_thumbnails", return_value=result) as compare:
        asyncio.run(bot.get_command("background_analyze").callback(
            ctx, notes="city background | title: Cobalt City Background"))
    assert {item["asset_id"] for item in compare.call_args.args[1]} == {92}
    assert files[0].filename == "background-comparison.png"
    assert "https://www.roblox.com/catalog/92" in "\n".join(messages)
    files[0].close()


def test_explicit_backgrounds_in_generic_tools_use_the_same_review():
    bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
    commands_ai.register_ai_commands(bot)
    messages = []
    async def send(message):
        messages.append(message)
    ctx = SimpleNamespace(message=SimpleNamespace(attachments=[]), send=send)
    with patch("gemini_brain._generate") as generate, \
         patch.object(commands_ai, "extract_keywords") as intent, \
         patch("convergence_live.verify_niche", return_value={"ok": False, "error": "HTTP 429"}) as search, \
         patch("background_opportunities.lookup_background_opportunities", return_value={}), \
         patch("category_creator_learning.lookup_creator_learning", return_value={}):
        for command in ("brainstorm", "rescue", "analyze_image"):
            asyncio.run(bot.get_command(command).callback(
                ctx, description="cartoon house avatar background | title: Violet Roof"))
        assert search.call_count == 6
    generate.assert_not_called()
    intent.assert_not_called()
    assert sum("**Your title** · Violet Roof" in line for line in messages) == 3


if __name__ == "__main__":
    test_visual_ranking_uses_pixels_and_category()
    test_thumbnail_fetch_is_bounded_and_fails_closed()
    test_title_review_flags_collision_and_preserves_creator_wording()
    test_background_chain_routes_to_review_without_title_generation()
    test_discord_review_sends_the_comparison_board()
    test_explicit_backgrounds_in_generic_tools_use_the_same_review()
    print("PASS background thumbnail comparison and creator-written titles")
