"""Tests against a real server. They need DATABASE_URL and are skipped without it."""

import os
import threading
import time
from pathlib import Path

import locktrace
import migrate
import psycopg
import pytest

URL = os.environ.get("DATABASE_URL", "")
EXAMPLE = Path(__file__).parent / "example"
pytestmark = pytest.mark.skipif(not URL, reason="needs PostgreSQL, set DATABASE_URL")


@pytest.fixture
def db():
    with psycopg.connect(URL, autocommit=True) as connection:
        connection.execute("DROP TABLE IF EXISTS migrate_test")
        connection.execute("CREATE TABLE migrate_test (id int)")
        yield connection
        connection.execute("DROP TABLE migrate_test")


def seconds_for_a_read_during(change) -> float:
    """Start `change` while another transaction holds the table, then time a SELECT."""
    with psycopg.connect(URL) as report, psycopg.connect(URL, autocommit=True) as reader:
        report.execute("SELECT * FROM migrate_test")
        thread = threading.Thread(target=change)
        thread.start()
        time.sleep(0.5)
        threading.Timer(2, report.commit).start()
        start = time.perf_counter()
        reader.execute("SELECT * FROM migrate_test")
        seconds = time.perf_counter() - start
        thread.join()
    return seconds


def test_a_plain_alter_blocks_a_read_that_arrives_later(db):
    change = "ALTER TABLE migrate_test ADD COLUMN note text"
    assert seconds_for_a_read_during(lambda: db.execute(change)) > 1.5


def test_the_runner_does_not_and_still_gets_the_change_in(db):
    change = "ALTER TABLE migrate_test ADD COLUMN note text"
    assert seconds_for_a_read_during(lambda: migrate.run(db, change, longest_pause=0.5)) < 0.4
    assert db.execute("SELECT note FROM migrate_test").fetchall() == []


def dangerous(name: str) -> list[str]:
    found = locktrace.trace_files(URL, EXAMPLE / "schema.sql", EXAMPLE / name)
    return [item.statement for item in found if not isinstance(item, str) and item.dangerous]


def test_the_trace_finds_the_statements_that_grow_with_the_table():
    found = "\n".join(dict.fromkeys(dangerous("migration.sql")))
    assert "clock_timestamp" in found
    assert "SET NOT NULL" in found
    assert "FOREIGN KEY" in found
    assert "note text" not in found
    assert "'EUR'" not in found


def test_the_safe_version_has_none():
    assert dangerous("migration-safe.sql") == []


def test_a_rewrite_is_seen_on_an_empty_table(db):
    (finding,) = locktrace.trace(db, "ALTER TABLE migrate_test ALTER COLUMN id TYPE bigint")
    assert finding.work == "rewrites the table"
    assert finding.dangerous


def test_a_scan_in_one_statement_is_not_blamed_on_the_next(db):
    db.execute("INSERT INTO migrate_test VALUES (1)")
    locktrace.trace(db, "ALTER TABLE migrate_test ALTER COLUMN id SET NOT NULL")
    (finding,) = locktrace.trace(db, "ALTER TABLE migrate_test ADD COLUMN note text")
    assert finding.work == ""


def test_the_scratch_database_is_gone_after_a_broken_migration(tmp_path):
    broken = tmp_path / "broken.sql"
    broken.write_text("ALTER TABLE missing ADD COLUMN x int;\n")
    with pytest.raises(psycopg.errors.UndefinedTable):
        locktrace.trace_files(URL, EXAMPLE / "schema.sql", broken)
    with psycopg.connect(URL) as db:
        names = [name for (name,) in db.execute("SELECT datname FROM pg_database")]
    assert locktrace.SCRATCH not in names
