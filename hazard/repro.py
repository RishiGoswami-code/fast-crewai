import gc, sqlite3, subprocess, sys, tempfile
from fast_crewai import AcceleratedSQLiteWrapper

path = tempfile.mkdtemp() + "/memories.db"
db = AcceleratedSQLiteWrapper(path, use_rust=True)
db.execute_update("PRAGMA journal_mode=WAL")  # as the database guide suggests
for i in range(200):
    db.save_memory(f"task {i}", {}, "2026-01-01", 1.0)  # Rust
    db.load_memories("task 0")  # Python's sqlite3

count = "import sqlite3, sys; print(sqlite3.connect(sys.argv[1]).execute('SELECT count(*) FROM long_term_memories').fetchone()[0])"
print("saved 200, rows in the file:", subprocess.check_output([sys.executable, "-c", count, path], text=True).strip())
del db
gc.collect()
print("after closing:", subprocess.check_output([sys.executable, "-c", count, path], text=True).strip())
