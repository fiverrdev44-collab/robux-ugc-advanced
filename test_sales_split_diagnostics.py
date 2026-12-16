"""Offline regression tests for payout split diagnostics."""
import unittest
from types import SimpleNamespace as Field
from sales_split_diagnostics import AmountScan

class AmountScanTests(unittest.TestCase):
    def test_split_fields_and_zero(self):
        scan = AmountScan()
        scan.observe([Field(name="Group revenue", value="R$0"),
                      Field(name="Creator proceeds", value="1,200 Robux"),
                      Field(name="Member payout", value="720")], 0)
        report = "\n".join(scan.lines())
        self.assertIn("1/1", report)
        self.assertIn("creator proceeds=R$1200", report)
        self.assertIn("member payout=R$720", report)
        self.assertIn("group revenue=R$0", report)

    def test_does_not_echo_non_numeric_values(self):
        scan = AmountScan()
        scan.observe([Field(name="Revenue", value="private text"),
                      Field(name="Transaction amount id", value="123456")], 10)
        report = "\n".join(scan.lines())
        self.assertNotIn("private text", report)
        self.assertNotIn("123456", report)
        self.assertIn("Recorded R$10", report)

    def test_empty_scan(self):
        self.assertIn("No sale messages parsed", "\n".join(AmountScan().lines()))

if __name__ == "__main__":
    unittest.main()
