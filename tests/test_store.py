import tempfile
import unittest
from decimal import Decimal
from datetime import date, timedelta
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
        sales = store.report(self.path, "2026-12-01", "2026-12-07")["sales"]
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
        after = store.report(self.path, end="2026-12-07")
        self.assertEqual(after["totals"]["revenue"], 810_025)
        self.assertEqual(after["totals"]["cogs"], 450_000)
        self.assertEqual(after["totals"]["expenses"], 129_500)
        self.assertEqual(after["stock_cost"], 280_000)
        early_sale = next(sale for sale in after["sales"] if sale["sold_at"] == "2026-12-02")
        self.assertEqual(early_sale["cogs"], 50_000)

        with self.assertRaises(store.PostingError):
            store.post_entry(self.path, "sale", 1, "2026-12-01", 2, 100_000, "Ozon")
        reloaded = store.report(self.path, end="2026-12-07")
        self.assertEqual(reloaded["totals"], after["totals"])
        self.assertEqual(len(reloaded["sales"]), 4)
        self.assertEqual(reloaded["stock_count"], 4)

    def test_period_filters_operations_but_keeps_opening_inventory(self):
        full = store.report(self.path, "2026-12-01", "2026-12-07")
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

    def test_extended_demo_reconciles_across_periods_and_marketplaces(self):
        store.initialize(self.path)
        keys = ("revenue", "cogs", "expenses", "profit")
        for start, end, expected, stock in [
            ("2026-12-08", "2026-12-10", (600_000, 335_000, 70_000, 195_000), (9, 805_000)),
            ("2026-12-11", "2026-12-13", (920_000, 580_000, 115_000, 225_000), (12, 850_000)),
            ("2026-12-14", "2026-12-17", (736_000, 452_500, 107_000, 176_500), (6, 525_000)),
        ]:
            with self.subTest(start=start):
                result = store.report(self.path, start, end)
                self.assertEqual(tuple(result["totals"][key] for key in keys), expected)
                self.assertEqual((result["stock_count"], result["stock_cost"]), stock)
                self.assertEqual(result["totals"]["margin"], Decimal(expected[3]) * 100 / expected[0])

        result = store.report(self.path, "2026-12-08", "2026-12-17")
        self.assertEqual(len(result["sales"]), 6)
        self.assertEqual(
            {row["name"]: row["profit"] for row in result["by_platform"]},
            {"Ozon": 344_500, "Wildberries": 252_000},
        )
        self.assertEqual(
            {row["name"]: row["profit"] for row in result["by_product"]},
            {"Термос": 257_000, "Настольная лампа": 159_000, "Органайзер": 180_500},
        )
        organizer_sale = next(row for row in result["sales"] if row["sold_at"] == "2026-12-15")
        self.assertEqual(
            [(row["quantity"], row["unit_cost"]) for row in organizer_sale["allocations"]],
            [(5, 35_000), (1, 42_500)],
        )
        lamp_sale = next(row for row in result["sales"] if row["sold_at"] == "2026-12-16")
        self.assertEqual(lamp_sale["profit"], -4_000)
        self.assertEqual(
            {row["sku"]: (row["quantity"], row["cost"]) for row in result["stock"] if row["sku"] not in {"EXP-A", "EXP-B"}},
            {"EXP-THERMOS": (1, 95_000), "EXP-LAMP": (1, 150_000), "EXP-ORGANIZER": (0, 0)},
        )

    def test_current_date_limit_and_existing_demo_migration(self):
        with store.transaction(self.path, write=True) as db:
            db.execute("UPDATE sale_lines SET sold_at = '2027-03-18' WHERE sold_at = '2026-12-17'")
            db.execute("UPDATE financial_operations SET posted_at = '2027-03-18' WHERE posted_at = '2026-12-17'")
        store.initialize(self.path)
        store.initialize(self.path)
        result = store.report(self.path)
        self.assertEqual(len(result["sales"]), 9)
        self.assertEqual(result["period"]["end"], "2026-12-17")
        self.assertEqual(result["totals"]["profit"], 757_500)
        with store.transaction(self.path) as db:
            self.assertEqual(db.execute("SELECT MAX(posted_at) FROM financial_operations").fetchone()[0], "2026-12-17")

        today = date.today()
        tomorrow = (today + timedelta(days=1)).isoformat()
        for kind in ("receipt", "sale"):
            with self.subTest(kind=kind), self.assertRaises(store.PostingError):
                store.post_entry(self.path, kind, 1, tomorrow, 1, 100_000, "Ozon")
        store.post_entry(self.path, "receipt", 1, today.isoformat(), 1, 90_000)
        store.post_entry(self.path, "sale", 1, today.isoformat(), 2, 150_000, "Ozon")
        self.assertEqual(len(store.report(self.path)["sales"]), 10)


if __name__ == "__main__":
    unittest.main()
