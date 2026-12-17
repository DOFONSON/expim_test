import sqlite3
from collections import defaultdict, deque
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path


ROOT = Path(__file__).parent
SCHEMA_SQL = (ROOT / "schema.sql").read_text(encoding="utf-8")
REPORT_SQL = (ROOT / "report.sql").read_text(encoding="utf-8")
EXPENSES = ("commission", "logistics", "advertising")
METRICS = ("revenue", "cogs", *EXPENSES)


class PostingError(ValueError):
    pass


@contextmanager
def transaction(path, *, write=False):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        with connection:
            yield connection
    finally:
        connection.close()


def insert_receipt(db, product_id, day, quantity, unit_cost):
    result = db.execute(
        "INSERT INTO receipt_lines (product_id, received_at, quantity, unit_cost) VALUES (?, ?, ?, ?)",
        (product_id, day, quantity, unit_cost),
    )
    db.execute(
        """INSERT INTO inventory_lots (receipt_line_id, product_id, available_at, quantity, unit_cost)
           VALUES (?, ?, ?, ?, ?)""",
        (result.lastrowid, product_id, day, quantity, unit_cost),
    )


def insert_sale(db, product_id, platform, day, quantity, unit_price, expenses=(0, 0, 0)):
    mapping = db.execute(
        """SELECT sku.id FROM marketplace_skus sku
           JOIN marketplace_accounts m ON m.id = sku.account_id
           WHERE sku.product_id = ? AND m.platform = ?""",
        (product_id, platform),
    ).fetchone()
    if mapping is None:
        raise PostingError("Для этого товара нет карточки на выбранной площадке.")
    result = db.execute(
        "INSERT INTO sale_lines (marketplace_sku_id, sold_at, quantity, unit_price) VALUES (?, ?, ?, ?)",
        (mapping["id"], day, quantity, unit_price),
    )
    operations = [("revenue", quantity * unit_price)]
    operations.extend((kind, -amount) for kind, amount in zip(EXPENSES, expenses) if amount)
    db.executemany(
        "INSERT INTO financial_operations (sale_line_id, posted_at, kind, amount) VALUES (?, ?, ?, ?)",
        [(result.lastrowid, day, kind, amount) for kind, amount in operations],
    )


def rebuild_fifo(db, product_id):
    sales = db.execute(
        """SELECT s.id, s.sold_at, s.quantity FROM sale_lines s
           JOIN marketplace_skus sku ON sku.id = s.marketplace_sku_id
           WHERE sku.product_id = ? ORDER BY s.sold_at, s.id""",
        (product_id,),
    ).fetchall()
    lots = deque(
        dict(row) for row in db.execute(
            """SELECT id, available_at, quantity FROM inventory_lots
               WHERE product_id = ? ORDER BY available_at, receipt_line_id""",
            (product_id,),
        )
    )
    allocations = []
    for sale in sales:
        needed = sale["quantity"]
        while needed:
            if not lots or lots[0]["available_at"] > sale["sold_at"]:
                day = sale["sold_at"]
                raise PostingError(f"Недостаточно товара для продажи от {day}. Не хватает {needed} шт.")
            lot = lots[0]
            consumed = min(needed, lot["quantity"])
            allocations.append((sale["id"], lot["id"], consumed))
            needed -= consumed
            lot["quantity"] -= consumed
            if lot["quantity"] == 0:
                lots.popleft()
    db.execute(
        """DELETE FROM fifo_allocations WHERE lot_id IN
           (SELECT id FROM inventory_lots WHERE product_id = ?)""",
        (product_id,),
    )
    db.executemany("INSERT INTO fifo_allocations VALUES (?, ?, ?)", allocations)


def post_entry(path, kind, product_id, day, quantity, unit_amount, platform=None, expenses=(0, 0, 0)):
    with transaction(path, write=True) as db:
        if db.execute("SELECT id FROM products WHERE id = ?", (product_id,)).fetchone() is None:
            raise PostingError("Выберите товар из справочника.")
        if kind == "receipt":
            insert_receipt(db, product_id, day, quantity, unit_amount)
        else:
            insert_sale(db, product_id, platform, day, quantity, unit_amount, expenses)
        rebuild_fifo(db, product_id)


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with transaction(path) as db:
        db.executescript(SCHEMA_SQL)
    with transaction(path, write=True) as db:
        if db.execute("SELECT 1 FROM products LIMIT 1").fetchone():
            return
        db.executemany("INSERT INTO products VALUES (?, ?, ?)", [(1, "EXP-A", "Товар А"), (2, "EXP-B", "Товар Б")])
        db.executemany(
            "INSERT INTO marketplace_accounts VALUES (?, ?, ?)",
            [(1, "Ozon", "ozon-demo"), (2, "Wildberries", "wb-demo")],
        )
        db.executemany(
            "INSERT INTO marketplace_skus (account_id, product_id, external_sku) VALUES (?, ?, ?)",
            [(1, 1, "OZ-101"), (1, 2, "OZ-102"), (2, 1, "WB-901"), (2, 2, "WB-902")],
        )
        for product, day, quantity, unit_cost in [
            (1, "2026-12-01", 1, 80_000),
            (1, "2026-12-03", 3, 100_000),
            (2, "2026-12-04", 5, 60_000),
        ]:
            insert_receipt(db, product, day, quantity, unit_cost)
        for product, platform, day, quantity, unit_price, expenses in [
            (1, "Ozon", "2026-12-05", 2, 150_000, (30_000, 10_000, 15_000)),
            (1, "Wildberries", "2026-12-06", 1, 150_000, (15_000, 5_000, 10_000)),
            (2, "Ozon", "2026-12-07", 2, 120_000, (24_000, 12_000, 8_000)),
        ]:
            insert_sale(db, product, platform, day, quantity, unit_price, expenses)
        for product_id in (1, 2):
            rebuild_fifo(db, product_id)


def metrics(sales):
    result = {key: sum(sale[key] for sale in sales) for key in METRICS}
    result["expenses"] = sum(result[key] for key in EXPENSES)
    result["profit"] = result["revenue"] - result["cogs"] - result["expenses"]
    result["margin"] = Decimal(result["profit"]) * 100 / result["revenue"] if result["revenue"] else None
    return result


def grouped(sales, key):
    groups = defaultdict(list)
    for sale in sales:
        groups[sale[key]].append(sale)
    return [{"name": name, **metrics(rows)} for name, rows in sorted(groups.items())]


def report(path, start=None, end=None):
    with transaction(path) as db:
        bounds = db.execute(
            """SELECT MIN(day) AS first, MAX(day) AS last FROM
               (SELECT received_at AS day FROM receipt_lines UNION ALL SELECT sold_at FROM sale_lines)"""
        ).fetchone()
        start = start or min(bounds["first"], end or bounds["first"])
        end = end or max(bounds["last"], start)
        period = {"start": start, "end": end}
        sales = [dict(row) for row in db.execute(REPORT_SQL, period)]
        allocations = defaultdict(list)
        for row in db.execute(
            """SELECT a.sale_line_id, l.receipt_line_id, l.available_at, a.quantity, l.unit_cost,
                      a.quantity * l.unit_cost AS cost
               FROM fifo_allocations a
               JOIN sale_lines s ON s.id = a.sale_line_id
               JOIN inventory_lots l ON l.id = a.lot_id
               WHERE s.sold_at BETWEEN :start AND :end ORDER BY l.available_at, l.receipt_line_id""",
            period,
        ):
            allocations[row["sale_line_id"]].append(row)
        for sale in sales:
            sale.update(metrics([sale]))
            sale["allocations"] = allocations[sale["id"]]
        receipts = db.execute(
            """SELECT r.*, p.name AS product FROM receipt_lines r
               JOIN products p ON p.id = r.product_id
               WHERE r.received_at BETWEEN :start AND :end ORDER BY r.received_at DESC, r.id DESC""",
            period,
        ).fetchall()
        stock = db.execute(
            """WITH consumed AS (
                   SELECT a.lot_id, SUM(a.quantity) AS quantity
                   FROM fifo_allocations a JOIN sale_lines s ON s.id = a.sale_line_id
                   WHERE s.sold_at <= :end GROUP BY a.lot_id
               ),
               remaining AS (
                   SELECT l.product_id, l.unit_cost, l.quantity - COALESCE(c.quantity, 0) AS quantity
                   FROM inventory_lots l LEFT JOIN consumed c ON c.lot_id = l.id
                   WHERE l.available_at <= :end
               )
               SELECT p.name AS product, p.sku,
                      COALESCE(SUM(r.quantity), 0) AS quantity,
                      COALESCE(SUM(r.quantity * r.unit_cost), 0) AS cost
               FROM products p LEFT JOIN remaining r ON r.product_id = p.id
               GROUP BY p.id ORDER BY p.name""",
            period,
        ).fetchall()
        products = db.execute("SELECT * FROM products ORDER BY name").fetchall()
    return {
        "period": period,
        "totals": metrics(sales),
        "by_product": grouped(sales, "product"),
        "by_platform": grouped(sales, "platform"),
        "stock_count": sum(row["quantity"] for row in stock),
        "stock_cost": sum(row["cost"] for row in stock),
        "sales": sales,
        "receipts": receipts,
        "stock": stock,
        "products": products,
    }
