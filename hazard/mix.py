"""Use one wrapper on the Rust path together with load_memories(), which uses Python's SQLite."""
import faulthandler, gc, sqlite3, subprocess, sys, tempfile, threading, time
from pathlib import Path
import fast_crewai
from fast_crewai.database import AcceleratedSQLiteWrapper
faulthandler.enable()
mode, wal_first = sys.argv[1], "walfirst" in sys.argv
COUNT = ("import sqlite3,sys;c=sqlite3.connect(sys.argv[1]);"
 "print(c.execute('select count(*) from long_term_memories').fetchone()[0], c.execute('pragma integrity_check').fetchone()[0][:120].replace(chr(10),' '))")
def outside(p):
    r = subprocess.run([sys.executable, "-c", COUNT, str(p)], capture_output=True, text=True)
    return (r.stdout or r.stderr[-160:]).strip()
d = tempfile.mkdtemp(); p = Path(d) / "a.db"
if wal_first:
    c = sqlite3.connect(p); c.execute("pragma journal_mode=wal"); c.close()
db = AcceleratedSQLiteWrapper(str(p), use_rust=True)
assert db.implementation == "rust"
db.save_memory("one", {}, "2026", 1.0)
ok = [1]; errs = []
if mode == "seq":
    for i in range(200):
        db.load_memories("one"); db.save_memory(f"m{i}", {}, "2026", 1.0); ok.append(1)
else:
    stop = time.time() + 4
    def save():
        while time.time() < stop:
            try: db.save_memory("x y z", {}, "2026", 1.0); ok.append(1)
            except Exception as e: errs.append(f"save {e}"[:90])
    def load():
        while time.time() < stop:
            try: db.load_memories("one")
            except Exception as e: errs.append(f"load {e}"[:90])
    ts = [threading.Thread(target=f) for f in (save, save, load, load)]
    [t.start() for t in ts]; [t.join() for t in ts]
print("saved", len(ok), "| another process sees", outside(p), "| errors", len(errs), sorted(set(errs))[:2], "| rust", db._use_rust)
