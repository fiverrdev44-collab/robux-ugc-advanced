"""Offline checks for Discord keyword scan responsiveness."""
import asyncio
import threading
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import commands_market as market


class KeywordScanTests(unittest.TestCase):
    def test_competition_counts_each_item_once(self):
        for descriptions in (False, True):
            with self.subTest(descriptions=descriptions), patch.object(market, "get_db") as db:
                conn = db.return_value
                seed, scan = MagicMock(), MagicMock()
                conn.cursor.side_effect = [seed, scan]
                seed.__enter__.return_value.fetchall.return_value = [
                    ("Titanic", "funnel", 10)
                ] * 3
                scan.__enter__.return_value.__iter__.return_value = [
                    ("funnel funnel",), ("funnel_2 funnel4 funnels",),
                    ("x-funnel!",), ("deck", "funnel")
                ] if descriptions else [
                    ("funnel funnel",), ("funnel_2 funnel4 funnels",), ("x-funnel!",)
                ]
                with patch.object(market, "extract_words", return_value=["funnel"]):
                    count, scores = market._keyword_scores("titanic", descriptions)
                self.assertEqual(count, 3)
                self.assertEqual(scores[0][:3], ("funnel", 10, 3 if descriptions else 2))
                conn.close.assert_called_once()

    def test_error_closes_connection(self):
        with patch.object(market, "get_db") as db:
            db.return_value.cursor.side_effect = RuntimeError()
            with self.assertRaises(RuntimeError):
                market._keyword_scores("ocean", False)
            db.return_value.close.assert_called_once()

    def test_slow_scan_does_not_stall_discord(self):
        asyncio.run(self.run_burst())

    async def run_burst(self):
        callbacks = {}

        def command(name, **kwargs):
            def register(fn):
                callbacks[name] = fn
                return fn
            return register

        market.register_market_commands(SimpleNamespace(command=command))
        ctx = SimpleNamespace(send=AsyncMock(), typing=nullcontext)
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = threading.Event()

        def scan(*args):
            loop.call_soon_threadsafe(started.set)
            if not release.wait(3):
                raise RuntimeError("blocked loop")
            return 1, []

        with patch.object(market, "_keyword_scores", side_effect=scan) as worker:
            first = asyncio.create_task(callbacks["analyze"](ctx, keyword="Black and White"))
            try:
                await asyncio.wait_for(started.wait(), 1)
                self.assertFalse(first.done())
                await callbacks["desc_analyze"](ctx, keyword="Ocean")
                self.assertIn("running", ctx.send.await_args.args[0])
                worker.assert_called_once()
            finally:
                release.set()
                await first
            await callbacks["analyze"](ctx, keyword="Vintage")
            self.assertEqual(worker.call_count, 2)
            self.assertIn("Not enough data", ctx.send.await_args.args[0])
