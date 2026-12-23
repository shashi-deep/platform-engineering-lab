"""Clients that read and write one row at a time, and remember how long each query took."""

import random
import threading
import time

import psycopg


class Traffic:
    """Use as a context manager. `reads` and `writes` hold the seconds each query took."""

    def __init__(self, url: str, rows: int, readers: int = 4, writers: int = 1):
        self.url, self.rows = url, rows
        self.reads: list[float] = []
        self.writes: list[float] = []
        self.stop = threading.Event()
        read = "SELECT total FROM orders WHERE id = %s"
        write = "UPDATE orders SET total = total + 1 WHERE id = %s"
        jobs = [(read, self.reads)] * readers + [(write, self.writes)] * writers
        self.threads = [threading.Thread(target=self.client, args=job) for job in jobs]

    def client(self, query: str, times: list[float]) -> None:
        with psycopg.connect(self.url, autocommit=True) as db:
            while not self.stop.is_set():
                start = time.perf_counter()
                db.execute(query, (random.randint(1, self.rows),))
                times.append(time.perf_counter() - start)
                time.sleep(0.005)

    def __enter__(self):
        for thread in self.threads:
            thread.start()
        while not (self.reads and self.writes):
            time.sleep(0.01)
        return self

    def __exit__(self, *_):
        self.stop.set()
        for thread in self.threads:
            thread.join()
