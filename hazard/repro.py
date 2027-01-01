import gc, subprocess, sys, tempfile
from fast_crewai import AcceleratedSQLiteWrapper

path = tempfile.mkdtemp() + "/memories.db"
db = AcceleratedSQLiteWrapper(path, use_rust=True)
db.execute_update("PRAGMA journal_mode=WAL")  # as the database guide suggests
del db
gc.collect()

db = AcceleratedSQLiteWrapper(path, use_rust=True)  # the next start: the file is in WAL mode
if "savefirst" in sys.argv:
    db.save_memory("first", {}, "2026-01-01", 1.0)
for i in range(200):
    db.load_memories("first")  # Python's sqlite3
    db.save_memory(f"task {i}", {}, "2026-01-01", 1.0)  # Rust

count = "import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); print(c.execute('SELECT count(*) FROM long_term_memories').fetchone()[0], c.execute('PRAGMA integrity_check').fetchone()[0][:60])"
def rows():
    return subprocess.run([sys.executable, "-c", count, path], capture_output=True, text=True).stdout.strip()
if "onlyafter" not in sys.argv:
    print("while open, another process sees:", rows(), end=" ")
print("| this wrapper sees:", len(db.get_all_memories(1000)), end=" ")
del db
gc.collect()
print("| after closing:", rows())
