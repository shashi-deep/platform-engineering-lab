"""Run a migration on an empty copy of the schema and report what each statement locks and reads.

    python locktrace.py schema.sql migration.sql      (DATABASE_URL points to any scratch server)

It creates a database for this, and drops it afterwards. Exit code 1 means that a statement keeps
other queries out while it does work that grows with the table.
"""

import os
import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg import sql

SCRATCH = "migration_trace"
BLOCKS_READS = {"AccessExclusiveLock"}
BLOCKS_WRITES = BLOCKS_READS | {"ShareLock", "ShareRowExclusiveLock", "ExclusiveLock"}
STRENGTH = [
    "AccessShareLock",
    "RowShareLock",
    "RowExclusiveLock",
    "ShareUpdateExclusiveLock",
    "ShareLock",
    "ShareRowExclusiveLock",
    "ExclusiveLock",
    "AccessExclusiveLock",
]

TABLES = """
    SELECT c.relname, pg_relation_filenode(c.oid), coalesce(s.seq_scan, 0)
    FROM pg_class c LEFT JOIN pg_stat_xact_user_tables s ON s.relid = c.oid
    WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace
"""
LOCKS = """
    SELECT c.relname, l.mode
    FROM pg_locks l JOIN pg_class c ON c.oid = l.relation
    WHERE l.pid = pg_backend_pid() AND l.granted
      AND c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace
"""


@dataclass
class Finding:
    statement: str
    table: str
    lock: str
    work: str  # "rewrites the table", "reads every row" or "" for a change of the catalogue only

    @property
    def blocks(self) -> str:
        if self.lock in BLOCKS_READS:
            return "reads and writes"
        return "writes" if self.lock in BLOCKS_WRITES else "nothing"

    @property
    def dangerous(self) -> bool:
        return bool(self.work) and self.blocks != "nothing"

    @property
    def advice(self) -> str:
        if self.dangerous:
            return "DANGER, blocked for as long as the table is big"
        if self.blocks != "nothing":
            return "short, but needs a lock_timeout"
        return "ok"


def statements(text: str) -> list[str]:
    """Split at the semicolon that ends a line. That is enough for migrations without functions."""
    lines = [line for line in text.splitlines() if not line.lstrip().startswith("--")]
    parts = "\n".join(lines).split(";\n")
    return [clean for part in parts if (clean := part.strip().removesuffix(";").strip())]


def trace(db: psycopg.Connection, statement: str) -> list[Finding]:
    """Run one statement in a transaction, and look before the commit."""
    with db.transaction():
        before = {name: (node, scans) for name, node, scans in db.execute(TABLES)}
        db.execute(statement)
        locks: dict[str, str] = {}
        for table, mode in db.execute(LOCKS).fetchall():
            locks[table] = max(mode, locks.get(table, mode), key=STRENGTH.index)
        after = {name: (node, scans) for name, node, scans in db.execute(TABLES)}
    findings = []
    for table, lock in sorted(locks.items()):
        if table not in before:
            continue  # created by this statement, so nobody else can be waiting for it
        if table not in after:
            continue  # dropped
        (old_node, old_scans), (node, scans) = before[table], after[table]
        work = "reads every row" if scans > old_scans else ""
        if node != old_node:
            work = "rewrites the table"
        findings.append(Finding(statement, table, lock, work))
    return findings


def trace_files(url: str, schema: Path, migration: Path) -> list[Finding | str]:
    """Findings, and as plain text the statements that cannot run in a transaction."""
    scratch = sql.Identifier(SCRATCH)
    found: list[Finding | str] = []
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(scratch))
        admin.execute(sql.SQL("CREATE DATABASE {}").format(scratch))
        try:
            with psycopg.connect(url, dbname=SCRATCH, autocommit=True) as db:
                db.execute(schema.read_text("utf-8"))
                for statement in statements(migration.read_text("utf-8")):
                    try:
                        found += trace(db, statement)
                    except psycopg.errors.ActiveSqlTransaction:
                        db.execute(statement)  # still run it, because later ones may need it
                        found.append(statement)
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(scratch))
    return found


def report(found: list[Finding | str]) -> str:
    lines, last = [], None
    for item in found:
        statement = item if isinstance(item, str) else item.statement
        if statement != last:
            lines.append(" ".join(statement.split()))
            last = statement
        if isinstance(item, str):
            lines.append("    not traced, it cannot run in a transaction")
            continue
        detail = [f"{item.table}: {item.lock}", f"blocks {item.blocks}", item.work]
        lines += ["    " + ", ".join(filter(None, detail)), f"        {item.advice}"]
    return "\n".join(lines)


def main() -> int:
    schema, migration = map(Path, sys.argv[1:])
    found = trace_files(os.environ["DATABASE_URL"], schema, migration)
    print(report(found))
    return any(isinstance(item, Finding) and item.dangerous for item in found)


if __name__ == "__main__":
    sys.exit(main())
