"""Local embedding cache. Never store a decision, model reply or raw description."""

import hashlib
import json
import sqlite3
import time
from contextlib import closing

TTL = 3600
MAX_ROWS = 2048


def vectors(path, scope, model, texts, embed, validate):
    now = time.time()
    keys = [
        hashlib.sha256(json.dumps([scope, model, t]).encode()).hexdigest()
        for t in texts
    ]
    with closing(sqlite3.connect(path, timeout=2)) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS embeddings(key TEXT PRIMARY KEY, vector TEXT, expires REAL)"
        )
        known = {}
        for key in set(keys):
            row = db.execute(
                "SELECT vector FROM embeddings WHERE key=? AND expires>?", (key, now)
            ).fetchone()
            if row:
                known[key] = json.loads(row[0])
        missing = {k: t for k, t in zip(keys, texts) if k not in known}
        if missing:
            fresh = embed(list(missing.values()), model)
            if not isinstance(fresh, list) or len(fresh) != len(missing):
                raise ValueError("Incomplete embedding batch")
            known.update(zip(missing, fresh))
        width = len(known[keys[0]])
        for vector in known.values():
            validate(vector, width)
        if missing:
            with db:
                db.execute("DELETE FROM embeddings WHERE expires<=?", (now,))
                db.executemany(
                    "INSERT OR REPLACE INTO embeddings VALUES(?,?,?)",
                    [(k, json.dumps(known[k]), now + TTL) for k in missing],
                )
                db.execute(
                    "DELETE FROM embeddings WHERE key IN (SELECT key FROM embeddings ORDER BY expires DESC LIMIT -1 OFFSET ?)",
                    (MAX_ROWS,),
                )
    return [known[k] for k in keys]
