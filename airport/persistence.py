"""Persistence layer: tiny document store on SQLite."""
import json, sqlite3, threading


class Repository:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.RLock()
        self.db.execute("CREATE TABLE IF NOT EXISTS docs(kind TEXT, id TEXT, data TEXT, "
                        "seq INTEGER, PRIMARY KEY(kind, id))")

    def put(self, kind, ident, obj):
        with self.lock:
            row = self.db.execute("SELECT seq FROM docs WHERE kind=? AND id=?", (kind, ident)).fetchone()
            seq = row[0] if row else self.db.execute(
                "SELECT COALESCE(MAX(seq),0)+1 FROM docs WHERE kind=?", (kind,)).fetchone()[0]
            self.db.execute("INSERT OR REPLACE INTO docs VALUES(?,?,?,?)",
                            (kind, ident, json.dumps(obj), seq))
            self.db.commit()

    def get(self, kind, ident):
        with self.lock:
            r = self.db.execute("SELECT data FROM docs WHERE kind=? AND id=?", (kind, ident)).fetchone()
        return json.loads(r[0]) if r else None

    def all(self, kind):
        with self.lock:
            rows = self.db.execute("SELECT data FROM docs WHERE kind=? ORDER BY seq", (kind,)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def count(self, kind):
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM docs WHERE kind=?", (kind,)).fetchone()[0]
