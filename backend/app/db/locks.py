"""Locks shared by every worker / process (they replace Postgres advisory
locks): a document in the `_locks` collection. A lock left behind by a
crashed process is taken over after STALE_SECONDS."""
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

STALE_SECONDS = 15 * 60


@contextmanager
def shared_lock(name: str, wait: bool = True, timeout: float = 600):
    """Yields True when held (False only with wait=False and it's busy)."""
    from pymongo.errors import DuplicateKeyError

    from app.db.session import get_database

    coll = get_database()["_locks"]
    me = uuid.uuid4().hex
    deadline = time.monotonic() + timeout
    got = False
    while True:
        now = datetime.now(timezone.utc)
        try:
            coll.insert_one({"_id": name, "owner": me, "at": now})
            got = True
            break
        except DuplicateKeyError:
            coll.delete_one({"_id": name, "at": {"$lt": now - timedelta(seconds=STALE_SECONDS)}})
            if not wait or time.monotonic() > deadline:
                break
            time.sleep(0.2)
    try:
        yield got
    finally:
        if got:
            try:
                coll.delete_one({"_id": name, "owner": me})
            except Exception:  # noqa: BLE001 - it goes stale by itself
                pass
