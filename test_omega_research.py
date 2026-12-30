"""Offline checks for commercial research and safety boundaries."""
import asyncio
from datetime import datetime,timezone
from unittest import IsolatedAsyncioTestCase,main
from unittest.mock import patch,Mock,AsyncMock
from types import SimpleNamespace as NS

from omega_identity import game,queries,extract,classify,request
from omega_research import scan,mode_for,sources,Job,recall,remember
from omega_scanner import record
from omega_command import parse
from background_editor import identify,rank
from background_market_worker import discover
from benchmark_background import CASES
from background_catalog_scan import competitor_evidence


class Omega(IsolatedAsyncioTestCase):
    def test_identity_and_holdouts(self):
        for label,key in CASES:
            known,facts = identify(label)
            if not known:
                continue
            rows=rank(known,{},{},{},{},label)
            self.assertEqual(len(rows),len({row["why"] for row in rows}))
            self.assertTrue(all(len(r["title"])<=65 for r in rows))
            if known.identity:
                self.assertTrue(set(known.identity.supplied.lower().split()) & set(rows[0]["title"].lower().split()))
        g=game("TF2 2Fort Intel Room with the intelligence briefcase.")
        self.assertEqual((g.map,g.location,g.franchise),("2Fort","Intel Room","Team Fortress 2"))
        self.assertIn("Intelligence Room",queries(g,g.label))
        self.assertTrue(game("TF2 and Halo Infinite map").uncertain)
        self.assertIsNone(game("Mystic Expedition Crystal Garden"))
        self.assertEqual(extract("Generate 5 titles for TF2 Badwater Basin. Compare competition."),"TF2 Badwater Basin")
        self.assertEqual(request("give me three minimalist titles")[0],3)
        self.assertEqual(mode_for("--omega"),("omega",""))
        self.assertEqual(parse(123,"--omega")[1],{"omega"})

    def test_tiers(self):
        p=game("Portal Test Chamber 00")
        self.assertEqual(classify(p,"Rick and Morty Portal Background"),4)
        self.assertEqual(classify(p,"Portal Test Chamber 0"),0)
        self.assertGreater(classify(game("Halo Infinite Vallaheim"),"Snowy anime mountain"),1)
        g=game("TF2 2Fort Intel Room")
        self.assertEqual(classify(g,"Team Fortress 2 2Fort Intelligence Room"),0)
        rows=[dict(asset_id=i,name="Intel Room Party",favorite_count=900) for i in range(1,55)]
        rows.append(dict(asset_id=99,name="TF2 2Fort Intel Room"))
        e,_=competitor_evidence(["Intel Room"],dict(rows=rows),[],identity=g)
        self.assertEqual(e["background_sample"][0]["asset_id"],99)
        self.assertEqual(e["tiers"][0],1)

    def test_stop_and_adapt(self):
        first=dict(query="map",new_pages=1,pages=1,status="complete",rows=[])
        limited=dict(query="map",new_pages=0,pages=0,status="rate_limited",rows=[])
        with patch("background_catalog_scan.scan_marketplace",side_effect=[first,limited]) as get:
            scan(["map","other","third"],"omega")
            self.assertEqual(get.call_count,2)
            self.assertTrue(get.call_args.kwargs["literal"])
        with patch.dict("os.environ",VANTA_GAME_SEARCH="unsupported"),patch("requests.get") as get:
            self.assertIn("unsupported",str(sources("TF2 Upward","omega")))
            get.assert_not_called()

    def test_cursor_and_stall(self):
        now=datetime.now(timezone.utc)
        book={}
        def response(cursor):
            r=Mock(status_code=200)
            r.json.return_value={"data":[],"nextPageCursor":cursor}
            return r
        get=Mock(side_effect=[response("two"),response("three"),response("two"),response(None)])
        for _ in range(2):
            discover(now,get,lambda _:False,[],([("background","Relevance")],2),book)
        self.assertEqual(get.call_args.kwargs["params"]["Cursor"],"three")
        m=dict(new_daily_snapshots=0,dates_filled=0,new_assets=0,discovered=0,status="ok")
        for _ in range(3):
            record(Mock(),book,m,now)
        self.assertEqual(m["status"],"stalled")

    async def test_cancel_and_cache(self):
        j=Job(5,"quick")
        j.message=AsyncMock()
        task=asyncio.create_task(j.run(asyncio.sleep(50)))
        await asyncio.sleep(0)
        intr=NS(user=NS(id=5),response=AsyncMock())
        await j.children[0].callback(intr)
        await task
        self.assertTrue(j.token.cancelled)
        remember(5,"test",{"private":True})
        self.assertIsNone(recall(6,"test"))
        self.assertTrue(recall(5,"test"))

    def test_selling_and_exact_collisions(self):
        s,_=identify("TF2 Upward")
        base=rank(s,{},{},{},{},s.label)
        observed={"observed_names":[base[0]["title"]]}
        adjusted=rank(s,{},observed,{},{"sales_words":{"upward":4}},s.label)
        self.assertNotIn(base[0]["title"],[r["title"] for r in adjusted])
        self.assertTrue(any("verified-net" in str(r["signals"]) for r in adjusted))


if __name__=="__main__":
    main()
