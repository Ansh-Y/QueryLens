-- Starter sample queries for QueryLens target demo database (querylens_demo)

-- 1. Filtered lookup on unindexed status column + sort on unindexed ordered_at
SELECT id, customer_id, total_cents, ordered_at
FROM orders
WHERE status = 'paid'
ORDER BY ordered_at DESC
LIMIT 25;

-- 2. Join aggregation across customers and orders
SELECT c.country_code, COUNT(o.id) AS order_count, SUM(o.total_cents) AS gross_revenue_cents
FROM customers c
JOIN orders o ON o.customer_id = c.id
WHERE c.tier = 'enterprise'
GROUP BY c.country_code
ORDER BY gross_revenue_cents DESC;

-- 3. Product revenue breakdown via order_items
SELECT p.category, SUM(oi.line_total_cents) AS category_revenue_cents
FROM order_items oi
JOIN products p ON p.id = oi.product_id
WHERE p.is_active = TRUE
GROUP BY p.category;
