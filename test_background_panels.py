import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock
from background_market_worker import discover
from background_opportunities import _history_gains, visibility
from rising_gaps import find_rising_gaps

now = datetime.now(timezone.utc)


class Evidence(unittest.TestCase):
    def test_sparse_and_stale(self):
        rows = [(1, f, now-timedelta(days=d)) for d,f in
                [(30,0),(14,10),(7,17),(3,20),(1,25),(0,31),(-1,999)]]
        g = _history_gains(rows, now)[1]
        self.assertEqual(g["windows"], {1:6,3:11,7:14,14:21,30:31})
        self.assertEqual(g["week_rate_change"], 1)
        self.assertTrue(_history_gains(rows[:3], now)[1]["stale"])
        self.assertNotIn(1, _history_gains(rows[:3], now)[1]["windows"])

    def test_original_positions(self):
        get = Mock()
        get.return_value.status_code = 200
        get.return_value.json.return_value = {"data":[{},dict(id=2,assetType=92,name="Beach")]}
        panels = []
        discover(now, get, lambda _:False, panels)
        self.assertEqual(len(panels), 6)
        self.assertEqual(panels[0][3][0][0], 2)
        cur = Mock()
        cur.fetchall.return_value = [("beach",now,1,2,2),("beach",now,2,2,8)]
        self.assertIn("#2/30 (was #8)",visibility(cur,[2])[0])

    def test_shortlist(self):
        from background_review import build_multi_pass_review, format_multi_pass_review
        for scene in ("fashion runway","neon arcade","pink kawaii bedroom",
                      "liminal hallway","paparazzi fashion magazine","underwater city"):
            r = build_multi_pass_review({"creator_notes_only":True},None,scene,{},None,None)
            self.assertEqual(len(set(r["options"])),11)
            self.assertEqual(r["options"][1:3],r["alternatives"])
            output = format_multi_pass_review(r)
            self.assertTrue(all(t in output for t in r["options"]))
            self.assertIn("Launch test", output)

    def test_background_advice_and_legacy_results(self):
        from ugc_playbook import tactics_for, audit_price
        from background_review import build_multi_pass_review, format_multi_pass_review
        review = build_multi_pass_review({"creator_notes_only":True},None,"neon arcade",{},None,None)
        review["visual_matches"] = [(0.1, 123, "https://tr.rbxcdn.com/old")]
        review["challenge"] = "Try a new thumbnail."
        report = format_multi_pass_review(review)
        tips = tactics_for(family="backgrounds", favs=50, sales=0)
        text = " ".join([report, *tips, audit_price(600)]).lower()
        for phrase in ("thumbnail", "pixel comparison", "rbxcdn", "rgb distance"):
            self.assertNotIn(phrase, text)
        self.assertIn("weekly units", text)

    def test_notifier(self):
        from test_sales_integrity import message,embed,field
        from sales_listener import extract_sales_from_message
        for value, amount in [("Pending verification",None),("60–61 R$",None),("60 R$",60)]:
            msg = message("111111",now,[embed("New Sale — Background Check",
                  fields=[field("Item","Fashion Runway Background"),field("Revenue",value)])])
            sale = extract_sales_from_message(msg)[0]
            self.assertEqual(sale["amount_robux"],amount)
            self.assertEqual(sale["amount_semantics"],"inferred_combined" if amount else "pending_or_range")

    def test_experiment(self):
        import json
        from experiments import measure_due
        cur = Mock()
        cur.fetchall.return_value = [(1,2,now-timedelta(days=7),"old",50,30,30,2,90,
                                      "new",None,False,"background_title")]
        cur.fetchone.side_effect = [("new",25,50),(14,)]
        self.assertEqual(measure_due(cur),1)
        outcome = json.loads(cur.execute.call_args.args[1][1])
        self.assertEqual(outcome["post_favs"],-5)
        self.assertEqual(outcome["sales_delta_pct"],100)
        self.assertFalse(outcome["confounded"])

    def test_single_page_before_cooldown(self):
        good, limited = Mock(status_code=200), Mock(status_code=429)
        good.json.return_value = {"data":[dict(id=42,assetType=92,name="Beach")]}
        samples = []
        get = Mock(side_effect=[good, limited])
        items, calls, failures, deferred = discover(now,get,lambda _:False,samples)
        self.assertEqual((calls,failures,deferred),(2,1,True))
        self.assertEqual(samples[0][3][0][1]["id"],42)
        self.assertEqual(get.call_args_list[0].kwargs["params"]["SortType"],"Relevance")

    def test_paired(self):
        cur = Mock()
        cur.fetchall.return_value = [("Beach Background","User",i+1,[[0,10],[7,0],[14,0]]) for i in range(5)]
        result = find_rising_gaps(cur,7,"backgrounds")
        self.assertIsNone(result["candidates"][0]["momentum_ratio"])
        self.assertEqual(cur.execute.call_count,1)
        cur.fetchall.return_value[0][-1].pop()
        self.assertFalse(find_rising_gaps(cur,7,"backgrounds")["candidates"])


if __name__ == "__main__":
    unittest.main()
