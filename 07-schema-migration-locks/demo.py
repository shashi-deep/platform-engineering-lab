"""Schema changes on a table that is in use, and how long they hold up other queries.

    DATABASE_URL=postgresql://postgres@localhost/postgres python demo.py

A table called `orders` in that database is dropped and created again.
"""

import os
import sys
import threading
import time
from pathlib import Path

import locktrace
import migrate
import psycopg
from traffic import Traffic

HERE = Path(__file__).resolve().parent
URL = os.environ.get("DATABASE_URL", "")
ROWS = 2_000_000
REPORT_SECONDS = 5


def fresh_table(db: psycopg.Connection) -> None:
    db.execute("DROP TABLE IF EXISTS orders")
    db.execute(
        "CREATE TABLE orders (id bigint PRIMARY KEY, customer_id bigint, total int NOT NULL)"
    )
    db.execute(f"INSERT INTO orders SELECT n, mod(n, 5000), 0 FROM generate_series(1, {ROWS}) n")
    db.execute("VACUUM ANALYZE orders")


def report_query(opened: threading.Event) -> None:
    """A slow report. It only reads, and its transaction stays open for a while."""
    with psycopg.connect(URL) as db:
        db.execute("SELECT count(*) FROM orders WHERE id < 100")
        opened.set()
        time.sleep(REPORT_SECONDS)


def behind_a_report(change) -> tuple[float, float, int]:
    """Seconds until the change was in, longest read in ms, and reads during those seconds."""
    opened = threading.Event()
    report = threading.Thread(target=report_query, args=(opened,))
    with psycopg.connect(URL, autocommit=True) as db, Traffic(URL, ROWS) as traffic:
        report.start()
        opened.wait()
        del traffic.reads[:]
        start = time.perf_counter()
        change(db)
        seconds = time.perf_counter() - start
        time.sleep(0.3)  # let the queries that waited come back
        reads = list(traffic.reads)
    report.join()
    return seconds, max(reads) * 1000, len(reads)


def backfill(db: psycopg.Connection, batch: int = 5_000) -> None:
    db.execute("ALTER TABLE orders ADD COLUMN IF NOT EXISTS imported_at timestamptz")
    for low in range(1, ROWS + 1, batch):
        db.execute(
            "UPDATE orders SET imported_at = clock_timestamp() WHERE id >= %s AND id < %s",
            (low, low + batch),
        )
        time.sleep(0.01)  # leaves room for the other clients


def execute(*statements: str):
    def change(db: psycopg.Connection) -> None:
        for statement in statements:
            db.execute(statement)

    return change


CHANGES = {
    "CREATE INDEX": execute("CREATE INDEX by_customer ON orders (customer_id)"),
    "  CONCURRENTLY": execute("CREATE INDEX CONCURRENTLY by_customer ON orders (customer_id)"),
    "ADD COLUMN with clock_timestamp()": execute(
        "ALTER TABLE orders ADD COLUMN imported_at timestamptz DEFAULT clock_timestamp()"
    ),
    "  empty column, filled in batches": backfill,
    "SET NOT NULL": execute("ALTER TABLE orders ALTER COLUMN customer_id SET NOT NULL"),
    "  NOT VALID, then VALIDATE": execute(
        "ALTER TABLE orders ADD CONSTRAINT known NOT NULL customer_id NOT VALID",
        "ALTER TABLE orders VALIDATE CONSTRAINT known",
    ),
}


def main() -> None:
    with psycopg.connect(URL, autocommit=True) as db:
        version = db.execute("SHOW server_version").fetchone()[0]
        print(f"PostgreSQL {version}, {ROWS:,} rows, 4 clients read and 1 writes\n")

        print(f"=== 1. ADD COLUMN while a report keeps a transaction open for {REPORT_SECONDS} s")
        print(f"{'':<24}{'column added':>14}{'longest read':>15}{'reads done':>13}")
        tries = []
        for title, change in (
            ("plain ALTER TABLE", execute("ALTER TABLE orders ADD COLUMN note text")),
            (
                "with migrate.py",
                lambda db: tries.append(migrate.run(db, "ALTER TABLE orders ADD COLUMN note text")),
            ),
        ):
            fresh_table(db)
            seconds, longest, reads = behind_a_report(change)
            print(f"{title:<24}{f'after {seconds:.1f} s':>14}{longest:>12.0f} ms{reads:>13}")
        print(f"migrate.py needed {tries[0]} tries")

        print("\n=== 2. Changes that go through the whole table")
        print(f"{'':<36}{'takes':>8}{'longest read':>15}{'longest write':>16}")
        for title, change in CHANGES.items():
            fresh_table(db)
            with Traffic(URL, ROWS) as traffic:
                time.sleep(0.2)
                del traffic.reads[:], traffic.writes[:]
                start = time.perf_counter()
                change(db)
                seconds = time.perf_counter() - start
                time.sleep(0.2)
            read, write = max(traffic.reads) * 1000, max(traffic.writes) * 1000
            print(f"{title:<36}{seconds:>6.1f} s{read:>12.0f} ms{write:>13.0f} ms")
        db.execute("DROP TABLE orders")

    for name in ("migration.sql", "migration-safe.sql"):
        print(f"\n=== 3. locktrace.py example/{name}")
        found = locktrace.trace_files(URL, HERE / "example" / "schema.sql", HERE / "example" / name)
        print(locktrace.report(found))


if __name__ == "__main__":
    sys.exit("set DATABASE_URL to a scratch PostgreSQL server") if not URL else main()
