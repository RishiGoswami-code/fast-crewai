"""Mix Rust calls with load_memories(), which uses Python's own SQLite in the same process."""
import os, sqlite3, subprocess, sys, tempfile, threading, time
from pathlib import Path
from fast_crewai.database import AcceleratedSQLiteWrapper
COUNT = ("import sqlite3,sys;c=sqlite3.connect(sys.argv[1]);"
 "print(c.execute('select count(*) from long_term_memories').fetchone()[0], c.execute('pragma integrity_check').fetchone()[0][:200])")
def outside(path):
    r = subprocess.run([sys.executable, "-c", COUNT, str(path)], capture_output=True, text=True)
    return (r.stdout or r.stderr[-200:]).strip()
with tempfile.TemporaryDirectory() as d:
    p = Path(d) / "a.db"; db = AcceleratedSQLiteWrapper(str(p), use_rust=True)
    db.save_memory("one", {}, "2026", 1.0)
    print("sequential: load_memories ->", db.load_memories("one"))
    print("  files after it:", sorted(x.name for x in Path(d).iterdir()))
    db.save_memory("two", {}, "2026", 1.0); db.save_memory("three", {}, "2026", 1.0)
    print("  saved 3, another process sees:", outside(p), "| rust", db._use_rust)
    del db
    print("  after closing, another process sees:", outside(p))
for round in range(3):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "b.db"; db = AcceleratedSQLiteWrapper(str(p), use_rust=True)
        db.save_memory("one", {}, "2026", 1.0)
        ok = [1]; errs = []; stop = time.time() + 4
        def save():
            while time.time() < stop:
                try:
                    db.save_memory("x y z", {}, "2026", 1.0); ok.append(1)
                except Exception as e: errs.append(f"save {type(e).__name__} {e}"[:120])
        def load():
            while time.time() < stop:
                try: db.load_memories("one")
                except Exception as e: errs.append(f"load {type(e).__name__} {e}"[:120])
        ts = [threading.Thread(target=f) for f in (save, save, load, load)]
        [t.start() for t in ts]; [t.join() for t in ts]
        print(f"threads: saved {len(ok)}, another process sees {outside(p)} | errors {len(errs)} {sorted(set(errs))[:3]} | rust {db._use_rust}")
        del db
        print("  after closing:", outside(p))
