"""End-to-end Discord callback fixtures and evidence boundaries. No remote calls."""
import asyncio
from datetime import datetime,timezone,timedelta
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase,main
from unittest.mock import patch,Mock,AsyncMock
import discord
from discord.ext import commands
from benchmark_observatory import CASES,bench
from background_editor import identify,rank
from background_observatory import summarize,verification,lexical_order
from background_market_worker import discover
from omega_identity import game,request
from omega_research import Job,budget,check_finalists,mode_for,plan
from omega_scanner import record
from vanta_ui import Dashboard


class Observatory(IsolatedAsyncioTestCase):
    def test_named_and_unknown(self):
        cases=bench()
        for row in cases[:-1]:
            with self.subTest(row["label"]):
                self.assertTrue(row["retained"] and row["direct_positive"])
                self.assertFalse(row["direct_negative"])
                self.assertEqual((row["total"],row["distinct"]),(11,11))
                self.assertTrue(all(len(t)<=50 for t in row["titles"]))
                self.assertLess(row["max_embed"],6000)
        self.assertEqual(cases[-1]["total"],0)
        self.assertNotIn("Meet Me at",str(cases[8]))
        self.assertIn("Bank Heist",plan("PAYDAY 2",CASES[0][0]))
        for name in ["CS2 Dust II","GMod Flatgrass","Overwatch 2 Midtown"]:
            self.assertTrue(game(name).subject)
        self.assertEqual(request("give me 4 alternatives")[0],5)
        self.assertEqual(request("give me 12 titles")[0],12)
        label=CASES[8][0]
        self.assertEqual(len(rank(identify(label)[0],{},{},{},{},"give me 12 titles")),12)

    def test_young_autopsy(self):
        from test_omega import fixture,analyze
        for label,*_ in CASES:
            data=fixture(.25)
            data["items"][1].update(name=label+" Background",description=None)
            result=analyze(data,1)
            self.assertEqual(len(result["options"]),0 if label==CASES[-1][0] else 11,label)
            self.assertIsNone(result["champion"])
            self.assertEqual(result["decision"]["verdict"],"TOO_EARLY")

    def test_budgets_and_stop(self):
        with patch.dict("os.environ",VANTA_OMEGA_SECONDS="900"):
            self.assertEqual(budget("omega")[1],300)
        self.assertEqual(mode_for("deep My Scene"),("deep","My Scene"))
        with patch("omega_research.scan",return_value=[]) as scan:
            check_finalists([{"query":"a","status":"rate_limited"}],"deep",["A","B"])
            check_finalists([],"quick",["A","B"])
            scan.assert_not_called()
            check_finalists([{"query":"a","effective_query":"A background","status":"partial"}],
                            "deep",["A","B","b"])
            scan.assert_called_once_with(["B background"],"deep",limit=2,final=True)
        now=datetime.now(timezone.utc)
        stats={"search_429":0}
        _,calls,_,paused=discover(now,Mock(return_value=NS(status_code=429)),lambda _:False,telemetry=stats)
        self.assertEqual((calls,paused,stats["search_429"]),(1,True,1))
        m=dict(new_daily_snapshots=0,dates_filled=0,new_assets=0,discovered=0,status="partial",deferred=True)
        book={}
        for _ in range(4):
            record(Mock(),book,m,now)
        self.assertEqual(book["idle"],0)

    def test_comparable_panel_population(self):
        now=datetime.now(timezone.utc)
        def page(day,locale="unspecified",n=5):
            hits={}
            for i in range(n*2):
                hits[i]=dict(pos=i+1,name="Garden Background" if i%2==0 else "Garden",creator=("User",1+i//2),
                             price=20,fav=120,created=now-timedelta(days=10))
            return dict(key=("garden","worker","Relevance","catalog","keyword",locale,30),
                        hits=hits,at=now-timedelta(days=day))
        a,b=page(3),page(1)
        b["hits"][0].update(pos=17,name="Garden at Dawn Background")
        other=page(0,"fr")
        empty=page(2,n=0)
        lines=" ".join(summarize([a,other,b,empty],[0]))
        self.assertIn("1/1/2 in 3 checks",lines)
        self.assertIn("median observed #9",lines)
        self.assertIn("wording changed",lines)
        self.assertIn("5 creators",lines)
        self.assertNotIn("locale fr",lines)
        self.assertNotIn("matched median",str(summarize([page(1,n=4),page(2,n=4)],[0])))
        self.assertEqual(summarize([a,other],[1]),[])

    def test_collision_and_retrieval(self):
        db=dict(status="complete",rows=[dict(asset_id=5,name="Old",price=1)])
        live=dict(query="new",pages=1,rows=[dict(id=5,name="New",price=2)])
        lines=str(verification(db,[live,live],"New"))
        self.assertIn("1 shared IDs · 1 distinct",lines)
        self.assertIn("Title conflict",lines)
        self.assertIn("Price differs",lines)
        candidates=[dict(asset_id=1,name="Sky",favorites=500000),dict(asset_id=2,name="Arcade",favorites=1)]
        lexical_order(candidates,"Neon Arcade")
        self.assertEqual(candidates[0]["asset_id"],2)

    async def test_deadline_and_allowance(self):
        with patch.dict("os.environ",VANTA_BG_MODEL_CALLS="1"):
            job=Job(3,"deep")
        self.assertTrue(job.allow_model())
        self.assertFalse(job.allow_model())
        job.message=AsyncMock()
        job.partial=["Provisional title · Test Room"]
        with patch("omega_research.budget",return_value=(6,.01)):
            await job.run(asyncio.sleep(5))
        body=job.message.edit.await_args.kwargs["embed"].description
        self.assertIn("Partial",body)
        self.assertIn("Test Room",body)

    async def test_trends_keep_sales_private(self):
        import commands_advanced as mod
        bot=commands.Bot(command_prefix="!",intents=discord.Intents.none())
        mod.register_advanced_commands(bot,Mock())
        callback=bot.get_command("rising_gaps").callback
        for owner,channel in [(True,discord.DMChannel),(False,discord.DMChannel),(True,discord.TextChannel)]:
            ctx=NS(author=NS(id=7),channel=Mock(spec=channel),send=AsyncMock(return_value=AsyncMock()))
            with (patch("command_security.is_owner",return_value=owner),
                  patch.object(mod,"find_rising_gaps",return_value={}),
                  patch.object(mod,"format_rising_gaps",return_value="Gaps"),
                  patch("omega_research.summary_search",new=AsyncMock(return_value=["Search"])),
                  patch("background_research.research",return_value={"coverage":["Coverage"]}) as study):
                view=await callback(ctx,args="backgrounds")
                private=owner and channel is discord.DMChannel
                self.assertEqual(study.call_args.args[-1],private)
                self.assertEqual(view.private,private)
                self.assertEqual("Health" in view.panels,private)
                view.stop()

    async def test_real_command(self):
        import commands_ai
        bot=commands.Bot(command_prefix="!",intents=discord.Intents.none())
        commands_ai.register_ai_commands(bot)
        ctx=NS(author=NS(id=7),channel=NS(send=AsyncMock()),message=NS(attachments=[]),send=AsyncMock(return_value=AsyncMock()))
        def page(term,**kwargs):
            return dict(status="complete",query=term,effective_query=term,rows=[],pages=1,new_pages=1,rows_seen=0,
                        observed_at=datetime.now(timezone.utc).isoformat(),error=None,positions={},retry_in_seconds=0)
        with (patch("command_security.is_owner",return_value=True),
              patch("background_catalog_scan.scan_database",side_effect=lambda q:dict(status="complete",total=0,rows=[],latest_refresh=None)),
              patch("background_catalog_scan.scan_marketplace",side_effect=page) as fetch,
              patch("background_observatory.historical_names",return_value=[]),
              patch("background_observatory.visibility",return_value=[]),
              patch("background_feedback.archive") as archive,
              patch("background_research.research",return_value={}),
              patch("background_opportunities.lookup_background_opportunities",return_value={}),
              patch("category_creator_learning.lookup_creator_learning",return_value={}),
              patch.object(commands_ai,"is_available",return_value=False)):
            callback=bot.get_command("background_analyze").callback
            for label,*_ in CASES:
                fetch.reset_mock()
                view=await callback(ctx,notes="deep "+label)
                self.assertIsInstance(view,Dashboard)
                self.assertLessEqual(fetch.call_count,6)
                if label!=CASES[-1][0]:
                    self.assertIn("Compare Titles",view.panels)
                    self.assertEqual(len(archive.call_args.args[1]["decisions"]),11)
                view.stop()
            self.assertEqual(archive.call_count,11)
            fetch.reset_mock()
            view=await callback(ctx,notes="quick generate 3 titles for Portal Living Quarters")
            self.assertEqual(len(archive.call_args.args[1]["decisions"]),3)
            self.assertEqual(fetch.call_count,1)
            view.stop()
            with patch("command_security.is_owner",return_value=False):
                await callback(ctx,notes="deep My Scene")
                self.assertEqual(archive.call_count,12)


if __name__=="__main__":
    main()
