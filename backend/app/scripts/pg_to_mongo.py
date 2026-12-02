"""Copy everything from the old Postgres database into MongoDB (one time).

    cd backend && source venv/bin/activate
    python -m app.scripts.pg_to_mongo            # copy (refuses if MongoDB already has data)
    python -m app.scripts.pg_to_mongo --replace  # empty the MongoDB collections first, then copy

Reads DATABASE_URL (Postgres, read only: nothing is changed there) and
writes to MONGODB_URL / MONGODB_DB. IDs stay the same, so links and
references keep working. At the end it prints the row counts of both sides.
"""
from __future__ import annotations

import argparse
import sys

from app.core.config import settings
from app.db.indexes import ensure_indexes
from app.db.sa.core import _tables
from app.db.session import database_name, get_database
from app.models import _all  # noqa: F401 - loads every model

BATCH = 500


def _pg_conn():
    try:
        import psycopg2
        import psycopg2.extras
    except ImportError:
        sys.exit("psycopg2 is needed to read Postgres: pip install psycopg2-binary")
    url = settings.database_url
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    conn = psycopg2.connect(url)
    conn.set_session(readonly=True)
    return conn, psycopg2.extras


def _doc(cls, row: dict) -> dict:
    doc = {}
    for key, col in cls.__columns__.items():
        v = row.get(key)
        if isinstance(v, memoryview):
            v = bytes(v)
        doc[col.field] = None if v is None else col.type.to_db(col.type.coerce(v))
    return doc


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--replace", action="store_true", help="empty the MongoDB collections before copying")
    args = ap.parse_args()

    db = get_database()
    print(f"MongoDB database: {database_name()}")
    have = {name: db[name].estimated_document_count() for name in _tables}
    if any(have.values()) and not args.replace:
        busy = ", ".join(f"{k} ({v})" for k, v in have.items() if v)
        sys.exit(f"MongoDB already has data in: {busy}\nRun again with --replace to overwrite it.")

    conn, extras = _pg_conn()
    cur = conn.cursor(cursor_factory=extras.RealDictCursor)
    cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
    pg_tables = {r["table_name"] for r in cur.fetchall()}

    report = []
    for name, cls in sorted(_tables.items()):
        if name not in pg_tables:
            report.append((name, "-", 0, "not in Postgres"))
            continue
        cur.execute(f'SELECT * FROM "{name}"')
        cols = {d.name for d in cur.description}
        extra = cols - set(cls.__columns__)
        coll = db[name]
        if args.replace:
            coll.delete_many({})
        n, batch = 0, []
        for row in cur:
            batch.append(_doc(cls, row))
            if len(batch) >= BATCH:
                coll.insert_many(batch, ordered=False)
                n += len(batch)
                batch = []
        if batch:
            coll.insert_many(batch, ordered=False)
            n += len(batch)
        cur.execute(f'SELECT count(*) AS n FROM "{name}"')
        pg_n = cur.fetchone()["n"]
        note = f"Postgres columns not copied: {', '.join(sorted(extra))}" if extra else ""
        report.append((name, pg_n, n, note))
    conn.close()

    print(f"{ensure_indexes(db)} indexes checked")
    print(f"\n{'table':32} {'postgres':>9} {'mongodb':>9}")
    ok = True
    for name, pg_n, mongo_n, note in report:
        mark = "" if pg_n in ("-", mongo_n) else "  <-- different!"
        ok = ok and not mark
        print(f"{name:32} {pg_n!s:>9} {mongo_n:>9}{mark}  {note}")
    print("\nDone: every row copied." if ok else "\nSome tables differ, see above.")


if __name__ == "__main__":
    main()
