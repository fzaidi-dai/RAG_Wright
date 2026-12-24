"""Opening a SQLite file that several processes share."""

from __future__ import annotations

import random
import sqlite3
import time
from pathlib import Path

#: How long a connection waits for another's lock.
WAIT_S = 30.0


def connect_shared(path: str | Path) -> sqlite3.Connection:
    """A connection in write-ahead mode, each statement its own transaction unless one is begun.

    Changing a file to write-ahead mode fails at once when another connection holds it, whatever `timeout` says, so it is
    tried again until `WAIT_S`. The file keeps the mode, so only its first connections change it."""
    db = sqlite3.connect(path, timeout=WAIT_S, isolation_level=None)
    until = time.monotonic() + WAIT_S
    while True:
        try:
            db.execute("PRAGMA journal_mode=WAL")
            return db
        except sqlite3.OperationalError as error:
            if "locked" not in str(error) or time.monotonic() > until:
                db.close()
                raise
            time.sleep(random.uniform(0.001, 0.02))
