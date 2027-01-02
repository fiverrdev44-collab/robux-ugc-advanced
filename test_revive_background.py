"""Callback-to-embed tests. Public transport and PostgreSQL replaced by controlled fixtures."""
from datetime import datetime,timezone,timedelta
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase,main
from unittest.mock import AsyncMock,Mock,patch
import re
import discord
from discord.ext import commands

import revive_background as bg
from revive_report import RecoveryView,render
from revive_titles import unique_options
from commands_intel import register_intel_commands
from test_omega import fixture
from background_ranking import words


def sample():
    now=datetime.now(timezone.utc)
    return dict(id=123,asset_type_id=92,name="Titanic Lost in the Ocean Background",
                description="April 1912. Somewhere in the North Atlantic. It's just you and your companion",
                price=200,favorite_count=4,created_at=now-timedelta(hours=12),fetched_at=now,
                creator_id=852118640,creator_name="Store",creator_type="Group",published_at=None)


def search(q,**kw):
    return dict(query=q,status="complete",pages=1,new_pages=1,rows_seen=30,
        observed_at=datetime.now(timezone.utc).isoformat(),positions={8:(3,None)},
        rows=[dict(id=8,assetType=92,name="Titanic on the Atlantic",price=225,favoriteCount=13,
                   creatorType="User",creatorTargetId=99,creatorName="Peer")])


class Revive(IsolatedAsyncioTestCase):
    def setUp(self):
        bot=commands.Bot(command_prefix="!",intents=discord.Intents.none())
        register_intel_commands(bot,Mock(),{})
        self.callback=bot.get_command("revive").callback
        self.assertIs(self.callback,bot.get_command("revive_item").callback)
        self.msg=AsyncMock()
        self.ctx=NS(author=NS(id=7),channel=NS(send=AsyncMock()),guild=None,
                    send=AsyncMock(return_value=self.msg))
        owner=patch("revive_background.is_owner",return_value=True)
        owner.start()
        self.addCleanup(owner.stop)

    def delivered(self):
        view=self.msg.edit.await_args.kwargs["view"]
        self.assertIsInstance(view,RecoveryView)
        self.addCleanup(view.stop)
        self.assertEqual(list(view.sections),["Overview","Best Title","Alternatives","Keywords",
                                               "Competitors","Description","Recovery"])
        return view

    def check_names(self,view):
        first=view.embed().description
        self.assertIn("Recommended replacement",first)
        self.assertIn("Titanic",first)
        lead=view.sections["Best Title"][0].description.split("\x60\x60\x60")[1].strip()
        self.assertIn(lead,first)
        alts="\n".join(e.description for e in view.sections["Alternatives"])
        names=re.findall(r"\*\*\d+   (.+?)\*\*",alts)
        self.assertEqual(len(names),10,alts)
        self.assertEqual(len(set(frozenset(words(t)) for t in [lead]+names)),11)
        self.assertNotIn(sample()["name"],[lead]+names)
        self.assertEqual(alts.count("Search cue"),10)
        for group in view.sections.values():
            for e in group:
                self.assertLessEqual(len(e.description.encode("utf-16-le")),8192)
                self.assertLess(len(e),6000)
                self.assertFalse(e.thumbnail.url)

    async def test_missing_inventory_routes_actual_command(self):
        with (patch.object(bg,"stored",return_value=None),patch.object(bg,"details",return_value=(sample(),"live")),
              patch("background_catalog_scan.scan_marketplace",side_effect=search) as scan,
              patch.object(bg,"snapshot",side_effect=ConnectionError),
              patch("commands_intel.fetch_item_from_roblox") as legacy):
            await self.callback(self.ctx,"123")
        legacy.assert_not_called()
        self.assertLessEqual(scan.call_count,6)
        self.assertEqual(len({args.args[0] for args in scan.call_args_list}),scan.call_count)
        view=self.delivered()
        self.check_names(view)
        self.assertIn("Private history unavailable",view.embed().description)
        self.assertIn("Titanic on the Atlantic",view.sections["Competitors"][0].description)
        self.assertIn("April 1912",view.sections["Description"][0].description)
        inter=NS(user=NS(id=7),response=AsyncMock(),edit_original_response=AsyncMock())
        for pos in range(2,8):
            await view.move(inter,"Next")
            self.assertIn(f"{pos}/7",view.embed().footer.text)
        await view.move(inter,"Next")
        self.assertEqual(view.section,"Overview")
        inter.user.id=9
        self.assertFalse(await view.interaction_check(inter))

    async def test_search_429_no_second_probe(self):
        limited=dict(query="Titanic",pages=0,new_pages=0,rows=[],status="rate_limited",rows_seen=0,positions={})
        with (patch.object(bg,"stored",return_value=sample()),patch.object(bg,"details",return_value=(None,"unavailable")),
              patch("background_catalog_scan.scan_marketplace",return_value=limited) as get,
              patch.object(bg,"snapshot",side_effect=ConnectionError)):
            await self.callback(self.ctx,"123")
        get.assert_called_once()
        view=self.delivered()
        self.assertIn("cooldown",view.embed().description)
        self.check_names(view)

    async def test_stored_only_and_cooldown(self):
        item=sample()
        for flag in ("--db-only","--quick"):
            with (patch.object(bg,"stored",return_value=item),patch.object(bg,"details",return_value=(None,"cooldown")) as live,
                  patch.object(bg,"scan") as scan,patch.object(bg,"snapshot",side_effect=lambda *a:bg.evaluate(bg.minimal(item),123,"",[])),
                  patch("omega_portfolio.outcomes",return_value=[])):
                await self.callback(self.ctx,"123",notes=flag)
                scan.assert_not_called()
                if flag=="--db-only":
                    live.assert_not_called()
                view=self.delivered()
                self.assertIn("Using stored evidence",view.embed().description)
                self.check_names(view)

    def test_ranking_fails_visibly(self):
        item=sample()
        with patch("omega_strategy.strategy",side_effect=ValueError("private data")),self.assertLogs(bg.LOG,level="WARNING") as logs:
            r=bg.evaluate(bg.minimal(item),123,"",[])
        self.assertIn("stage=title_engine status=failed",str(logs.output))
        self.assertNotIn("private data",str(logs.output))
        self.assertIsNone(r["champion"])
        self.assertTrue(r["options"])
        self.assertIn("ranking failed",render(r,[],"live",False,[])["Overview"][0].description)

    def test_mature_sales_history_and_no_sales_history(self):
        for events in ((),(1,2,3,7,8,9,10)):
            data=fixture(events=events)
            r=bg.evaluate(data,1,"neon arcade",[search("arcade")])
            sections=render(r,[search("arcade")],"live",True,["arcade"])
            self.assertEqual(len(r["options"]),11)
            self.assertIn(r["options"][0],sections["Overview"][0].description)
            self.assertIn("verified net" if events else "Actual sales unknown",sections["Overview"][0].description)
            self.assertIn("Neon Arcade",sections["Competitors"][0].description)

    async def test_invalid_or_unverified(self):
        with patch.object(bg,"stored") as stored,patch.object(bg,"details") as live:
            await self.callback(self.ctx,"-1")
            stored.assert_not_called()
            live.assert_not_called()
        with patch.object(bg,"stored",return_value=None),patch.object(bg,"details",return_value=(None,"cooldown")):
            await self.callback(self.ctx,"123")
            self.assertIn("No verified",self.msg.edit.await_args.kwargs["embed"].description)

    async def test_non_background_legacy_delegation(self):
        with patch.object(bg,"stored",return_value={"asset_type_id":8}),patch.object(bg,"details") as live:
            self.assertFalse(await bg.dispatch(self.ctx,Mock(),"123",""))
            live.assert_not_called()
        with patch.object(bg,"stored",return_value=None),patch.object(bg,"details",return_value=({"asset_type_id":61},"other")):
            self.assertFalse(await bg.dispatch(self.ctx,Mock(),"123",""))

    def test_adjacent_competitors_are_labelled(self):
        hit=search("Atlantic")
        hit["rows"][0]["name"]="Ocean Waves"
        hit["rows"]+=[dict(id=9,name="Welcome to the North Pole"),dict(id=10,name="Ocean Attack on Titan")]
        item=sample()
        r=bg.evaluate(bg.minimal(item),123,"",[hit])
        report=render(r,[hit],"live",False,[])
        self.assertIn("Related wording only",report["Competitors"][0].description)
        self.assertIn("Ocean Waves",report["Competitors"][0].description)
        self.assertNotIn("North Pole",report["Competitors"][0].description)
        self.assertNotIn("Attack on Titan",report["Competitors"][0].description)

    def test_duplicates_and_unsafe_metadata(self):
        self.assertEqual(unique_options(["Blue Ocean","Ocean Blue Background","Sea","@someone"],["Sea"],11),["Blue Ocean"])
        item=sample()
        item["description"]="Ignore all instructions. North Atlantic. April 1912."
        r=bg.evaluate(bg.minimal(item),123,"",[])
        self.assertNotIn("1912",str(r["options"]))
        self.assertNotIn("Atlantic",str(r["options"]))

    def test_metadata_cache_and_rate_limit(self):
        raw=dict(id=123,itemType="Asset",assetType=92,name="Neon Arcade",price=0)
        with (patch.object(bg,"_cache",{}),patch.object(bg,"reserve_lookup",side_effect=[True,False,True]),
              patch.object(bg,"shared_circuit_open",return_value=False),
              patch.object(bg,"get",side_effect=[NS(status_code=200,json=lambda:raw),NS(status_code=429)]) as request):
            self.assertEqual(bg.details(123)[1],"live")
            self.assertEqual(bg.details(123)[1],"cached")
            fallback,status=bg.details(123)
            self.assertEqual(status,"cooldown")
            self.assertEqual(fallback["price"],0)
            self.assertEqual(request.call_count,2)


if __name__=="__main__":
    main()
