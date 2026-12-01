-- Deterministic benchmark dataset for querylens_demo:
--   50,000 customers
--   20,000 products
--  100,000 orders
--  500,000 order_items
--
-- Idempotent: if all four tables already match exact benchmark row counts, no work is done.

DO $$
DECLARE
    c_count BIGINT;
    p_count BIGINT;
    o_count BIGINT;
    oi_count BIGINT;
BEGIN
    SELECT count(*) INTO c_count FROM customers;
    SELECT count(*) INTO p_count FROM products;
    SELECT count(*) INTO o_count FROM orders;
    SELECT count(*) INTO oi_count FROM order_items;

    IF c_count = 50000 AND p_count = 20000 AND o_count = 100000 AND oi_count = 500000 THEN
        RAISE NOTICE 'Benchmark dataset already present (50k/20k/100k/500k). Skipping re-seed.';
        RETURN;
    END IF;

    TRUNCATE TABLE order_items, orders, products, customers RESTART IDENTITY CASCADE;

    INSERT INTO customers (email, full_name, country_code, tier, created_at)
    SELECT
        'customer_' || g || '@example.com',
        'Customer ' || g,
        (ARRAY['US', 'IN', 'GB', 'DE', 'CA', 'FR', 'JP', 'AU'])[1 + (g % 8)],
        (ARRAY['free', 'standard', 'pro', 'enterprise'])[1 + (g % 4)],
        TIMESTAMPTZ '2025-01-01 00:00:00+00' + ((g % 365) || ' days')::INTERVAL
    FROM generate_series(1, 50000) AS g;

    INSERT INTO products (sku, name, category, unit_price_cents, is_active, created_at)
    SELECT
        'SKU-' || LPAD(g::TEXT, 6, '0'),
        'Product ' || g,
        (ARRAY['database', 'compute', 'storage', 'networking', 'observability', 'security'])[1 + (g % 6)],
        500 + ((g * 137) % 50000),
        (g % 10 <> 0),
        TIMESTAMPTZ '2025-01-01 00:00:00+00' + ((g % 180) || ' days')::INTERVAL
    FROM generate_series(1, 20000) AS g;

    INSERT INTO orders (customer_id, status, total_cents, ordered_at)
    SELECT
        1 + ((g * 7919) % 50000),
        (ARRAY['pending', 'paid', 'shipped', 'delivered', 'cancelled'])[1 + (g % 5)],
        1000 + ((g * 313) % 250000),
        TIMESTAMPTZ '2025-06-01 00:00:00+00' + ((g % 180) || ' days')::INTERVAL + ((g % 86400) || ' seconds')::INTERVAL
    FROM generate_series(1::BIGINT, 100000::BIGINT) AS g;

    INSERT INTO order_items (order_id, product_id, quantity, line_total_cents)
    SELECT
        1 + ((g - 1) % 100000),
        1 + ((g * 104729) % 20000),
        1 + (g % 5),
        (500 + ((g * 137) % 50000)) * (1 + (g % 5))
    FROM generate_series(1::BIGINT, 500000::BIGINT) AS g;
END
$$;

ANALYZE customers;
ANALYZE products;
ANALYZE orders;
ANALYZE order_items;
