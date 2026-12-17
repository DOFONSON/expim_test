-- Одна строка на продажу. Финансовые операции и списания FIFO
-- агрегируются отдельно, поэтому несколько строк каждого типа не умножают суммы.
WITH period_sales AS (
    SELECT * FROM sale_lines WHERE sold_at BETWEEN :start AND :end
),
finance AS (
    SELECT
        f.sale_line_id,
        SUM(CASE WHEN f.kind = 'revenue' THEN f.amount ELSE 0 END) AS revenue,
        SUM(CASE WHEN f.kind = 'commission' THEN -f.amount ELSE 0 END) AS commission,
        SUM(CASE WHEN f.kind = 'logistics' THEN -f.amount ELSE 0 END) AS logistics,
        SUM(CASE WHEN f.kind = 'advertising' THEN -f.amount ELSE 0 END) AS advertising
    FROM financial_operations f
    JOIN period_sales s ON s.id = f.sale_line_id
    GROUP BY f.sale_line_id
),
fifo AS (
    SELECT a.sale_line_id, SUM(a.quantity * l.unit_cost) AS cogs
    FROM fifo_allocations a
    JOIN period_sales s ON s.id = a.sale_line_id
    JOIN inventory_lots l ON l.id = a.lot_id
    GROUP BY a.sale_line_id
)
SELECT
    s.id, s.sold_at, s.quantity, s.unit_price,
    p.name AS product, m.platform,
    COALESCE(f.revenue, 0) AS revenue,
    COALESCE(f.commission, 0) AS commission,
    COALESCE(f.logistics, 0) AS logistics,
    COALESCE(f.advertising, 0) AS advertising,
    COALESCE(c.cogs, 0) AS cogs
FROM period_sales s
JOIN marketplace_skus sku ON sku.id = s.marketplace_sku_id
JOIN marketplace_accounts m ON m.id = sku.account_id
JOIN products p ON p.id = sku.product_id
LEFT JOIN finance f ON f.sale_line_id = s.id
LEFT JOIN fifo c ON c.sale_line_id = s.id
ORDER BY s.sold_at DESC, s.id DESC;
