-- Looks harmless in a review. Two of these keep queries out while they go through the whole table.
ALTER TABLE orders ADD COLUMN note text;
ALTER TABLE orders ADD COLUMN currency text DEFAULT 'EUR';
ALTER TABLE orders ADD COLUMN imported_at timestamptz DEFAULT clock_timestamp();
ALTER TABLE orders ALTER COLUMN customer_id SET NOT NULL;
ALTER TABLE orders ADD FOREIGN KEY (customer_id) REFERENCES customers (id);
