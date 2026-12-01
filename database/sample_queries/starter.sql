-- Verified sample queries for QueryLens Controlled Demo DB (querylens_demo: 50k/20k/100k/500k)

-- 1. Sequential Scan + Sort + Limit (unindexed status & total_cents)
SELECT id, customer_id, total_cents, ordered_at
FROM orders
WHERE status = 'paid'
ORDER BY total_cents DESC
LIMIT 25;

-- 2. Index Scan on customers_email_key
SELECT id, email, full_name, tier
FROM customers
WHERE email = 'customer_42@example.com';

-- 3. Nested Loop Join (selective customer_id lookup + order_items index scan)
SELECT o.id, o.total_cents, oi.product_id, oi.quantity
FROM orders o
JOIN order_items oi ON oi.order_id = o.id
WHERE o.customer_id = 42;

-- 4. Hash Join + Aggregation + Sort across customers and orders
SELECT c.country_code, COUNT(o.id) AS order_count, SUM(o.total_cents) AS revenue_cents
FROM customers c
JOIN orders o ON o.customer_id = c.id
WHERE c.tier = 'enterprise'
GROUP BY c.country_code
ORDER BY revenue_cents DESC;

-- 5. Aggregation + Sort across products
SELECT category, COUNT(*) AS product_count, AVG(unit_price_cents) AS avg_price_cents
FROM products
WHERE is_active = TRUE
GROUP BY category
ORDER BY product_count DESC;

-- 6. CTE + Subquery Scan + Hash Join + Top-N Sort
WITH top_customers AS (
    SELECT customer_id, SUM(total_cents) AS spend
    FROM orders
    GROUP BY customer_id
    HAVING SUM(total_cents) > 500000
)
SELECT c.email, t.spend
FROM customers c
JOIN top_customers t ON t.customer_id = c.id
ORDER BY t.spend DESC
LIMIT 20;
