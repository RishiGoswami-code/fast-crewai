#!/usr/bin/env python3
"""Measure FTS5 search throughput when threads share one AcceleratedSQLiteWrapper.

Needs the Rust extension. Build it with `maturin develop --release` before comparing numbers.
"""

import argparse
import gc
import os
import platform
import statistics
import tempfile
import threading
import time
from pathlib import Path

from fast_crewai.database import AcceleratedSQLiteWrapper

WORDS = ("deploy", "billing", "staging", "report", "support", "roadmap", "release", "credentials")


def no_fallback(*args, **kwargs):
    raise RuntimeError("a call fell back to Python, so this would not measure the Rust path")


def open_database(path: Path, rows: int, pool_size: int) -> AcceleratedSQLiteWrapper:
    db = AcceleratedSQLiteWrapper(str(path), pool_size=pool_size, use_rust=True)
    if db.implementation != "rust":
        raise SystemExit("The Rust extension is not available.")
    for name in ("_python_save_memory", "_python_search_memories", "_python_execute_query"):
        setattr(db, name, no_fallback)
    insert = (
        "INSERT INTO long_term_memories (task_description, metadata, datetime, score) "
        "VALUES (:task, '{}', '2026-01-01T00:00:00', 1.0)"
    )
    db.execute_batch(
        [
            (insert, {":task": " ".join(WORDS[(i * k + k) % len(WORDS)] for k in range(1, 6))})
            for i in range(rows)
        ]
    )
    return db


def searches_per_second(db: AcceleratedSQLiteWrapper, threads: int, seconds: float) -> float:
    """Search from all threads for a fixed time and return the combined throughput."""
    counts = [0] * threads
    errors: list = []
    start = threading.Barrier(threads + 1)
    stop = threading.Event()

    def work(index: int) -> None:
        try:
            start.wait()
            while not stop.is_set():
                db.search_memories_fts(WORDS[counts[index] % len(WORDS)], limit=10)
                counts[index] += 1
        except Exception as error:
            errors.append(error)

    workers = [threading.Thread(target=work, args=(i,)) for i in range(threads)]
    for worker in workers:
        worker.start()
    start.wait()
    began = time.perf_counter()
    time.sleep(seconds)
    stop.set()
    for worker in workers:
        worker.join()
    elapsed = time.perf_counter() - began
    if errors or not db._use_rust:
        raise SystemExit(f"The run is not valid: {errors[:1] or 'switched to Python'}")
    return sum(counts) / elapsed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=5000)
    parser.add_argument("--threads", type=int, nargs="+", default=[1, 4])
    parser.add_argument("--pool-size", type=int, default=5)
    parser.add_argument("--seconds", type=float, default=2.0, help="length of one run")
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()

    print(
        f"{platform.system()} {platform.machine()}, {os.cpu_count()} CPUs, "
        f"Python {platform.python_version()}, {args.rows} rows, pool size {args.pool_size}"
    )
    with tempfile.TemporaryDirectory() as directory:
        db = open_database(Path(directory) / "bench.db", args.rows, args.pool_size)
        searches_per_second(db, 1, 0.5)  # warm up
        # Alternate the thread counts, so that a slow moment does not hit only one of them.
        runs: dict = {threads: [] for threads in args.threads}
        for _ in range(args.repeat):
            for threads in args.threads:
                runs[threads].append(searches_per_second(db, threads, args.seconds))
        for threads, values in runs.items():
            print(
                f"{threads} thread(s): median {statistics.median(values):.0f} searches/s "
                f"(min {min(values):.0f}, max {max(values):.0f}, {args.repeat} runs)"
            )
        # Close the database before the directory is removed: Windows needs that.
        del db
        gc.collect()


if __name__ == "__main__":
    main()
