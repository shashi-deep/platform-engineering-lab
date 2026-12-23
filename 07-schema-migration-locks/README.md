# 07: Schema migration locks

Tools for changing a PostgreSQL table that is in use. `ALTER TABLE ... ADD COLUMN` takes a few milliseconds,
but it needs a lock that conflicts with every query. If a slow report has the table open, the change waits for
the report, and every later query waits behind the change. One slow read turns into an outage.

- `migrate.py` runs a change with a short `lock_timeout` and tries again, so the queue never grows.
- `locktrace.py` runs a migration on an empty copy of the schema and reports what each statement locks,
  and whether it goes through the whole table while it holds that lock.

## Run it

You need [uv](https://docs.astral.sh/uv/) and a scratch PostgreSQL 18 server, for example in Docker:

```
docker run -d -p 5432:5432 -e POSTGRES_HOST_AUTH_METHOD=trust postgres:18
export DATABASE_URL=postgresql://postgres@localhost:5432/postgres
uv run python demo.py          # about a minute, drops and creates a table called orders
uv run pytest -q .
uv run python locktrace.py example/schema.sql example/migration.sql
```

## Output

From CI:

```
PostgreSQL 18.7, 2,000,000 rows, 4 clients read and 1 writes

=== 1. ADD COLUMN while a report keeps a transaction open for 5 s
                          column added   longest read   reads done
plain ALTER TABLE          after 5.0 s        5003 ms          230
with migrate.py            after 5.3 s         201 ms         3538
migrate.py needed 6 tries

=== 2. Changes that go through the whole table
                                       takes   longest read   longest write
CREATE INDEX                           0.5 s           1 ms          536 ms
  CONCURRENTLY                         0.7 s           1 ms            6 ms
ADD COLUMN with clock_timestamp()      1.7 s        1641 ms         1644 ms
  empty column, filled in batches     10.5 s          18 ms          356 ms
SET NOT NULL                           0.1 s          54 ms           54 ms
  NOT VALID, then VALIDATE             0.1 s           1 ms            1 ms
```

A `lock_timeout` does not help in the second part. It limits the wait for the lock, not the time the lock is
held. Those changes need another form of the statement, and `locktrace.py` finds them:

```
ALTER TABLE orders ADD COLUMN imported_at timestamptz DEFAULT clock_timestamp()
    orders: AccessExclusiveLock, blocks reads and writes, rewrites the table
        DANGER, blocked for as long as the table is big
ALTER TABLE orders ALTER COLUMN customer_id SET NOT NULL
    orders: AccessExclusiveLock, blocks reads and writes, reads every row
        DANGER, blocked for as long as the table is big
```

It exits 1 if there is such a statement. [migration-safe.sql](example/migration-safe.sql) reaches the same
result in steps and passes.

## How it works

- The trace does not guess from the text. It runs each statement in a transaction and reads `pg_locks` before the
  commit. A new file number means that the table was rewritten, and a higher scan counter that it was read.
  Both also show up on an empty table, so no production data is needed.
- Scan counters can still hold numbers from an earlier statement. The trace compares them before and after, and
  a test covers that.
- The pause between two tries grows and is random. It gives the waiting queries time to finish and keeps two
  migrations from meeting again.
- `migrate.py` refuses a timeout of 0, because PostgreSQL reads that as "no limit".

## Limits

- One statement per call. A migration with several changes needs one call for each, or the locks add up.
- `CREATE INDEX CONCURRENTLY` cannot run in a transaction, so it is listed as not traced. If it fails, it
  leaves an invalid index behind that has to be dropped by hand.
- The file is split at a semicolon at the end of a line. Function bodies are not supported.
- The times come from a shared CI machine. The longest write during the backfill was 356 ms, although one
  batch takes about 15 ms. The cause was not examined.
- PostgreSQL 18 is needed for `NOT NULL ... NOT VALID`. Older versions reach the same with a `CHECK` constraint.

## Other tools

[Eugene](https://github.com/kaaveland/eugene) has a `trace` command that works the same way and knows many more
cases, and [Squawk](https://github.com/sbdchd/squawk) checks the text of a migration. Both are the better choice
for a team.

Sources: [ALTER TABLE](https://www.postgresql.org/docs/18/sql-altertable.html),
[explicit locking](https://www.postgresql.org/docs/18/explicit-locking.html).
