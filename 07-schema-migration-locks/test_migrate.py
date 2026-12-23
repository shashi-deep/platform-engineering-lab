"""The runner without a server: a connection that refuses the lock a given number of times."""

from contextlib import nullcontext

import migrate
import psycopg
import pytest


class Busy:
    def __init__(self, refusals: int, error=psycopg.errors.LockNotAvailable):
        self.refusals, self.error, self.sent = refusals, error, []

    def transaction(self):
        return nullcontext()

    def execute(self, query: str):
        self.sent.append(query)
        if query.startswith("ALTER") and self.refusals:
            self.refusals -= 1
            raise self.error()


def test_it_tries_again_after_a_refused_lock_and_pauses_in_between():
    db, pauses = Busy(refusals=3), []
    assert migrate.run(db, "ALTER TABLE t ADD c int", sleep=pauses.append) == 4
    assert len(pauses) == 3


def test_every_try_sets_the_timeout_first():
    db = Busy(refusals=1)
    migrate.run(db, "ALTER TABLE t ADD c int", lock_timeout_ms=150, sleep=lambda _: None)
    assert db.sent == ["SET LOCAL lock_timeout = 150", "ALTER TABLE t ADD c int"] * 2


def test_it_gives_up_with_a_clear_error_and_no_last_pause():
    pauses = []
    with pytest.raises(migrate.GaveUpError, match="after 3 tries"):
        migrate.run(Busy(refusals=99), "ALTER TABLE t ADD c int", tries=3, sleep=pauses.append)
    assert len(pauses) == 2


def test_pauses_grow_up_to_the_limit():
    pauses = []
    with pytest.raises(migrate.GaveUpError):
        migrate.run(
            Busy(refusals=99), "ALTER TABLE t", tries=12, longest_pause=2, sleep=pauses.append
        )
    assert pauses[0] <= 0.2
    assert all(1 <= pause <= 2 for pause in pauses[-5:])


def test_other_errors_are_not_retried():
    db = Busy(refusals=1, error=psycopg.errors.UndefinedTable)
    with pytest.raises(psycopg.errors.UndefinedTable):
        migrate.run(db, "ALTER TABLE t ADD c int", sleep=lambda _: pytest.fail("no retry"))


def test_a_timeout_of_zero_is_refused_because_it_means_no_limit():
    with pytest.raises(ValueError, match="no limit"):
        migrate.run(Busy(refusals=0), "ALTER TABLE t ADD c int", lock_timeout_ms=0)
