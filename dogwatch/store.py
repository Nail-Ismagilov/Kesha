"""State in one SQLite file (WAL). Safe to share between worker threads."""
import json
import sqlite3
import threading
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS descriptions (
    dog_key    TEXT PRIMARY KEY,
    hash       TEXT NOT NULL,
    text       TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    changed_at TEXT
);
CREATE TABLE IF NOT EXISTS pages (
    dog_key       TEXT PRIMARY KEY,
    etag          TEXT,
    last_modified TEXT,
    description   TEXT NOT NULL,
    photo_urls    TEXT NOT NULL,
    fetched_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS text_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    checked_at TEXT NOT NULL,
    imported INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS text_history (
    run_id INTEGER NOT NULL,
    dog_key TEXT NOT NULL,
    hash TEXT NOT NULL,
    text TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    PRIMARY KEY (run_id, dog_key)
);
"""


def _now():
    return datetime.now().isoformat(timespec="seconds")


class Store:
    def __init__(self, path=":memory:"):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            if path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(SCHEMA)
            # Old databases have one latest value per dog, possibly from different days.
            with self._conn as db:
                imported = db.execute(
                    "INSERT INTO text_runs(checked_at, imported) SELECT MAX(checked_at), 1 "
                    "FROM descriptions HAVING COUNT(*) > 0 AND NOT EXISTS (SELECT 1 FROM text_runs)")
                if imported.rowcount:
                    db.execute("INSERT INTO text_history SELECT ?, dog_key, hash, text, checked_at "
                               "FROM descriptions", (imported.lastrowid,))

    def save_text_run(self, keys):
        if not keys:
            return
        with self._lock, self._conn as db:
            run_id = db.execute("INSERT INTO text_runs(checked_at) VALUES (?)", (_now(),)).lastrowid
            db.executemany(
                "INSERT OR IGNORE INTO text_history SELECT ?, dog_key, hash, text, checked_at "
                "FROM descriptions WHERE dog_key=?", ((run_id, key) for key in keys))
            db.execute("DELETE FROM text_runs WHERE id NOT IN "
                       "(SELECT id FROM text_runs ORDER BY id DESC LIMIT 3)")
            db.execute("DELETE FROM text_history WHERE run_id NOT IN (SELECT id FROM text_runs)")

    def text_runs(self):
        with self._lock:
            return self._conn.execute(
                "SELECT id, checked_at, imported FROM text_runs ORDER BY id DESC").fetchall()

    def text_snapshot(self, run_id):
        with self._lock:
            return {key: (digest, text) for key, digest, text in self._conn.execute(
                "SELECT dog_key, hash, text FROM text_history WHERE run_id=?", (run_id,))}

    # --- description baseline -------------------------------------------- #
    def get_description(self, key):
        """Return (hash, text) or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT hash, text FROM descriptions WHERE dog_key=?", (key,)).fetchone()
        return row

    def put_description(self, key, hash_, text, changed):
        now = _now()
        with self._lock:
            if self._conn.execute("SELECT 1 FROM descriptions WHERE dog_key=?",
                                  (key,)).fetchone():
                if changed:
                    self._conn.execute(
                        "UPDATE descriptions SET hash=?, text=?, checked_at=?, changed_at=? "
                        "WHERE dog_key=?", (hash_, text, now, now, key))
                else:
                    self._conn.execute(
                        "UPDATE descriptions SET checked_at=? WHERE dog_key=?", (now, key))
            else:
                self._conn.execute(
                    "INSERT INTO descriptions(dog_key, hash, text, checked_at, changed_at) "
                    "VALUES (?,?,?,?,NULL)", (key, hash_, text, now))
            self._conn.commit()

    # --- page cache (validators + parsed content, for 304 answers) --------- #
    def get_page_cache(self, key):
        """Return dict(etag, last_modified, description, photo_urls) or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT etag, last_modified, description, photo_urls FROM pages WHERE dog_key=?",
                (key,)).fetchone()
        if row is None:
            return None
        return {"etag": row[0], "last_modified": row[1], "description": row[2],
                "photo_urls": json.loads(row[3])}

    def put_page_cache(self, key, etag, last_modified, description, photo_urls):
        with self._lock:
            self._conn.execute(
                "INSERT INTO pages(dog_key, etag, last_modified, description, photo_urls, fetched_at) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT(dog_key) DO UPDATE SET "
                "etag=excluded.etag, last_modified=excluded.last_modified, "
                "description=excluded.description, photo_urls=excluded.photo_urls, "
                "fetched_at=excluded.fetched_at",
                (key, etag, last_modified, description, json.dumps(photo_urls), _now()))
            self._conn.commit()

    def close(self):
        with self._lock:
            self._conn.close()
