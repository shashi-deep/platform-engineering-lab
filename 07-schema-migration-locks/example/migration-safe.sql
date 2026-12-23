-- The same result in steps. Old rows get their imported_at from a backfill in batches.
ALTER TABLE orders ADD COLUMN note text;
ALTER TABLE orders ADD COLUMN currency text DEFAULT 'EUR';
ALTER TABLE orders ADD COLUMN imported_at timestamptz;
ALTER TABLE orders ALTER COLUMN imported_at SET DEFAULT clock_timestamp();
ALTER TABLE orders ADD CONSTRAINT customer_known NOT NULL customer_id NOT VALID;
ALTER TABLE orders VALIDATE CONSTRAINT customer_known;
ALTER TABLE orders ADD CONSTRAINT customer_exists
    FOREIGN KEY (customer_id) REFERENCES customers (id) NOT VALID;
ALTER TABLE orders VALIDATE CONSTRAINT customer_exists;
CREATE INDEX CONCURRENTLY orders_customer ON orders (customer_id);
