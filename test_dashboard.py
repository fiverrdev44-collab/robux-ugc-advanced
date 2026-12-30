import asyncio
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch, AsyncMock

import discord
from discord.ext import commands
from background_catalog_scan import competitor_evidence
from background_dashboard import render
from background_editor import SCENES, Scene, identify, rank, reason, tier
from vanta_ui import Dashboard, pages


def fixture(label=SCENES[0].label, failed=False):
    stamp = "2026-12-10T12:00:00+00:00"
    db = dict(status="complete",total=0,rows=[])
    rows = [] if failed else [
        dict(id=n,name=f"Vallaheim Arena {n}",assetType=92,price=200,favoriteCount=n*4)
        for n in range(1,12)]
    live = dict(query=label,status="rate_limited" if failed else "complete",
                pages=int(not failed),new_pages=int(not failed),observed_at=stamp,
                rows=rows,positions={r["id"]:(r["id"],stamp) for r in rows},
                rows_seen=len(rows),error="HTTP 429" if failed else None)
    evidence,_ = competitor_evidence([label],db,[live])
    return render(label,label,{},evidence,db,[live],{},{},{},{},[])


class Reports(unittest.IsolatedAsyncioTestCase):
    def test_names(self):
        for scene in (*SCENES,Scene("Cloud Observatory","Cloud Observatory")):
            prompt = scene.label+" multiplayer map featuring mountains and a ringworld. Generate ten creative titles and compare competition."
            self.assertNotIn("Generate",identify(prompt)[1])
            rows = rank(scene,{}, {}, {}, {},prompt)
            self.assertEqual(len({r["title"] for r in rows}),11)
            self.assertEqual(len({reason(r["title"],scene) for r in rows}),11)
            panels = fixture(scene.label)
            self.assertNotIn("Personal Sales",panels)
            self.assertIn("No independent",panels["Strategy"][0].description)
            for panel in panels.values():
                for embed in panel:
                    self.assertLessEqual(len(embed),6000)
                    self.assertLessEqual(len(embed.description.encode("utf-16-le")),8192)
                    self.assertLessEqual(len(embed.title or ""),256)
                    self.assertFalse(embed.thumbnail.url)
        self.assertEqual(tier(SCENES[0],"Halo Infinite mountains","Snowy Anime Mountain"),3)
        self.assertEqual(tier(SCENES[0],"","Vallaheim"),0)
        self.assertEqual(tier(SCENES[0],"","Halo Infinite"),1)
        self.assertEqual(tier(SCENES[0],"","FPS multiplayer map"),2)
        self.assertEqual(tier(SCENES[0],"","Beach"),4)

    def test_signals_and_copy(self):
        label = SCENES[0].label+" multiplayer map featuring mountains and a ringworld. Generate ten creative titles and compare competition."
        study = dict(personal=True,verified_assets=3,store=[(123,"gaming",3,4)],sales_words={"vallaheim":3})
        panels = render(label,label,{},{"observed_names":["Vallaheim Background"]},{"status":"unavailable"},
                        [],{},{},study,{},[])
        self.assertIn("R$123",panels["Personal Sales"][0].description)
        self.assertNotIn("R$123",panels["Overview"][0].description)
        self.assertIn("Mountains Beneath the Ringworld"," ".join(x.description for x in panels["Ranked Titles"]))
        self.assertNotIn("Generate",str([x.description for group in panels.values() for x in group]))
        self.assertEqual(panels["Listing Copy"][0].description.count("```"),8)
        self.assertTrue(any("verified-net store" in e.description for e in panels["Strategy"]))

    def test_failure(self):
        p = fixture(failed=True)
        self.assertIn("unavailable",p["Overview"][0].description)
        self.assertIn("429",p["Diagnostics"][0].description)
        self.assertNotIn("429",p["Overview"][0].description)
        self.assertNotIn("Competitors",p)
        for embed in pages("Overview",["**"+("word "*2000)+"**","😀"*5000]):
            self.assertLess(len(embed.description.encode("utf-16-le")),8192)

    async def test_controls(self):
        a,b = Dashboard(7,fixture()),Dashboard(8,fixture())
        self.assertEqual(len(a.panels["Competitors"]),3)
        for block in a.panels["Competitors"]:
            self.assertLessEqual(block.description.count("/catalog/"),5)
        i = NS(user=NS(id=8),response=AsyncMock(),edit_original_response=AsyncMock())
        self.assertFalse(await a.interaction_check(i))
        i.user.id=7
        with patch("vanta_ui.is_owner",return_value=True):
            self.assertTrue(await a.interaction_check(i))
            await a.move(i,"Competitors")
            await asyncio.gather(a.move(i,"Next"),a.move(i,"Next"))
            self.assertEqual(i.response.defer.await_count,3)
            self.assertEqual(a.index,2)
            self.assertEqual(b.section,"Overview")
            self.assertLessEqual(len(a.children),5)
            await a.move(i,"Home")
            self.assertEqual(a.section,"Overview")
            a.stop()
            await a.on_timeout()
            self.assertTrue(all(c.disabled for c in a.children))
            self.assertFalse(await a.interaction_check(i))
        b.stop()

    async def test_routes(self):
        import commands_ai,commands_advanced
        bot = commands.Bot(command_prefix="!",intents=discord.Intents.none())
        commands_ai.register_ai_commands(bot)
        commands_advanced.register_advanced_commands(bot,None)
        msg = AsyncMock()
        ctx = NS(channel=NS(send=AsyncMock()),message=NS(attachments=[]),
                 author=NS(id=7),send=AsyncMock(return_value=msg))
        live = dict(status="rate_limited",rows=[],pages=0,new_pages=0,rows_seen=0,
                    observed_at=None,query="Halo Infinite Vallaheim",error="HTTP 429")
        with (patch("command_security.is_owner",return_value=True),
              patch("background_catalog_scan.scan_database",return_value={"status":"unavailable"}),
              patch("background_catalog_scan.scan_marketplace",return_value=live),
              patch("background_research.research",return_value={}),
              patch("background_opportunities.lookup_background_opportunities",return_value={}),
              patch("category_creator_learning.lookup_creator_learning",return_value={}),
              patch.object(commands_ai,"is_available",return_value=False)):
            for name,kw in [("background_analyze",dict(notes=SCENES[0].label)),
                            ("chain",dict(args="backgrounds "+SCENES[0].label))]:
                view = await bot.get_command(name).callback(ctx,**kw)
                self.assertIsInstance(view,Dashboard)
                self.assertEqual(view.embed().title,"Halo Infinite Vallaheim Background")
                view.stop()
            view = await bot.get_command("chain").callback(ctx,args="backgrounds: TF2 2Fort Intel Room --omega")
            self.assertIn("2Fort",view.embed().title)
            self.assertIn("TF2",view.embed().title)
            self.assertIn("Sources",view.panels)
            view.stop()
            with patch("background_catalog_scan.scan_marketplace") as no_live:
                cached = await bot.get_command("background_analyze").callback(ctx,notes="--last")
                self.assertEqual(cached.embed().title,view.embed().title)
                no_live.assert_not_called()
                cached.stop()
        self.assertEqual(ctx.send.await_count,4)
        self.assertEqual(msg.edit.await_count,9)
        self.assertEqual(sum(isinstance(c.kwargs.get("view"),Dashboard) for c in msg.edit.await_args_list),3)


if __name__=="__main__":
    unittest.main()
