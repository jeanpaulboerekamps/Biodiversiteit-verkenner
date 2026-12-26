"""Restartable background jobs and page checkpoints for the Streamlit explorer.

No Streamlit calls are made here or by worker threads. A single server process
owns its workers; SQLite keeps results and errors when that process restarts.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from contextvars import ContextVar, copy_context
from datetime import datetime
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import threading
import time
import uuid
import zlib

log = logging.getLogger("biodiversiteit-verkenner")
generation = ContextVar("generation", default="shared")

class ContextExecutor(ThreadPoolExecutor):
    """Propagate the cache generation into API page/batch worker threads."""
    def submit(self, fn, /, *args, **kwargs):
        return super().submit(copy_context().run, fn, *args, **kwargs)

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

def fingerprint(*parts):
    return hashlib.sha256(canonical(parts).encode()).hexdigest()

def pack(value):
    return zlib.compress(canonical(value).encode(), 3)

def unpack(value):
    return json.loads(zlib.decompress(value))

class Background:
    def __init__(self, path=None, max_workers=3):
        folder = Path(os.environ.get("BIODIVERSITEIT_CACHE_DIR", str(Path(__file__).parent / ".cache")))
        self.path = Path(path) if path else folder / "background-v1.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.pool = ContextExecutor(max_workers=max_workers, thread_name_prefix="explorer")
        self.guard = threading.RLock()
        self.locks = {}
        self.tasks = {}
        self.active = set()
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS cache (
                    key TEXT PRIMARY KEY, payload BLOB NOT NULL, updated REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS errors (
                    key TEXT PRIMARY KEY, message TEXT NOT NULL, updated REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, signature TEXT NOT NULL,
                    spec BLOB NOT NULL, generation TEXT NOT NULL, created REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS run_signature ON runs(signature, created);
                CREATE TABLE IF NOT EXISTS saved_areas (
                    id TEXT PRIMARY KEY, payload BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS views (
                    run_id TEXT PRIMARY KEY, payload BLOB NOT NULL
                );
            """)

    def connect(self):
        return sqlite3.connect(self.path, timeout=30)

    @contextmanager
    def locked(self, key):
        # Remove locks once all current holders/waiters have finished.
        with self.guard:
            lock, n = self.locks.get(key, (threading.Lock(), 0))
            self.locks[key] = (lock, n + 1)
        try:
            with lock:
                yield
        finally:
            with self.guard:
                lock, n = self.locks[key]
                if n == 1:
                    del self.locks[key]
                else:
                    self.locks[key] = (lock, n - 1)

    def get(self, key):
        with closing(self.connect()) as db:
            row = db.execute("SELECT payload FROM cache WHERE key=?", (key,)).fetchone()
        return unpack(row[0]) if row else None

    def put(self, key, value):
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)", (key, pack(value), time.time()))
            db.execute("DELETE FROM errors WHERE key=?", (key,))

    def status(self, key):
        with closing(self.connect()) as db:
            row = db.execute("SELECT updated FROM cache WHERE key=?", (key,)).fetchone()
            if row:
                return ("done", row[0])
            row = db.execute("SELECT message FROM errors WHERE key=?", (key,)).fetchone()
            if row:
                return ("error", row[0])
        with self.guard:
            if key in self.active:
                return ("running", None)
        return ("waiting", None)

    def clear_error(self, key):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM errors WHERE key=?", (key,))

    def invalidate(self, key):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM cache WHERE key=?", (key,))
            db.execute("DELETE FROM errors WHERE key=?", (key,))

    def memo(self, key, fn):
        """Write successful individual API pages immediately; failures never cached."""
        with self.locked(key):
            value = self.get(key)
            if value is not None:
                return value
            value = fn()
            self.put(key, value)
            return value

    def run_stage(self, key, fn, gen):
        """Deduplicate identical computations across users and reruns."""
        with self.locked(key):
            if self.status(key)[0] in ("done", "error"):
                return
            with self.guard:
                self.active.add(key)
            token = generation.set(gen)
            try:
                self.put(key, fn())
            except Exception as exc:
                log.exception("Achtergrondtaak mislukt")
                with closing(self.connect()) as db, db:
                    db.execute("INSERT OR REPLACE INTO errors VALUES (?, ?, ?)",
                               (key, str(exc)[:500], time.time()))
            finally:
                generation.reset(token)
                with self.guard:
                    self.active.discard(key)

    def submit(self, task_id, fn):
        """Only one in-process worker per task ID, even across UI sessions."""
        with self.guard:
            previous = self.tasks.get(task_id)
            if previous is not None and not previous.done():
                return
            future = self.pool.submit(fn)
            self.tasks[task_id] = future
            def finished(done):
                with self.guard:
                    if self.tasks.get(task_id) is done:
                        self.tasks.pop(task_id, None)
                try:
                    done.result()
                except Exception:
                    log.exception("Achtergrondplanner mislukt")
            future.add_done_callback(finished)

    def submit_stage(self, key, fn, gen):
        if self.status(key)[0] in ("waiting", "running"):
            self.submit("stage:" + key, lambda: self.run_stage(key, fn, gen))

    def save_area(self, name, geometry):
        """Short durable URL token; never put a long polygon in the browser URL."""
        area_id = fingerprint("area-v1", name, geometry)
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO saved_areas VALUES (?, ?)",
                       (area_id, pack({"name": name, "geometry": geometry})))
        return area_id

    def get_area(self, area_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT payload FROM saved_areas WHERE id=?", (area_id,)).fetchone()
        return unpack(row[0]) if row else None

    def get_view(self, run_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT payload FROM views WHERE run_id=?", (run_id,)).fetchone()
        return unpack(row[0]) if row else {}

    def set_view(self, run_id, key, value):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload FROM views WHERE run_id=?", (run_id,)).fetchone()
            view = unpack(row[0]) if row else {}
            if view.get(key) != value:
                view[key] = value
                db.execute("INSERT OR REPLACE INTO views VALUES (?, ?)", (run_id, pack(view)))

    def get_run(self, run_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT spec, generation, created FROM runs WHERE id=?", (run_id,)).fetchone()
        if row:
            return dict(id=run_id, spec=unpack(row[0]), generation=row[1], created=row[2])

    def find_or_create_run(self, spec, refresh=False):
        signature = fingerprint("run-v1", spec)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id FROM runs WHERE signature=? ORDER BY created DESC LIMIT 1", (signature,)).fetchone()
            if row and not refresh:
                run_id = row[0]
            else:
                run_id = uuid.uuid4().hex
                db.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?)",
                           (run_id, signature, pack(spec), uuid.uuid4().hex if refresh else "shared", time.time()))
        return self.get_run(run_id)

# Lazy creation keeps importing computation modules testable.
_store = None
_store_lock = threading.Lock()
def store():
    global _store
    with _store_lock:
        if _store is None:
            _store = Background()
        return _store

def stage_key(gen, kind, *args):
    return fingerprint("stage-v1", gen, kind, args)

def api_memo(url, params, fetch):
    return store().memo(fingerprint("api-v1", generation.get(), url, params), fetch)
