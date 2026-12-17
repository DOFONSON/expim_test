import sqlite3
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import date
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
    limit = date.today()
    if date.fromisoformat(day) > limit:
        raise PostingError(f"Дата операции не может быть позже сегодняшнего дня ({limit:%d.%m.%Y}).")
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
        if not db.execute("SELECT 1 FROM products LIMIT 1").fetchone():
            seed_original_demo(db)
        seed_extended_demo(db)


def seed_original_demo(db):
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


def seed_extended_demo(db):
    accounts = {
        row["platform"]: row["id"]
        for row in db.execute(
            """SELECT id, platform FROM marketplace_accounts
               WHERE (platform = 'Ozon' AND external_account_id = 'ozon-demo')
                  OR (platform = 'Wildberries' AND external_account_id = 'wb-demo')"""
        )
    }
    if accounts.keys() != {"Ozon", "Wildberries"}:
        return
    examples = [
        ("EXP-THERMOS", "Термос",
         [("2027-01-05", "2026-12-08", 3, 80_000), ("2027-01-19", "2026-12-09", 4, 95_000)],
         [("Ozon", "2027-01-22", "2026-12-10", 4, 150_000, (45_000, 15_000, 10_000)),
          ("Wildberries", "2027-02-05", "2026-12-11", 2, 145_000, (24_000, 8_000, 6_000))]),
        ("EXP-LAMP", "Настольная лампа",
         [("2027-01-26", "2026-12-10", 2, 120_000), ("2027-02-08", "2026-12-12", 3, 150_000)],
         [("Wildberries", "2027-02-10", "2026-12-13", 3, 210_000, (50_000, 15_000, 12_000)),
          ("Ozon", "2027-03-12", "2026-12-16", 1, 180_000, (20_000, 9_000, 5_000))]),
        ("EXP-ORGANIZER", "Органайзер",
         [("2027-02-18", "2026-12-13", 5, 35_000), ("2027-03-02", "2026-12-14", 3, 42_500)],
         [("Ozon", "2027-03-10", "2026-12-15", 6, 70_000, (28_000, 12_000, 9_000)),
          ("Wildberries", "2027-03-18", "2026-12-17", 2, 68_000, (14_000, 7_000, 3_000))]),
    ]
    for sku, name, receipts, sales in examples:
        existing = db.execute("SELECT id FROM products WHERE sku = ?", (sku,)).fetchone()
        if existing:
            move_demo_entries(db, existing["id"], accounts, receipts, sales)
            continue
        product_id = db.execute("INSERT INTO products (sku, name) VALUES (?, ?)", (sku, name)).lastrowid
        db.executemany(
            "INSERT INTO marketplace_skus (account_id, product_id, external_sku) VALUES (?, ?, ?)",
            [(account_id, product_id, f"{platform}-{sku}") for platform, account_id in accounts.items()],
        )
        for _, day, quantity, unit_cost in receipts:
            insert_receipt(db, product_id, day, quantity, unit_cost)
        for platform, _, day, quantity, unit_price, expenses in sales:
            insert_sale(db, product_id, platform, day, quantity, unit_price, expenses)
        rebuild_fifo(db, product_id)


def move_demo_entries(db, product_id, accounts, receipts, sales):
    changed = False
    for previous, day, quantity, cost in receipts:
        receipt = db.execute(
            """SELECT id FROM receipt_lines
               WHERE product_id = ? AND received_at = ? AND quantity = ? AND unit_cost = ?
               ORDER BY id LIMIT 1""",
            (product_id, previous, quantity, cost),
        ).fetchone()
        if receipt:
            db.execute("UPDATE receipt_lines SET received_at = ? WHERE id = ?", (day, receipt["id"]))
            db.execute("UPDATE inventory_lots SET available_at = ? WHERE receipt_line_id = ?", (day, receipt["id"]))
            changed = True
    for platform, previous, day, quantity, price, _ in sales:
        sale = db.execute(
            """SELECT s.id FROM sale_lines s JOIN marketplace_skus sku ON sku.id = s.marketplace_sku_id
               WHERE sku.product_id = ? AND sku.account_id = ?
                 AND s.sold_at = ? AND s.quantity = ? AND s.unit_price = ?
               ORDER BY s.id LIMIT 1""",
            (product_id, accounts[platform], previous, quantity, price),
        ).fetchone()
        if sale:
            db.execute("UPDATE sale_lines SET sold_at = ? WHERE id = ?", (day, sale["id"]))
            db.execute("UPDATE financial_operations SET posted_at = ? WHERE sale_line_id = ?", (day, sale["id"]))
            changed = True
    if changed:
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
