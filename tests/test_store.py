import tempfile
import unittest
from pathlib import Path

from app import store


class InventoryReportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.sqlite3"
        store.initialize(self.path)

    def test_fifo_crosses_lots_and_marketplaces(self):
        store.initialize(self.path)
        sales = store.report(self.path)["sales"]
        ozon = next(sale for sale in sales if sale["id"] == 1)
        wildberries = next(sale for sale in sales if sale["id"] == 2)
        self.assertEqual(len(sales), 3)
        self.assertEqual(
            [(row["quantity"], row["unit_cost"]) for row in ozon["allocations"]],
            [(1, 80_000), (1, 100_000)],
        )
        self.assertEqual(ozon["cogs"], 180_000)
        self.assertEqual(wildberries["cogs"], 100_000)
        self.assertEqual(wildberries["allocations"][0]["receipt_line_id"], 2)

    def test_backdated_entry_rebuilds_fifo_and_invalid_sale_rolls_back(self):
        store.post_entry(self.path, "receipt", 1, "2026-11-30", 1, 50_000)
        store.post_entry(self.path, "sale", 1, "2026-12-02", 1, 120_025, "Wildberries", (500, 0, 0))
        after = store.report(self.path)
        self.assertEqual(after["totals"]["revenue"], 810_025)
        self.assertEqual(after["totals"]["cogs"], 450_000)
        self.assertEqual(after["totals"]["expenses"], 129_500)
        self.assertEqual(after["stock_cost"], 280_000)
        early_sale = next(sale for sale in after["sales"] if sale["sold_at"] == "2026-12-02")
        self.assertEqual(early_sale["cogs"], 50_000)

        with self.assertRaises(store.PostingError):
            store.post_entry(self.path, "sale", 1, "2026-12-01", 2, 100_000, "Ozon")
        reloaded = store.report(self.path)
        self.assertEqual(reloaded["totals"], after["totals"])
        self.assertEqual(len(reloaded["sales"]), 4)
        self.assertEqual(reloaded["stock_count"], 4)

    def test_period_filters_operations_but_keeps_opening_inventory(self):
        full = store.report(self.path)
        self.assertEqual(
            tuple(full["totals"][key] for key in ("revenue", "cogs", "expenses", "profit")),
            (690_000, 400_000, 129_000, 161_000),
        )
        self.assertEqual((full["stock_count"], full["stock_cost"]), (4, 280_000))
        one_day = store.report(self.path, "2026-12-06", "2026-12-06")
        self.assertEqual(len(one_day["sales"]), 1)
        self.assertEqual(len(one_day["receipts"]), 0)
        self.assertEqual(one_day["totals"]["profit"], 20_000)
        self.assertEqual((one_day["stock_count"], one_day["stock_cost"]), (6, 400_000))


if __name__ == "__main__":
    unittest.main()
