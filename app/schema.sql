CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS marketplace_accounts (
    id INTEGER PRIMARY KEY,
    platform TEXT NOT NULL,
    external_account_id TEXT NOT NULL,
    UNIQUE (platform, external_account_id)
);

CREATE TABLE IF NOT EXISTS marketplace_skus (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES marketplace_accounts(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    external_sku TEXT NOT NULL,
    UNIQUE (account_id, external_sku),
    UNIQUE (account_id, product_id)
);

CREATE TABLE IF NOT EXISTS receipt_lines (
    id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES products(id),
    received_at TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_cost INTEGER NOT NULL CHECK (unit_cost >= 0)
);

CREATE TABLE IF NOT EXISTS inventory_lots (
    id INTEGER PRIMARY KEY,
    receipt_line_id INTEGER NOT NULL UNIQUE REFERENCES receipt_lines(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    available_at TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_cost INTEGER NOT NULL CHECK (unit_cost >= 0)
);

CREATE TABLE IF NOT EXISTS sale_lines (
    id INTEGER PRIMARY KEY,
    marketplace_sku_id INTEGER NOT NULL REFERENCES marketplace_skus(id),
    sold_at TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price INTEGER NOT NULL CHECK (unit_price >= 0)
);

CREATE TABLE IF NOT EXISTS fifo_allocations (
    sale_line_id INTEGER NOT NULL REFERENCES sale_lines(id),
    lot_id INTEGER NOT NULL REFERENCES inventory_lots(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (sale_line_id, lot_id)
);

CREATE TABLE IF NOT EXISTS financial_operations (
    id INTEGER PRIMARY KEY,
    sale_line_id INTEGER NOT NULL REFERENCES sale_lines(id),
    posted_at TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('revenue', 'commission', 'logistics', 'advertising')),
    amount INTEGER NOT NULL,
    CHECK ((kind = 'revenue' AND amount >= 0) OR (kind <> 'revenue' AND amount <= 0))
);

CREATE INDEX IF NOT EXISTS lots_by_product ON inventory_lots (product_id, available_at, id);
CREATE INDEX IF NOT EXISTS sales_by_day ON sale_lines (sold_at, id);
CREATE INDEX IF NOT EXISTS allocations_by_lot ON fifo_allocations (lot_id);
CREATE INDEX IF NOT EXISTS finance_by_sale ON financial_operations (sale_line_id, posted_at);

CREATE TRIGGER IF NOT EXISTS receipts_reject_future_dates
BEFORE INSERT ON receipt_lines
WHEN NEW.received_at > date('now', 'localtime')
BEGIN
    SELECT RAISE(ABORT, 'Receipt date cannot be later than today');
END;

CREATE TRIGGER IF NOT EXISTS sales_reject_future_dates
BEFORE INSERT ON sale_lines
WHEN NEW.sold_at > date('now', 'localtime')
BEGIN
    SELECT RAISE(ABORT, 'Sale date cannot be later than today');
END;
