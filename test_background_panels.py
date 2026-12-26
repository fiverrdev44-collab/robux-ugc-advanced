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
