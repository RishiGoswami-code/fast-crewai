"""Several threads sharing one AcceleratedSQLiteWrapper on the Rust path."""

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from fast_crewai.database import AcceleratedSQLiteWrapper

pytestmark = pytest.mark.rust_required

THREADS = 8
SAVES_PER_THREAD = 25


@pytest.fixture
def db(tmp_path, monkeypatch):
    """A Rust-backed wrapper that fails the test if a call falls back to Python."""
    wrapper = AcceleratedSQLiteWrapper(str(tmp_path / "shared.db"), pool_size=4, use_rust=True)
    assert wrapper.implementation == "rust"

    def no_fallback(*args, **kwargs):
        raise AssertionError("fell back to Python")

    for name in ("_python_save_memory", "_python_search_memories", "_python_execute_query"):
        monkeypatch.setattr(wrapper, name, no_fallback)
    return wrapper


def test_threads_save_and_search_through_one_wrapper(db):
    # More threads than connections, so some of them also wait for the pool.
    start = threading.Barrier(THREADS)

    def work(thread):
        start.wait(timeout=30)
        ids = []
        for i in range(SAVES_PER_THREAD):
            ids.append(
                db.save_memory(f"deploy service{thread}x{i}", {"i": i}, "2026-01-01T00:00:00", 1.0)
            )
            # A thread finds its own row as soon as save_memory() returns.
            found = db.search_memories_fts(f"service{thread}x{i}")
            assert [row["id"] for row in found] == [ids[-1]]
        return ids

    with ThreadPoolExecutor(THREADS) as executor:
        ids = [row_id for result in executor.map(work, range(THREADS)) for row_id in result]

    total = THREADS * SAVES_PER_THREAD
    assert len(set(ids)) == total
    assert len(db.search_memories_fts("deploy", limit=total + 1)) == total
    assert db._use_rust is True


def test_search_runs_while_another_connection_writes(db):
    db.save_memory("deploy the billing service", {}, "2026-01-01T00:00:00", 1.0)

    writer = sqlite3.connect(db.db_path)
    try:
        writer.execute("BEGIN EXCLUSIVE")
        # In the default rollback journal this fails with "database is locked".
        assert len(db.search_memories_fts("billing")) == 1
    finally:
        writer.rollback()
        writer.close()
    assert db._use_rust is True


def test_python_runs_while_a_save_waits_for_the_write_lock(db):
    saved = threading.Event()

    def save():
        db.save_memory("deploy the billing service", {}, "2026-01-01T00:00:00", 1.0)
        saved.set()

    writer = sqlite3.connect(db.db_path, check_same_thread=False)
    thread = threading.Thread(target=save)
    try:
        writer.execute("BEGIN IMMEDIATE")
        thread.start()
        # If the save held the GIL, this thread could not run to end the transaction,
        # and the save would fail when its busy timeout is over.
        assert not saved.wait(timeout=0.3)
    finally:
        writer.rollback()
        writer.close()
        thread.join(timeout=30)
    assert saved.is_set()
    assert db._use_rust is True
