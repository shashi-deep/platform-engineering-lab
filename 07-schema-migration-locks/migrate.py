"""Run one schema change without letting it hold up the queue for the table.

A statement that waits for a lock also blocks everything that arrives after it. So it waits for a
short time, gives up, and tries again later.
"""

import random
import time
from collections.abc import Callable

import psycopg


class GaveUpError(RuntimeError):
    pass


def run(
    db: psycopg.Connection,
    statement: str,
    *,
    lock_timeout_ms: int = 200,
    tries: int = 30,
    longest_pause: float = 5.0,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Return the number of tries it took. Any error other than the lock timeout is raised.

    `lock_timeout_ms` is the longest time that other queries wait because of one try.
    """
    if lock_timeout_ms < 1:
        raise ValueError("a lock_timeout of 0 means no limit")
    for attempt in range(1, tries + 1):
        try:
            with db.transaction():
                db.execute(f"SET LOCAL lock_timeout = {int(lock_timeout_ms)}")
                db.execute(statement)
            return attempt
        except psycopg.errors.LockNotAvailable:
            if attempt < tries:
                # The pauses let the queue drain, and the jitter keeps two migrations apart.
                sleep(random.uniform(0.5, 1) * min(longest_pause, 0.1 * 2**attempt))
    raise GaveUpError(f"no lock after {tries} tries: {statement}")
