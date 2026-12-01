-- Deterministic smoke seed for querylens_demo (Phase 1 starter dataset).
-- Phase 4 expands this with a reproducible 100k orders / 50k customers / 500k order_items / 20k products generator.

INSERT INTO customers (email, full_name, country_code, tier, created_at)
SELECT
    'customer_' || g || '@example.com',
    'Customer ' || g,
    (ARRAY['US', 'IN', 'GB', 'DE', 'CA'])[1 + (g % 5)],
    (ARRAY['free', 'standard', 'pro', 'enterprise'])[1 + (g % 4)],
    NOW() - ((g % 365) || ' days')::INTERVAL
FROM generate_series(1, 200) AS g
ON CONFLICT (email) DO NOTHING;

INSERT INTO products (sku, name, category, unit_price_cents, is_active, created_at)
SELECT
    'SKU-' || LPAD(g::TEXT, 5, '0'),
    'Product ' || g,
    (ARRAY['database', 'compute', 'storage', 'networking', 'observability'])[1 + (g % 5)],
    500 + ((g * 137) % 25000),
    (g % 10 <> 0),
    NOW() - ((g % 180) || ' days')::INTERVAL
FROM generate_series(1, 100) AS g
ON CONFLICT (sku) DO NOTHING;

INSERT INTO orders (customer_id, status, total_cents, ordered_at)
SELECT
    1 + ((g * 7) % 200),
    (ARRAY['pending', 'paid', 'shipped', 'delivered', 'cancelled'])[1 + (g % 5)],
    1000 + ((g * 313) % 100000),
    NOW() - ((g % 120) || ' days')::INTERVAL
FROM generate_series(1, 500) AS g
ON CONFLICT DO NOTHING;

INSERT INTO order_items (order_id, product_id, quantity, line_total_cents)
SELECT
    1 + ((g * 3) % 500),
    1 + ((g * 11) % 100),
    1 + (g % 5),
    500 * (1 + (g % 5))
FROM generate_series(1, 1200) AS g
ON CONFLICT DO NOTHING;

ANALYZE customers;
ANALYZE products;
ANALYZE orders;
ANALYZE order_items;
