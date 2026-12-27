import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
from background_research import growth,study,format_research
from background_market_worker import plan_cycle,discover,DISCOVERY,save_analysis_pages
from background_review import build_multi_pass_review
from background_catalog_scan import scan_marketplace
import background_catalog_scan as catalog

NOW = datetime(2026,12,27,6,tzinfo=timezone.utc)


def fixture():
    return [(i,"Neon Arcade Background","Group",i,10,
            [[0, 100 if i==1 else 17],[3,8],[6,5]]) for i in range(1,7)]


class BackgroundResearch(unittest.TestCase):
    def test_matched_growth(self):
        data=study(fixture())
        a=data["ideas"][0]
        self.assertEqual((a["topic"],a["rate"],a["delta"]),("arcade",3,2))
        self.assertEqual([m["id"] for m in data["movers"]],[1])
        self.assertFalse(study(fixture()[:4])["ideas"])
        self.assertFalse(study([(i,n,t,1,age,p) for i,n,t,c,age,p in fixture()])["ideas"])
        self.assertFalse(study([(i,n,t,c,365,p) for i,n,t,c,age,p in fixture()])["movers"])
        self.assertIsNone(growth([[3,1000],[6,10],[9,0]],15))
        self.assertIsNone(growth([[0,999999]],2))
        self.assertFalse(study([])["ideas"])

    def test_pressure_and_discovery(self):
        cur=Mock()
        cur.fetchall.return_value=[("arcade background",NOW,1,True,27)]
        plan=plan_cycle(cur,NOW)
        self.assertEqual(plan[1],1)
        self.assertNotEqual(plan[0][0][0],"arcade background")
        cur.fetchall.return_value=[]
        plan=plan_cycle(cur,NOW)
        self.assertEqual(plan[0][0][0],DISCOVERY)
        good=Mock(status_code=200)
        good.json.return_value={"data":[{"id":9,"assetType":8,"name":"Hat"}]}
        get=Mock(return_value=good)
        panels=[]
        found,calls,_,_=discover(NOW,get,lambda _:False,panels,(plan[0],1))
        self.assertNotIn("Keyword",get.call_args.kwargs["params"])
        self.assertEqual((found,calls,panels[0][2:]),({},1,(1,[])))

    def test_interactive_persistence_once(self):
        response=Mock(status_code=200)
        response.json.return_value={"data":[{},{"id":9,"assetType":92,"name":"Neon Arcade"}]}
        with patch.dict(catalog._scans,clear=True),patch.object(catalog,"safe_get",return_value=response) as get:
            first=scan_marketplace("arcade")
            cached=scan_marketplace("arcade")
            self.assertEqual(get.call_count,1)
            self.assertIsNone(cached["_first_page"])
            self.assertEqual(save_analysis_pages([cached],None),0)
            with patch("background_market_worker._with_db",side_effect=lambda f,fn:fn(Mock())), \
                 patch("background_market_worker.store_rows"), \
                 patch("background_market_worker.store_visibility",return_value=1) as save:
                self.assertEqual(save_analysis_pages([first],None),1)
                panel=save.call_args.args[1][0]
                self.assertEqual((panel[0],panel[2],panel[3][0][0]),("arcade background",2,2))

    def test_runway_collision(self):
        from background_intelligence import relevant_background_competitors
        from background_research import terms
        airport="Airport Runway Airplanes Background"
        results = relevant_background_competitors({"ok":True,"background_sample":[
            {"asset_id":1,"asset_type_id":92,"name":airport},
            {"asset_id":2,"asset_type_id":92,"name":"Pink Catwalk Runway Background"}]},
            {}, "fashion runway")
        self.assertEqual([r["asset_id"] for r in results],[2])
        self.assertNotIn("runway",terms(airport))

    def test_personal_evidence(self):
        rows=fixture()
        before=study(rows)
        sales=[(1,"Arcade",4,120,4),(2,"Arcade",2,45,2),(3,"Arcade",6,None,0)]
        after=study(rows,sales)
        self.assertGreater(after["ideas"][0]["score"],before["ideas"][0]["score"])
        self.assertEqual(after["sales_words"],{"arcade":2})
        self.assertEqual(after["store"],[(165,"arcade",2,6)])
        self.assertNotIn("R$ 165",format_research(after))
        self.assertIn("R$ 165",format_research(dict(after,personal=True,verified_assets=2)))

    def test_ranking_and_model_privacy(self):
        prompts=[]
        def model(prompt,**kwargs):
            prompts.append(prompt)
            return {"titles":["Neon Arcade Background"]}
        for scene in ["neon arcade","fashion runway","liminal hallway","kawaii bedroom","cozy cafe",
                      "misty forest","luxury lobby","security office","test chamber","underwater city"]:
            banned=scene.title()+" Background"
            result=build_multi_pass_review({"creator_notes_only":True},None,scene,
               {"observed_names":[banned]},None,model,
               research={"sales_words":{"arcade":123456},"private":"PRIVATE_MARKER"})
            options=result["options"]
            self.assertEqual(len(options),11,scene)
            self.assertNotIn(banned,options)
            self.assertEqual(len({frozenset(x.lower().split()) for x in options}),11)
        for p in prompts:
            self.assertNotIn("PRIVATE_MARKER",p)
            self.assertNotIn("123456",p)


if __name__=="__main__":
    unittest.main()
